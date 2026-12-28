"""The check for images that take an extra model provider from their environment.

Such an image reads <PREFIX>_CUSTOM_BASE_URL, _CUSTOM_MODEL and _CUSTOM_API_KEY and writes config for
its app. Renovate merges a new app version on a green build, and the normal probe sets none of these.
So a version that changes its config format could publish an image where the provider is silently gone.
This check runs the app against a mock server (tools/provider_mock.py), as each identity in `as:`.

An image declares it with a `provider_check:` block in upstream.yml (README.md # The provider check)
and a driver in tests/provider/<image>/. load() refuses an image that reads the variables and has no
block, so the check cannot be dropped by accident.

Three containers run at the same time, on a network with no internet:
  antler   an Antler model and a key, with a config file of the user's own in place
  other    another server, and an empty key
  none     no values
An image that has to write into the user's own config file declares own_block:. A fourth container,
"cleared", then starts with no values on the file that the first one left.
"""
import base64
import concurrent.futures
import hashlib
import json
import os
import re
import subprocess
import time

import provider_mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS = os.path.dirname(os.path.abspath(__file__))
# Any of these names in an image folder means the image has the feature.
FEATURE = re.compile(rb"_CUSTOM_(?:BASE_URL|MODEL|API_KEY)\b")
KEYS = {"env", "api", "edit", "not_first", "needs_internet", "no_key_token", "own_block"}
# The mock server is Python. It runs in the image under test, or here when that image has none
# (its driver is then driver.js). Our own base image, which has python3 and is public.
MOCK_IMAGE = "ghcr.io/onmoose/moose-terminal:13@sha256:1ab34ec6d8583a68465c195f13c845283fc3708b8fd12740aedfb3adf4f85ce5"
ANTLER_HOST, OTHER_HOST = "antler.probe", "llm.example.com"
ANSWER = "PROBE-ANSWER-7431"
MARKER = "PROBE-EDIT"
OLD, NEW = "probe-before", "probe-after"
FILE = "/moose/projects/probe-edit.txt"
PROMPT_TIMEOUT = 45
# Runs in the container: names every file that changed since argv[1] and holds the bytes on stdin.
# It reads ctime, since a program can set an old mtime.
FIND_KEY = """
import os, stat, sys
key, since = sys.stdin.buffer.read(), float(sys.argv[1])
for folder, dirs, files in os.walk("/"):
    if folder == "/":
        dirs[:] = [d for d in dirs if d not in ("proc", "sys", "dev")]
    for f in files:
        path = os.path.join(folder, f)
        try:
            st = os.lstat(path)
            if stat.S_ISREG(st.st_mode) and st.st_ctime >= since - 1:
                with open(path, "rb") as fh:
                    if key in fh.read():
                        print(path)
        except OSError:
            pass
"""
# The same search for an image with no python3.
FIND_KEY_JS = """
const fs = require('fs'), path = require('path')
const key = fs.readFileSync(0), since = Number(process.argv[1])
const walk = (folder) => {
  let entries = []
  try { entries = fs.readdirSync(folder, { withFileTypes: true }) } catch {}
  for (const e of entries) {
    const file = path.join(folder, e.name)
    if (e.isDirectory()) { if (!['/proc', '/sys', '/dev'].includes(file)) walk(file); continue }
    try {
      if (e.isFile() && fs.lstatSync(file).ctimeMs / 1000 >= since - 1 && fs.readFileSync(file).includes(key)) console.log(file)
    } catch {}
  }
}
walk('/')
"""
# How each driver runs in the container, by its file name.
DRIVERS = {"driver.py": ["python3", "-c"], "driver.js": ["node", "-e"]}


def has_feature(name):
    for folder, _, files in os.walk(os.path.join(ROOT, "images", name)):
        for f in files:
            with open(os.path.join(folder, f), "rb") as fh:
                if FEATURE.search(fh.read()):
                    return True
    return False


def fixtures(name):
    """{path under HOME: bytes} of the user's own config, from tests/provider/<image>/home/."""
    top = os.path.join(ROOT, "tests", "provider", name, "home")
    found = {}
    for folder, _, files in os.walk(top):
        for f in files:
            path = os.path.join(folder, f)
            with open(path, "rb") as fh:
                found[os.path.relpath(path, top)] = fh.read()
    return found


def drivers(name):
    return [d for d in DRIVERS if os.path.isfile(os.path.join(ROOT, "tests", "provider", name, d))]


def without_block(data, own):
    """The file with our block cut out, whole lines from the start marker to the end marker."""
    lines = data.splitlines(keepends=True)
    at = {k: [i for i, line in enumerate(lines) if line.strip() == own[k].encode()] for k in ("start", "end")}
    for k, found in at.items():
        if len(found) != 1:
            raise ValueError(f"our {k} marker is there {len(found)} times, not once")
    if at["end"][0] < at["start"][0]:
        raise ValueError("our end marker is before our start marker")
    return b"".join(lines[:at["start"][0]] + lines[at["end"][0] + 1:])


