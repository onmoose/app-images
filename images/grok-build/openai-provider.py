#!/usr/bin/env python3
"""Write Grok Build's config for one OpenAI-compatible model, from three variables:

- GROK_BUILD_CUSTOM_BASE_URL: the endpoint, such as https://llm.example.com/v1
- GROK_BUILD_CUSTOM_MODEL: the model id to send to it
- GROK_BUILD_CUSTOM_API_KEY: its key. Optional: a server of your own may need none.

Usage: openai-provider.py <file>. start.d/provider.sh runs it at each start. It
prints the model's name, or nothing when the values are not set.

Grok Build documents custom models as `[model.<id>]` tables, and it reads them from
more than one file. The file here is /etc/grok/managed_config.toml, its documented
place for defaults that a person can change: ~/.grok/config.toml is stronger. So
nothing of the user's is written, and a default model of theirs wins. The GROK_CONFIG
variable needs no file, but Grok Build drops `[model]` tables from it.

The key is not in the file: `env_key` names the variable. With an empty variable Grok
Build sends no key, and never the user's xAI key or login. The address is in a
`[model_providers]` table and not in the model's, because only then does Grok Build open
without its sign-in screen when there is no key.
"""
import json
import os
import re
import sys
import tomllib
from urllib.parse import urlsplit


def value(name):
    return os.environ.get(name, "").strip()


def names(base_url, model):
    """(id, name). Grok Build has no provider names, so the model's name holds both.

    A model id that starts with "moose-" is Antler, moose's AI service, and the rest
    of the id is the size. The id decides and not the address, since Antler can be
    reached at more than one. Any other server is named by its host. `grok models` and
    `-m` use the id, so it is readable too.
    """
    size = re.fullmatch(r"moose-(.+)", model)
    if size:
        words = [w[0].upper() + w[1:] for w in size[1].split("-") if w]
        return "Antler", " ".join(["Antler"] + words)
    try:
        host = urlsplit(base_url).hostname
    except ValueError:
        host = None
    host = host or re.sub(r"^[a-z]+://", "", base_url, flags=re.I).split("/")[0]
    return host, f"{model} ({host})"


def user_config(wanted):
    """(id, whether the user has a default model other than ours).

    Grok Build merges tables with the same id, so an id of the user's stays theirs, and
    ours gets "-2" at the end.
    """
    home = os.environ.get("GROK_HOME") or os.path.join(os.environ["HOME"], ".grok")
    taken, text, default = set(), "", None
    for name in ("managed_config.toml", "config.toml"):
        try:
            with open(os.path.join(home, name), encoding="utf-8", errors="replace") as f:
                content = f.read()
        except OSError:
            continue
        try:
            config = tomllib.loads(content)
            for table in (config.get("model"), config.get("model_providers")):
                taken |= {k.lower() for k in table} if isinstance(table, dict) else set()
            models = config.get("models")
            default = (models.get("default") if isinstance(models, dict) else None) or default
        except tomllib.TOMLDecodeError:
            text += content.lower()  # a file that does not parse: any mention counts
    found, n = wanted, 2
    while found.lower() in taken or found.lower() in text:
        found, n = f"{wanted}-{n}", n + 1
    return found, default not in (None, found)


def toml(s):
    # A JSON string is a TOML string too, but for DEL, which TOML wants escaped.
    return json.dumps(s, ensure_ascii=False).replace("\x7f", "\\u007f")


def main():
    base_url = value("GROK_BUILD_CUSTOM_BASE_URL").rstrip("/")
    model = value("GROK_BUILD_CUSTOM_MODEL")
    if not base_url or not model:
        return
    wanted, name = names(base_url, model)
    model_id, has_default = user_config(wanted)
    # Grok Build asks one of xAI's models for a session's title. With no xAI login it
    # would ask our server for that model, and a session with no title is not listed on
    # the project page. With no key it sends this value as it is, so then it must be the
    # server's own model id. A user with a default of their own keeps the titles as they
    # were, so their chats do not go to our server.
    summary = model_id if value("GROK_BUILD_CUSTOM_API_KEY") else model
    summary = "" if has_default else f"session_summary = {toml(summary)}\n"
    config = f"""\
# Made at each start by /opt/moose-terminal/openai-provider.py. A change here is lost.
[models]
default = {toml(model_id)}
{summary}
[model_providers.{toml(model_id)}]
base_url = {toml(base_url)}
api_backend = "chat_completions"

[model.{toml(model_id)}]
name = {toml(name)}
model = {toml(model)}
model_provider = {toml(model_id)}
env_key = "GROK_BUILD_CUSTOM_API_KEY"
"""
    with open(sys.argv[1], "w", encoding="utf-8") as f:
        f.write(config)
    print(name)


main()
