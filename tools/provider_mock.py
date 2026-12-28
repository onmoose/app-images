"""A small mock of a model server, for tools/provider_check.py.

It runs in a container of the image under test (`python3 -c`), next to the app, on a network with
no internet. Nothing here is copied into an image. Every request becomes one JSON line on stdout,
and the check reads them with `docker logs`.

The only argument is a JSON object:
  answer   the text of a normal answer
  marker   a word in the user's message that asks for a file edit
  edit     {"tool": name, "arguments": object or string}: the tool call sent for that message

To add an API, write a handler and put it in APIS. It gets the request body, and yields the events
of a stream or returns one object. It speaks OpenAI's chat completions and Responses APIs, and
Anthropic's Messages API. tools/provider_check.py takes its names from the same table.
"""
import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = 8000
CONF = {}


def text_of(message):
    content = message.get("content")
    if isinstance(content, str):
        return content
    return " ".join(p.get("text") or "" for p in content or [] if isinstance(p, dict))


def chat(body):
    """POST /v1/chat/completions, streamed or not."""
    messages = body.get("messages") or []
    # What the user side has said since the last answer or tool result. An app can put the time or
    # its rules in user messages of their own, after the user's.
    asked = []
    for m in reversed(messages):
        if m.get("role") != "user":
            break
        asked.append(text_of(m))
    # The edit is asked for once: after the tool ran, its result comes last. A request
    # with no tools (an app asks for a session title that way) gets the plain answer.
    edit = any(CONF["marker"] in t for t in asked) and body.get("tools")
    base = {"id": "chatcmpl-probe", "created": 1, "model": body.get("model")}
    usage = {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}
    if edit:
        args = CONF["edit"]["arguments"]
        args = args if isinstance(args, str) else json.dumps(args)
        call = {"id": "call_probe", "type": "function", "function": {"name": CONF["edit"]["tool"], "arguments": args}}
        message, finish = {"role": "assistant", "content": None, "tool_calls": [call]}, "tool_calls"
        half = len(args) // 2
        deltas = [
            {"role": "assistant", "content": None, "tool_calls": [
                {**call, "index": 0, "function": {"name": call["function"]["name"], "arguments": ""}}]},
            {"tool_calls": [{"index": 0, "function": {"arguments": args[:half]}}]},
            {"tool_calls": [{"index": 0, "function": {"arguments": args[half:]}}]},
        ]
    else:
        message, finish = {"role": "assistant", "content": CONF["answer"]}, "stop"
        half = len(CONF["answer"]) // 2
        deltas = [{"role": "assistant", "content": CONF["answer"][:half]}, {"content": CONF["answer"][half:]}]
    if not body.get("stream"):
        return {**base, "object": "chat.completion", "usage": usage,
                "choices": [{"index": 0, "message": message, "finish_reason": finish}]}

    def events():
        for delta in deltas:
            yield {**base, "object": "chat.completion.chunk",
                   "choices": [{"index": 0, "delta": delta, "finish_reason": None}]}
        yield {**base, "object": "chat.completion.chunk", "usage": usage,
               "choices": [{"index": 0, "delta": {}, "finish_reason": finish}]}
        yield "[DONE]"
    return events()


def responses(body):
    """POST /v1/responses (OpenAI's Responses API), streamed or not."""
    items = [i for i in body.get("input") or [] if isinstance(i, dict)] if isinstance(body.get("input"), list) else []
    last = items[-1] if items else {}
    # The tool's result comes back as a function_call_output item, so the edit is asked for once.
    edit = last.get("role") == "user" and CONF["marker"] in text_of(last) and body.get("tools")
    if edit:
        args = CONF["edit"]["arguments"]
        item = {"type": "function_call", "id": "fc_probe", "call_id": "call_probe", "name": CONF["edit"]["tool"],
                "arguments": args if isinstance(args, str) else json.dumps(args), "status": "completed"}
    else:
        item = {"type": "message", "id": "msg_probe", "role": "assistant", "status": "completed",
                "content": [{"type": "output_text", "text": CONF["answer"], "annotations": []}]}
    base = {"id": "resp_probe", "object": "response", "created_at": 1, "model": body.get("model")}
    usage = {"input_tokens": 10, "input_tokens_details": {"cached_tokens": 0}, "output_tokens": 5,
             "output_tokens_details": {"reasoning_tokens": 0}, "total_tokens": 15}
    done = {**base, "status": "completed", "output": [item], "usage": usage}
    if not body.get("stream"):
        return done

    def events():
        at = {"output_index": 0, "item_id": item["id"]}
        yield {"type": "response.created", "response": {**base, "status": "in_progress", "output": []}}
        if edit:
            yield {"type": "response.output_item.added", "output_index": 0, "item": {**item, "arguments": "", "status": "in_progress"}}
            half = len(item["arguments"]) // 2
            for part in (item["arguments"][:half], item["arguments"][half:]):
                yield {"type": "response.function_call_arguments.delta", **at, "delta": part}
        else:
            yield {"type": "response.output_item.added", "output_index": 0, "item": {**item, "content": [], "status": "in_progress"}}
            half = len(CONF["answer"]) // 2
            for part in (CONF["answer"][:half], CONF["answer"][half:]):
                yield {"type": "response.output_text.delta", **at, "content_index": 0, "delta": part}
        yield {"type": "response.output_item.done", "output_index": 0, "item": item}
        yield {"type": "response.completed", "response": done}
    return events()