def problem(name, spec):
    """What is wrong with the image's declaration, or None. load() calls this."""
    block = spec.get("provider_check")
    if block is None:
        if has_feature(name):
            return ("the folder reads *_CUSTOM_BASE_URL, _MODEL or _API_KEY, so it needs a provider_check: block "
                    "(README.md # The provider check)")
        return None
    if not isinstance(block, dict) or set(block) - KEYS:
        return f"provider_check: takes only {', '.join(sorted(KEYS))}"
    if not re.fullmatch(r"[A-Z][A-Z0-9_]*_CUSTOM", str(block.get("env"))):
        return "provider_check.env must be the start of the variable names, like OPENCODE_CUSTOM"
    if not has_feature(name):
        return "provider_check: is set, but nothing in the folder reads the variables"
    if block.get("api") not in provider_mock.APIS:
        return f"provider_check.api must be one of {', '.join(provider_mock.APIS)} (add others in tools/provider_mock.py)"
    edit = block.get("edit")
    if not isinstance(edit, dict) or not isinstance(edit.get("tool"), str) or not isinstance(edit.get("arguments"), (dict, str)):
        return "provider_check.edit needs tool: and arguments:"
    for key in ("not_first", "needs_internet", "no_key_token"):
        if key in block and not (isinstance(block[key], str) and block[key].strip()):
            return f"provider_check.{key} must be a text"
    if "needs_internet" in block and not (spec.get("probe") or {}).get("log"):
        return "provider_check.needs_internet needs probe.log: the check cuts the internet off at that line"
    if len(drivers(name)) != 1:
        return f"provider_check: needs one of {' or '.join(DRIVERS)} in tests/provider/{name}/"
    if not fixtures(name):
        return f"provider_check: needs a config file of the user's own in tests/provider/{name}/home/"
    own = block.get("own_block")
    if own is not None:
        if not isinstance(own, dict) or set(own) != {"file", "start", "end", "why"} or not all(isinstance(v, str) and v.strip() == v != "" for v in own.values()):
            return "provider_check.own_block takes file:, start:, end: and why:, each a text"
        if own["start"] == own["end"] or own["file"] not in fixtures(name):
            return f"provider_check.own_block needs two different markers, and a file: that is in tests/provider/{name}/home/"
    return None


def fill(value):
    """The edit's arguments with {file}, {old} and {new} filled in."""
    if isinstance(value, dict):
        return {k: fill(v) for k, v in value.items()}
    if isinstance(value, str):
        return value.replace("{file}", FILE).replace("{old}", OLD).replace("{new}", NEW)
    return value


def docker(*args, **kw):
    return subprocess.run(["docker", *args], capture_output=True, **kw)


class App:
    """One container of the image under test, with the driver that speaks to the app inside it."""

    def __init__(self, name, user, run, driver, outside=None):
        self.name, self.user, self.run, self.driver, self.outside = name, user, run, driver, outside

    def cut_off(self):
        """Take the container off the network with internet. The one with the mock server stays."""
        if self.outside:
            docker("network", "disconnect", self.outside, self.name, check=True)
            self.outside = None

    def exec(self, argv, stdin=None, timeout=60):
        return docker("exec", "-i", "--user", self.user, self.name, *argv, input=stdin, timeout=timeout)

    def ask(self, timeout=60, **request):
        try:
            r = self.exec([*self.run, self.driver, json.dumps(request)], timeout=timeout)
            return json.loads(r.stdout)
        except subprocess.TimeoutExpired:
            return {"error": f"the driver did not answer in {timeout} s"}
        except ValueError:
            return {"error": "the driver failed: " + r.stderr.decode("utf-8", "replace").strip()[-300:]}

    def logs(self):
        r = docker("logs", self.name)
        return r.stdout + r.stderr

    def ready(self, want_log, deadline):
        """The app's model list, once the app answers."""
        answer = {"error": "never asked"}
        while time.time() < deadline:
            if docker("inspect", "-f", "{{.State.Running}}", self.name).stdout.strip() != b"true":
                return {"error": "the container exited"}
            if not want_log or want_log.encode() in self.logs():
                self.cut_off()
                answer = self.ask(op="list")
                if "error" not in answer:
                    return answer
            time.sleep(1)
        return {"error": f"the app was not ready in time: {answer['error']}"}


