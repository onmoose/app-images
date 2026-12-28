"""A small mock of an OpenAI-compatible server, for tools/provider_check.py.

It runs in a container of the image under test (`python3 -c`), next to the app, on a network with
no internet. Nothing here is copied into an image. Every request becomes one JSON line on stdout,
and the check reads them with `docker logs`.

The only argument is a JSON object:
  answer   the text of a normal answer
  marker   a word in the user's message that asks for a file edit
  edit     {"tool": name, "arguments": object or string}: the tool call sent for that message

To add an API, write a handler and put it in APIS. It gets the request body, and yields the events
of a stream or returns one object. tools/provider_check.py takes its names from the same table.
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
    last = messages[-1] if messages else {}
    # The edit is asked for once: after the tool ran, the last message is its result. A request
    # with no tools (an app asks for a session title that way) gets the plain answer.
    edit = last.get("role") == "user" and CONF["marker"] in text_of(last) and body.get("tools")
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


# name in upstream.yml -> (path, handler). Codex will need `responses` (/v1/responses) and
# Claude Code `messages` (/v1/messages). A Messages stream also needs an `event:` line per event.
APIS = {"chat": ("/v1/chat/completions", chat)}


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
            self.wfile.write(f"data: {data}\n\n".encode())
            self.wfile.flush()
        self.close_connection = True


if __name__ == "__main__":
    CONF.update(json.loads(sys.argv[1]))
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