def messages(body):
    """POST /v1/messages (Anthropic's Messages API), streamed or not."""
    # Claude Code can put its own reminders after the user's text, as text blocks or as system entries.
    said = [m for m in body.get("messages") or [] if m.get("role") != "system"]
    last = said[-1] if said else {}
    blocks = last.get("content") if isinstance(last.get("content"), list) else []
    # The tool's result comes back as a user message with a tool_result block, so the edit is asked for once.
    answered = any(isinstance(b, dict) and b.get("type") == "tool_result" for b in blocks)
    names = [t.get("name") for t in body.get("tools") or []]
    edit = last.get("role") == "user" and CONF["marker"] in text_of(last) and not answered and CONF["edit"]["tool"] in names
    if edit:
        block = {"type": "tool_use", "id": "toolu_probe", "name": CONF["edit"]["tool"], "input": CONF["edit"]["arguments"]}
        empty, key, text = {**block, "input": {}}, "partial_json", json.dumps(block["input"])
        kind, stop = "input_json_delta", "tool_use"
    else:
        block = {"type": "text", "text": CONF["answer"]}
        empty, key, text, kind, stop = {**block, "text": ""}, "text", CONF["answer"], "text_delta", "end_turn"
    base = {"id": "msg_probe", "type": "message", "role": "assistant", "model": body.get("model"), "stop_sequence": None}
    if not body.get("stream"):
        return {**base, "content": [block], "stop_reason": stop, "usage": {"input_tokens": 10, "output_tokens": 5}}

    def events():
        yield {"type": "message_start", "message": {**base, "content": [], "stop_reason": None,
                                                    "usage": {"input_tokens": 10, "output_tokens": 1}}}
        yield {"type": "content_block_start", "index": 0, "content_block": empty}
        half = len(text) // 2
        for part in (text[:half], text[half:]):
            yield {"type": "content_block_delta", "index": 0, "delta": {"type": kind, key: part}}
        yield {"type": "content_block_stop", "index": 0}
        yield {"type": "message_delta", "delta": {"stop_reason": stop, "stop_sequence": None}, "usage": {"output_tokens": 5}}
        yield {"type": "message_stop"}
    return events()


# name in upstream.yml -> (path, handler).
APIS = {
    "chat": ("/v1/chat/completions", chat),
    "responses": ("/v1/responses", responses),
    "messages": ("/v1/messages", messages),
}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def record(self, body):
        auth = self.headers.get("Authorization")
        print(json.dumps({"method": self.command, "host": (self.headers.get("Host") or "").split(":")[0],
                          "path": self.path.split("?")[0], "model": body.get("model"), "stream": bool(body.get("stream")),
                          "auth": auth, "x_api_key": self.headers.get("x-api-key")}), flush=True)

    def reply(self, status, obj):
        data = json.dumps(obj).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        self.record({})
        if self.path.split("?")[0] == "/v1/models":
            self.reply(200, {"object": "list", "data": []})
        else:
            self.reply(404, {"error": {"message": "the mock does not serve this path"}})

    def do_POST(self):
        raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        try:
            body = json.loads(raw)
        except ValueError:
            body = {}
        self.record(body)
        handler = next((h for path, h in APIS.values() if path == self.path.split("?")[0]), None)
        if handler is None:
            self.reply(404, {"error": {"message": "the mock does not serve this path"}})
            return
        out = handler(body)
        if isinstance(out, dict):
            self.reply(200, out)
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Connection", "close")
        self.end_headers()
        for event in out:
            data = event if isinstance(event, str) else json.dumps(event)
            # The Responses and Messages APIs also name each event on a line of its own.
            name = f"event: {event['type']}\n" if isinstance(event, dict) and "type" in event else ""
            self.wfile.write(f"{name}data: {data}\n\n".encode())
            self.wfile.flush()
        self.close_connection = True


if __name__ == "__main__":
    CONF.update(json.loads(sys.argv[1]))
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