def expect_provider(got, provider, model, block):
    ours = {"provider": provider, "model": model}
    models = got.get("models") or []
    bad = []
    if ours not in models:
        near = [m for m in models if m.get("provider") == provider or m.get("model") == model]
        bad.append(f"the app does not list {provider} / {model} ({len(models)} models listed, near: {near[:3]})")
    elif models[0] != ours and "not_first" not in block:
        bad.append(f"{provider} is not first, {models[0]} is")
    if got.get("default") != ours:
        bad.append(f"the default model is {got.get('default')}, not {ours}")
    return bad


def expect_none(got):
    ours = [m for m in (got.get("models") or []) + [got.get("default") or {}]
            if m.get("provider") in ("Antler", ANTLER_HOST, OTHER_HOST)]
    return [f"the app lists a provider of ours with no values set: {ours[:2]}"] if ours else []


def expect_prompt(app, text):
    got = app.ask(op="prompt", text=text, timeout=PROMPT_TIMEOUT)
    if "error" in got:
        return [f"a prompt failed: {got['error']}"]
    return [] if ANSWER in (got.get("text") or "") else [f"a prompt did not come back with the mock's answer: {str(got.get('text'))[:200]!r}"]


def expect_requests(mock, host, path, model, auth):
    """Every model request that came in under this host carries the right path, model and key."""
    lines = [json.loads(x) for x in docker("logs", mock).stdout.splitlines() if x.startswith(b"{")]
    sent = [r for r in lines if r["host"] == host and r["method"] == "POST"]
    if not sent:
        return ["no request reached the mock server"]
    bad = []
    for r in sent:
        # An Anthropic client sends the key as x-api-key, the others as a bearer token.
        key = r["auth"] or (f"Bearer {r['x_api_key']}" if r["x_api_key"] else None)
        for what, have, want in (("path", r["path"], path), ("model", r["model"], model), ("key", key, auth)):
            if have != want:
                bad.append(f"a request had the wrong {what}: {have!r}, not {want!r}")
    if not any(r["stream"] for r in sent):
        bad.append("no request asked for a stream")
    return sorted(set(bad))


def expect_no_key(app, key, since):
    """The key is in no file written since the start, and not in the log."""
    bad = []
    if key.encode() in app.logs():
        bad.append("the key is in the log")
    # The key goes in on stdin, so no process list holds it.
    r = app.exec([*app.run, FIND_KEY if app.run[0] == "python3" else FIND_KEY_JS, str(since)], stdin=key.encode())
    if r.returncode:
        return bad + ["the search for the key failed: " + r.stderr.decode("utf-8", "replace").strip()[-200:]]
    found = r.stdout.decode("utf-8", "replace").splitlines()
    if found:
        bad.append(f"the key is in a file: {', '.join(found[:5])}")
    return bad


