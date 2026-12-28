#!/usr/bin/env python3
"""Add one OpenAI-compatible provider to Codex, from three variables:

- CODEX_CUSTOM_BASE_URL: the endpoint, such as https://llm.example.com/v1
- CODEX_CUSTOM_MODEL: the model id to send to it
- CODEX_CUSTOM_API_KEY: its key. Optional: a server of your own may need none.

Codex speaks only OpenAI's Responses API, so the server must answer on
<base URL>/responses. One that only has /chat/completions does not work.

Codex has no variables for this, but it reads a system config file,
/etc/codex/config.toml, under the user's own ~/.codex/config.toml. In this image
that path is a link to OURS below, and this script writes that file. Every
Codex reads it: a new or resumed session, the background service, and a `codex`
typed in a shell. The user's own file is stronger, so their choices win.

The file names the key's variable and does not hold the key.

Usage:
  codex-provider.py start           write the files, at each start of the app
  codex-provider.py session ARGS    write them again (the user may have picked
                                    another default), and print the extra
                                    arguments this session needs, one per line
"""
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
import urllib.parse

OURS = "/tmp/moose-terminal/codex"
CONFIG = os.path.join(OURS, "config.toml")
CATALOG = os.path.join(OURS, "models.json")
# OpenAI's own model list, for a session that is not on our provider.
OPENAI_CATALOG = os.path.join(OURS, "openai-models.json")
INSTRUCTIONS = "/opt/codex/instructions.md"
BUILT_IN = {"openai", "ollama", "lmstudio", "amazon-bedrock", "amazon-bedrock-runtime", "gcp"}

CODEX_HOME = os.path.join(os.environ.get("HOME", "/tmp"), ".codex")
USER_CONFIG = os.path.join(CODEX_HOME, "config.toml")
# The providers and models this script gave to Codex. The user can save one as
# their default inside Codex, and that must go when moose gives another one.
GIVEN = os.path.join(CODEX_HOME, "moose-provider.json")


def value(name):
    return os.environ.get(name, "").strip()


def write(path, text):
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    tmp = f"{path}.{os.getpid()}.tmp"
    with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, path)


def read_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def user_config():
    """The user's config, or {} when there is none or it is broken. Codex reports a broken one itself."""
    try:
        with open(USER_CONFIG, "rb") as f:
            return tomllib.load(f)
    except (OSError, ValueError):
        return {}


def wanted(user):
    """(id, name of the model, model id, base URL, name) of our provider, or None."""
    base_url, model = value("CODEX_CUSTOM_BASE_URL").rstrip("/"), value("CODEX_CUSTOM_MODEL")
    if not base_url or not model:
        return None
    # A model id that starts with "moose-" is Antler, moose's AI service, and the
    # rest is its size. Any other server goes by its host. Codex shows the
    # provider's id in some places and its name in others, so both are the same.
    if model.startswith("moose-") and len(model) > 6:
        provider, label = "Antler", model[6:].replace("-", " ").title()
    else:
        url = base_url if "://" in base_url else "//" + base_url
        provider, label = urllib.parse.urlsplit(url).hostname or base_url, model
    # Codex merges two providers with one id. A provider of the user's with this
    # id would then get our key, so ours takes another id.
    taken = BUILT_IN | set(user.get("model_providers") or {})
    free, n = provider, 2
    while free in taken:
        free, n = f"{provider}-{n}", n + 1
    return free, label, model, base_url, provider


def forget_old(user, ours):
    """Drop a saved default that names a provider or model we no longer give.

    Codex saves a pick from its own menus as top level `model` or
    `model_provider` lines. Codex does not start with a provider it does not know,
    and another server refuses the old model. Only those lines go, and only when
    they hold a value we gave before. The rest of the file stays byte for byte.
    """
    given = read_json(GIVEN)
    current = {"model_provider": ours and ours[0], "model": ours and ours[2]}
    old = {"model_provider": given.get("providers") or [], "model": given.get("models") or []}
    drop = {k for k in old if user.get(k) in old[k] and user.get(k) != current[k]}
    if user.get("model_provider") in (user.get("model_providers") or {}):
        drop.clear()  # a provider of the user's own, so the model is theirs too
    if "model" in drop and user.get("model_reasoning_effort") == "none":
        drop.add("model_reasoning_effort")  # Codex saves it in the same step, and our model has only "none"
    if drop:
        with open(USER_CONFIG, encoding="utf-8", newline="") as f:
            lines = f.read().splitlines(keepends=True)
        kept, top = [], True
        for line in lines:
            top = top and not line.lstrip().startswith("[")
            key = re.match(r"\s*(\w+)\s*=", line)
            if not (top and key and key.group(1) in drop):
                kept.append(line)
        text = "".join(kept)
        left = tomllib.loads(text)
        if left != {k: v for k, v in user.items() if k not in drop}:
            raise ValueError(f"could not take {', '.join(sorted(drop))} out of {USER_CONFIG}")
        write(USER_CONFIG, text)
        user = left
    if ours:
        now = {"providers": sorted({*old["model_provider"], ours[0]}), "models": sorted({*old["model"], ours[2]})}
        if now != given:
            write(GIVEN, json.dumps(now))
    elif os.path.exists(GIVEN):
        os.remove(GIVEN)
    return user


def is_default(user, ours):
    """A new session is on ours, unless the user chose another provider or model as their default."""
    provider = user.get("model_provider")
    return provider == ours[0] or (provider is None and user.get("model") in (None, ours[2]))


