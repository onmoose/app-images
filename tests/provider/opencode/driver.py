"""Speaks to OpenCode for tools/provider_check.py. It runs inside the container.

Everything goes through OpenCode's own API, on the port moose routes to. The page works out its
preselected model from /api/config, and the server has its own default at /api/model/default. A user
sees the first, and `opencode run` uses the second, so the two must agree.
"""
import json
import sys
import urllib.parse
import urllib.request

BASE = "http://127.0.0.1:4096"
FOLDER = "/moose/projects"


def call(method, path, body=None, timeout=20):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(BASE + path, data, {"Content-Type": "application/json"}, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read()
    return json.loads(raw) if raw else None


def here(path):
    return path + "?" + urllib.parse.urlencode({"location[directory]": FOLDER})


def list_models():
    providers = {p["id"]: p["name"] for p in call("GET", here("/api/provider"))["data"]}
    models = call("GET", here("/api/model"))["data"]
    ids = {(m["providerID"], m["id"]): {"provider": providers.get(m["providerID"]), "model": m["name"]} for m in models}
    default = call("GET", here("/api/model/default"))["data"] or {}
    default = ids.get((default.get("providerID"), default.get("id")))
    configured = [e["info"]["model"] for e in call("GET", here("/api/config"))
                  if e.get("type") == "document" and e["info"].get("model")]
    if configured:
        # The page takes the last document that sets a model.
        page = ids.get((configured[-1]["providerID"], configured[-1]["model"]))
        if page != default:
            return {"models": list(ids.values()), "default": {"page": page, "server": default}}
    elif default and default["provider"] not in ("OpenCode", "My own provider"):
        # The server would use this model, but the page would not preselect it.
        return {"models": list(ids.values()), "default": {"page": None, "server": default}}
    return {"models": list(ids.values()), "default": default}


def prompt(text):
    allow = [{"action": "*", "resource": "*", "effect": "allow"}]
    session = call("POST", "/api/session", {"location": {"directory": FOLDER}, "permissions": allow})["data"]["id"]
    call("POST", f"/api/session/{session}/prompt", {"text": text})
    call("POST", f"/api/experimental/session/{session}/wait", timeout=40)
    said = [c.get("text") or "" for m in call("GET", f"/api/session/{session}/context")["data"]
            if m["type"] == "assistant" for c in m["content"] if c["type"] == "text"]
    return {"text": "\n".join(said)}


request = json.loads(sys.argv[1])
try:
    answer = list_models() if request["op"] == "list" else prompt(request["text"])
except Exception as e:
    answer = {"error": f"{type(e).__name__}: {e}"}
print(json.dumps(answer))