def run_identity(image, block, probe, identity, argv, sandbox, ref):
    """All three containers for one identity. Returns (passed, lines)."""
    user = "0:0" if identity == "root" else sandbox.nonroot
    network = f"provider-net-{os.getpid()}-{identity}"
    outside = f"provider-out-{os.getpid()}-{identity}" if "needs_internet" in block else None
    mock = f"provider-mock-{os.getpid()}-{identity}"
    key = "probe-only-" + hashlib.sha256(network.encode()).hexdigest()[:24]
    port = provider_mock.PORT
    path = provider_mock.APIS[block["api"]][0]
    prefix = block["env"]
    own = block.get("own_block")
    kind = drivers(image)[0]
    run = DRIVERS[kind]
    with open(os.path.join(ROOT, "tests", "provider", image, kind), encoding="utf-8") as f:
        driver = f.read()
    with open(os.path.join(TOOLS, "provider_mock.py"), encoding="utf-8") as f:
        mock_source = f.read()
    home = fixtures(image)
    names = [mock]

    def start(scenario, env, files):
        name = f"provider-{os.getpid()}-{identity}-{scenario}"
        names.append(name)
        cmd = sandbox.args(name, user, probe, network, projects=True)
        if outside:
            cmd += ["--network", outside]
        for k, v in env.items():
            cmd += ["-e", f"{prefix}_{k}={v}"]
        # A tmpfs is empty until the container runs, so a short script writes the user's files first
        # and then becomes the image's own start command, still as PID 1.
        script = f"printf %s {OLD} > {FILE}\n"
        for rel, data in files.items():
            script += (f'mkdir -p "$(dirname "$HOME/{rel}")" && printf %s {base64.b64encode(data).decode()}'
                       f' | base64 -d > "$HOME/{rel}"\n')
        r = subprocess.run(cmd + ["--entrypoint", "/bin/sh", ref, "-ec", script + 'exec "$@"', "sh", *argv], capture_output=True, text=True)
        if r.returncode:
            raise RuntimeError(f"docker run failed: {r.stderr.strip()[-300:]}")
        return App(name, user, run, driver, outside)

    def antler():
        since = time.time()
        app = start("antler", {"BASE_URL": f"http://{ANTLER_HOST}:{port}/v1", "MODEL": "moose-medium", "API_KEY": key}, home)
        got = app.ready(probe.get("log"), deadline)
        if "error" in got:
            return app, [got["error"]]
        bad = expect_provider(got, "Antler", "Medium", block)
        # A prompt goes to the default model. When that is not ours, a prompt proves nothing, and with
        # no internet the app can retry for minutes. So a wrong default fails at once.
        if not bad:
            bad += expect_prompt(app, "Say hello.")
            if not bad:
                bad += expect_prompt(app, f"{MARKER}: change {OLD} to {NEW} in {FILE}.")
                have = app.exec(["cat", FILE]).stdout.decode("utf-8", "replace").strip()
                if have != NEW:
                    bad.append(f"the edit did not reach the file, it holds {have[:80]!r}")
            bad += expect_requests(mock, ANTLER_HOST, path, "moose-medium", f"Bearer {key}")
        for rel, data in home.items():
            now = app.exec(["sh", "-c", f'cat "$HOME/{rel}"']).stdout
            if own and rel == own["file"]:
                try:
                    rest = without_block(now, own)
                except ValueError as e:
                    bad.append(f"the user's own {rel}: {e}")
                    continue
                if rest != data:
                    bad.append(f"the user's own {rel} changed outside our block")
                bad += cleared({**home, rel: now})
            elif now != data:
                bad.append(f"the user's own {rel} changed")
        return app, bad + expect_no_key(app, key, since)

    def cleared(files):
        """The next start, with no values, on the file that holds our block. The block must be gone."""
        app = start("cleared", {}, files)
        got = app.ready(probe.get("log"), time.time() + probe.get("timeout", 60))
        if "error" in got:
            return [f"after the values are cleared: {got['error']}"]
        bad = [f"after the values are cleared: {b}" for b in expect_none(got)]
        if app.exec(["sh", "-c", f'cat "$HOME/{own["file"]}"']).stdout != home[own["file"]]:
            bad.append(f"after the values are cleared, the user's own {own['file']} is not as it was before our block")
        return bad

    def other():
        app = start("other", {"BASE_URL": f"http://{OTHER_HOST}:{port}/v1", "MODEL": "org/probe-model", "API_KEY": ""}, {})
        got = app.ready(probe.get("log"), deadline)
        if "error" in got:
            return app, [got["error"]]
        bad = expect_provider(got, OTHER_HOST, "org/probe-model", block)
        if not bad:
            bad = expect_prompt(app, "Say hello.") + expect_requests(mock, OTHER_HOST, path, "org/probe-model", f"Bearer {block['no_key_token']}" if "no_key_token" in block else None)
        return app, bad

    def none():
        app = start("none", {}, {})
        got = app.ready(probe.get("log"), deadline)
        if "error" in got:
            return app, [got["error"]]
        return app, expect_none(got)

    lines, passed = [], True
    try:
        # --internal: no way out. A model call that misses the mock fails instead of reaching a real service.
        # An app that downloads something at start is also on a second network, until its probe.log line.
        docker("network", "create", "--internal", network, check=True)
        if outside:
            docker("network", "create", outside, check=True)
        conf = {"answer": ANSWER, "marker": MARKER, "edit": {"tool": block["edit"]["tool"], "arguments": fill(block["edit"]["arguments"])}}
        docker("run", "-d", "--name", mock, "--network", network, "--network-alias", ANTLER_HOST, "--network-alias", OTHER_HOST,
               "--entrypoint", "python3", ref if kind == "driver.py" else MOCK_IMAGE, "-c", mock_source, json.dumps(conf), check=True)
        deadline = time.time() + probe.get("timeout", 60)
        with concurrent.futures.ThreadPoolExecutor(3) as pool:
            jobs = {n: pool.submit(f) for n, f in (("antler", antler), ("other", other), ("none", none))}
            for n, job in jobs.items():
                try:
                    app, bad = job.result()
                except (RuntimeError, subprocess.SubprocessError, OSError) as e:
                    app, bad = None, [f"the check itself failed: {e}"]
                lines.append(f"{'FAIL' if bad else 'ok  '} provider {n}" + "".join(f"\n       - {b}" for b in bad))
                if bad:
                    passed = False
                    if app:
                        tail = app.logs().decode("utf-8", "replace").strip().splitlines()[-15:]
                        lines += ["       last log lines:"] + [f"       | {x}" for x in tail]
        if "not_first" in block:
            lines.append(f"info provider order is not checked: {block['not_first']}")
    finally:
        for n in names:
            docker("rm", "-f", n)
        for n in filter(None, (network, outside)):
            docker("network", "rm", n)
    return passed, lines