def write_files(user, ours):
    provider, label, model, base_url, name = ours
    q = lambda s: json.dumps(s, ensure_ascii=False)  # a JSON string is a TOML string
    lines = ["# Written at each start by codex-provider.py. Do not edit."]
    if is_default(user, ours):
        # No `model` here: it would also reach a session on OpenAI. Codex takes
        # the first model of the catalog instead. The two memory models are ones
        # Codex calls on its own, and their defaults are OpenAI's.
        lines += [f"model_provider = {q(provider)}", f"model_catalog_json = {q(CATALOG)}", "",
                  "[memories]", f"extract_model = {q(model)}", f"consolidation_model = {q(model)}"]
    lines += ["", f"[model_providers.{q(provider)}]", f"name = {q(name)}", f"base_url = {q(base_url)}",
              'wire_api = "responses"']
    # With env_key set and the variable empty, Codex refuses to send anything.
    if value("CODEX_CUSTOM_API_KEY"):
        lines.append('env_key = "CODEX_CUSTOM_API_KEY"')
    # Codex saves the shell's environment in ~/.codex/shell_snapshots, and passes it
    # to every command the agent runs. The key does not belong in either.
    lines += ["", "[shell_environment_policy.filters]", '"CODEX_CUSTOM_API_KEY" = "exclude"']
    with open(INSTRUCTIONS, encoding="utf-8") as f:
        instructions = f.read()
    # Codex's documented shape for a model it does not know. The instructions are
    # the ones Codex itself uses for such a model.
    entry = {
        "slug": model, "display_name": label,
        "description": "Antler, moose's AI service" if name == "Antler" else f"From {name}",
        "base_instructions": instructions, "supported_reasoning_levels": [], "shell_type": "shell_command",
        "visibility": "list", "supported_in_api": True, "priority": 0, "support_verbosity": False,
        "truncation_policy": {"mode": "tokens", "limit": 10000}, "experimental_supported_tools": [],
        "input_modalities": ["text"], "context_window": 128000,
    }
    write(CATALOG, json.dumps({"models": [entry]}))
    write(CONFIG, "\n".join(lines) + "\n")


def codex(*args, home=None):
    env = dict(os.environ, **({"CODEX_HOME": home} if home else {}))
    return subprocess.run(["codex", *args], env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)


def start():
    shutil.rmtree(OURS, ignore_errors=True)
    user = user_config()
    ours = wanted(user)
    user = forget_old(user, ours)
    if not ours:
        if value("CODEX_CUSTOM_BASE_URL") or value("CODEX_CUSTOM_MODEL"):
            print("OpenAI-compatible provider: off, it needs both a base URL and a model")
        return
    try:
        bundled = codex("debug", "models", "--bundled")
        if bundled.returncode == 0 and json.loads(bundled.stdout).get("models"):
            write(OPENAI_CATALOG, bundled.stdout)
        # Ask Codex to read the files once, with an empty home. A new version may
        # refuse them, and then no session would start.
        write_files({}, ours)
        with tempfile.TemporaryDirectory() as home:
            seen = codex("debug", "models", home=home)
        if seen.returncode or [m["slug"] for m in json.loads(seen.stdout)["models"]] != [ours[2]]:
            raise ValueError("Codex did not take our config: " + seen.stderr.strip()[-300:])
        write_files(user, ours)
    except Exception:
        shutil.rmtree(OURS, ignore_errors=True)
        raise
    print(f"OpenAI-compatible provider: on, {ours[4]} / {ours[1]}"
          + ("" if is_default(user, ours) else ", the default is left to your own config"))


def thread_provider(args):
    """The provider a resumed thread was on, or None."""
    if len(args) < 2 or args[0] != "resume" or not re.fullmatch(r"[0-9a-f-]{36}", args[1]):
        return None
    for path in glob.glob(os.path.join(CODEX_HOME, "sessions", "*", "*", "*", f"rollout-*-{args[1]}.jsonl")):
        with open(path, encoding="utf-8") as f:
            return (json.loads(f.readline()).get("payload") or {}).get("model_provider")
    return None


def session(args):
    user = user_config()
    # No file means that the start step found no values, or that Codex refused ours.
    ours = wanted(user) if os.path.exists(CONFIG) else None
    if ours:
        write_files(user, ours)
    old = thread_provider(args)
    known = BUILT_IN | set(user.get("model_providers") or {})
    if old and old not in known and not (ours and old == ours[0]):
        # A provider we gave before. With none named here, Codex stops with an error. With one, it
        # shows the old chat, says that its provider is gone, and offers to go on in a new chat.
        return ["-c", f"model_provider={json.dumps(ours[0] if ours else 'openai')}"]
    if not ours:
        return []
    if old == ours[0]:
        # A thread keeps its provider and its model, and the model may have changed since.
        return ["-c", f"model={json.dumps(ours[2])}"]
    if old:
        # A thread on OpenAI or on a provider of the user's stays there, so it needs the models of that side.
        if is_default(user, ours) and os.path.exists(OPENAI_CATALOG):
            return ["-c", f"model_catalog_json={json.dumps(OPENAI_CATALOG)}"]
        return []
    if user.get("model_provider") == ours[0] and user.get("model") not in (None, ours[2]):
        # The user switched to ours inside Codex, and still has a model of another provider saved.
        return ["-c", f"model={json.dumps(ours[2])}"]
    return []


if sys.argv[1:2] == ["session"]:
    print("\n".join(session(sys.argv[2:])))
else:
    start()
