"""Speaks to Grok Build for tools/provider_check.py. It runs inside the container.

The list comes from `grok agent stdio`, Grok Build's documented protocol for editors (ACP):
session/new answers with the models of the picker, in its order, and the model of a new session.
Without a login or a key Grok Build opens no session, so then the list is `grok models`, which has
ids and no names. A prompt is a headless run (`grok -p`). Grok Build has no provider names, so the image puts
the provider in the model's name: "Antler Medium", "<model> (<host>)".
"""
import json
import re
import select
import subprocess
import sys
import time

FOLDER = "/moose/projects"


def names(model):
    name = model["name"]
    if name.startswith("Antler "):
        return {"provider": "Antler", "model": name.removeprefix("Antler ")}
    m = re.fullmatch(r"(.+) \((.+)\)", name)
    return {"provider": m[2], "model": m[1]} if m else {"provider": "Grok Build", "model": name}


def signed_out():
    """The answer when Grok Build has no way to sign in to anything, else None."""
    out = subprocess.run(["grok", "models"], cwd=FOLDER, stdin=subprocess.DEVNULL,
                         capture_output=True, text=True, timeout=45).stdout
    if "You are not authenticated" not in out:
        return None
    rows = re.findall(r"^  ([*-]) (\S+)", out, re.M)
    models = [{"provider": i, "model": i} for _, i in rows]
    if not models:
        raise RuntimeError(f"no models in the output of `grok models`: {out[-300:]}")
    return {"models": models, "default": next((m for m, (mark, _) in zip(models, rows) if mark == "*"), None)}


def list_models():
    answer = signed_out()
    if answer:
        return answer
    p = subprocess.Popen(["grok", "agent", "stdio"], cwd=FOLDER, stdin=subprocess.PIPE,
                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    end = time.time() + 45

    def call(n, method, params):
        p.stdin.write(json.dumps({"jsonrpc": "2.0", "id": n, "method": method, "params": params}).encode() + b"\n")
        p.stdin.flush()
        while time.time() < end:
            if select.select([p.stdout], [], [], 1)[0]:
                line = p.stdout.readline()
                if not line:
                    raise RuntimeError(f"grok agent stdio ended during {method}")
                message = json.loads(line)
                if message.get("id") == n and "method" not in message:
                    if "error" in message:
                        raise RuntimeError(f"{method}: {message['error']}")
                    return message["result"]
        raise RuntimeError(f"no answer to {method}")

    try:
        call(1, "initialize", {"protocolVersion": 1, "clientCapabilities": {}})
        state = call(2, "session/new", {"cwd": FOLDER, "mcpServers": []})["models"]
    finally:
        p.kill()
    models = {m["modelId"]: names(m) for m in state["availableModels"]}
    return {"models": list(models.values()), "default": models.get(state["currentModelId"])}


def prompt(text):
    r = subprocess.run(["grok", "-p", text, "--yolo"], cwd=FOLDER, stdin=subprocess.DEVNULL,
                       capture_output=True, text=True, timeout=80)
    if r.returncode:
        raise RuntimeError(f"grok -p exited {r.returncode}: {(r.stderr or r.stdout).strip()[-300:]}")
    return {"text": r.stdout}


request = json.loads(sys.argv[1])
try:
    answer = list_models() if request["op"] == "list" else prompt(request["text"])
except Exception as e:
    answer = {"error": f"{type(e).__name__}: {e}"}
print(json.dumps(answer))
