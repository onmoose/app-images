"""Speaks to Codex for tools/provider_check.py. It runs inside the container.

The list comes from Codex's own app server, the process that every Codex screen asks: the providers
of /config, and the models of /model with the default marked. A prompt runs through `codex-session`,
the command the page starts, with `exec` for an answer with no screen.
"""
import json
import subprocess
import sys

FOLDER = "/moose/projects"


def ask_app_server(*calls):
    """Send each (method, params) to `codex app-server` and return the results in order."""
    p = subprocess.Popen(["codex", "app-server"], cwd=FOLDER, text=True, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)

    def call(number, method, params):
        p.stdin.write(json.dumps({"id": number, "method": method, "params": params}) + "\n")
        p.stdin.flush()
        for line in p.stdout:
            answer = json.loads(line)
            if answer.get("id") == number and "method" not in answer:
                if "error" in answer:
                    raise RuntimeError(f"{method}: {answer['error']}")
                return answer["result"]
        raise RuntimeError(f"codex app-server ended before it answered {method}")

    try:
        call(0, "initialize", {"clientInfo": {"name": "provider-check", "version": "1"}, "capabilities": {"experimentalApi": True}})
        p.stdin.write(json.dumps({"method": "initialized"}) + "\n")
        return [call(n, method, params) for n, (method, params) in enumerate(calls, 1)]
    finally:
        p.kill()


def list_models():
    providers, models = ask_app_server(("modelProvider/list", {}), ("model/list", {}))
    names = {p["id"]: p["name"] for p in providers["data"]}
    # /model lists the models of the default provider only.
    provider = names.get(providers["defaultProviderId"])
    rows = [{"provider": provider, "model": m["displayName"]} for m in models["data"]]
    default = next((row for row, m in zip(rows, models["data"]) if m["isDefault"]), None)
    return {"models": rows, "default": default}


def prompt(text):
    r = subprocess.run(["codex-session", "exec", "--skip-git-repo-check", text], cwd=FOLDER, stdin=subprocess.DEVNULL,
                       capture_output=True, text=True, timeout=80)
    if r.returncode:
        return {"error": f"codex exec exited {r.returncode}: {r.stderr.strip()[-400:]}"}
    return {"text": r.stdout}


request = json.loads(sys.argv[1])
try:
    answer = list_models() if request["op"] == "list" else prompt(request["text"])
except Exception as e:
    answer = {"error": f"{type(e).__name__}: {e}"}
print(json.dumps(answer))
