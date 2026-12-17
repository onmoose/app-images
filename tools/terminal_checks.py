"""Checks for terminal apps, run by the probe in tools/build.py after the page answers.

A terminal app builds on moose-terminal. Its app.yml names commands, flags and a session
layout that our packaging and the app's CLI must both still honor. Renovate moves the CLI's
version every week and merges on a green build, so these checks are what catch a new version
that renamed a flag, dropped a command, or changed where it keeps its sessions.

They run with `docker exec` inside the probe container, once per identity in `as:`, and only
where they apply. What applies is read from the image itself, never from upstream.yml:

  commands   every command in app.yml resolves, and every /opt/moose-terminal file it names exists
  flags      every flag in app.yml appears in the CLI's own --help
  status     auth.status finishes in time and says "not logged in" (the probe holds no login)
  sessions   fixture sessions (tests/terminal/<image>/) show on the page, once, in the right project
  start      POST /start opens a tmux session, and after 10 seconds the CLI is still running in it
  end        when the CLI is killed, the tmux session ends (no shell is left) and attach.js writes the end code;
             a plain detach writes no code and leaves the session (from moose-terminal 13)

Nothing after a real login is covered. That needs a secret, and this repo never gives one to a build.
"""
import html
import http.client
import io
import json
import os
import re
import shlex
import subprocess
import tarfile
import time
import urllib.parse

import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HELPER = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "terminal_container.py"), encoding="utf-8").read()
BASE = "/opt/moose-terminal"
# The base's own limits (server.js): auth.status gets 10 seconds, and spawnSync kills it after that.
STATUS_TIMEOUT = 10
# How long a session must live. The CLI shows its login screen and waits.
SESSION_WAIT = 10
# The first moose-terminal revision these checks are written for and tested against. A project
# card on the page (data-folder) exists from revision 9, and a New session that starts in one click
# when the app has no launch options from revision 12. Older bases answer the project endpoints in
# other ways, so `sessions` and `start` skip for them, and the skip line names the base. For this
# revision and newer, a missing page or card is a FAIL: it means a change broke what the checks need.
MIN_BASE = 12
# The first moose-terminal revision where the session ends with the CLI. Older bases fall back to a
# shell, which is what the `end` check exists to catch, so on them it skips.
END_BASE = 13
# What attach.js writes when a session ended (static/term.js reads it): OSC 7681 ; ended BEL.
END_CODE = "\x1b]7681;ended\x07"
SHELLS = {"bash", "sh", "dash", "session.sh"}


class Box:
    """One probe container, seen as one identity."""

    def __init__(self, name, user, netloc):
        self.name, self.user, self.netloc = name, user, netloc

    def exec(self, argv, stdin=None, timeout=120):
        return subprocess.run(["docker", "exec", "-i", "--user", self.user, self.name] + argv,
                              input=stdin, capture_output=True, timeout=timeout)

    def ask(self, req, timeout=120):
        r = self.exec(["python3", "-c", HELPER, json.dumps(req)], timeout=timeout)
        try:
            out = json.loads(r.stdout)
        except ValueError:
            return {"error": f"helper failed: {r.stderr.decode('utf-8', 'replace').strip()[-300:]}"}
        return out

    def http(self, method, path, form=None):
        conn = http.client.HTTPConnection(self.netloc, timeout=30)
        headers = {"Origin": f"http://{self.netloc}"}
        body = None
        if form is not None:
            body = urllib.parse.urlencode(form, doseq=True)
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        conn.request(method, path, body, headers)
        r = conn.getresponse()
        data = r.read().decode("utf-8", "replace")
        out = (r.status, dict(r.getheaders()), data)
        conn.close()
        return out


def serves_page(box):
    """True when this port serves the base's project page. opencode runs its own UI instead."""
    try:
        status, _, body = box.http("GET", "/")
    except (OSError, http.client.HTTPException):
        return False
    return status == 200 and "/static/app.js" in body and "<main>" in body


def declaration(box):
    r = box.exec(["cat", f"{BASE}/app.yml"])
    if r.returncode != 0:
        return None
    return yaml.safe_load(r.stdout) or {}


def argv_list(value):
    return value if isinstance(value, list) and value and all(isinstance(a, str) for a in value) else None


def declared_commands(decl):
    """[(label, argv)] for every command app.yml declares. A bad shape is returned as argv None."""
    found = []
    for key in ("status", "login", "logout"):
        if key in (decl.get("auth") or {}):
            found.append((f"auth.{key}", (decl["auth"])[key]))
    if "list" in (decl.get("sessions") or {}):
        found.append(("sessions.list", decl["sessions"]["list"]))
    for o in decl.get("launch_options") or []:
        if "prepare" in o:
            found.append((f"launch_options[{o.get('id')}].prepare", o["prepare"]))
    return found


def command_words(argv):
    """The words that must resolve on PATH, and the /opt/moose-terminal files named.
    `sh -c "codex remote-control stop; codex logout"` names two commands inside one string.
    """
    words, tokens = [argv[0]], list(argv[1:])
    if os.path.basename(argv[0]) in ("sh", "bash", "dash") and "-c" in argv[1:-1]:
        script = argv[argv.index("-c") + 1]
        for part in re.split(r"&&|\|\||;|\||\n", script):
            try:
                parts = shlex.split(part)
            except ValueError:
                parts = part.split()
            if parts:
                words.append(parts[0])
            tokens += parts[1:]
    return words, [t for t in tokens if t.startswith(BASE + "/")]


def check_commands(box, decl):
    commands = declared_commands(decl)
    if not commands:
        return "skip", "app.yml declares no commands"
    names, files = set(), set()
    for label, argv in commands:
        if not argv_list(argv):
            return "FAIL", f"{label} must be a list of strings, got {argv!r}"
        w, f = command_words(argv)
        names.update(w)
        files.update(f)
    found = box.ask({"op": "which", "names": sorted(names)})
    here = box.ask({"op": "exists", "paths": sorted(files)}) if files else {}
    if "error" in found or "error" in here:
        return "FAIL", found.get("error") or here.get("error")
    bad = [f"{n} is not on PATH" for n in sorted(names) if not found.get(n)]
    bad += [f"{p} does not exist" for p in sorted(files) if not here.get(p)]
    if bad:
        return "FAIL", "; ".join(bad)
    return "ok", f"{len(commands)} commands resolve ({', '.join(sorted(names))})"


def declared_flags(decl):
    """[(where, flag)]: a dash flag, or a subcommand word like codex's resume."""
    flags = []
    sessions = decl.get("sessions") or {}
    for key in ("resume_flag", "new_id_flag"):
        if sessions.get(key):
            flags.append((f"sessions.{key}", str(sessions[key])))
    for o in decl.get("launch_options") or []:
        for token in str(o.get("flag", "")).split():
            if token.startswith("-"):
                flags.append((f"launch_options[{o.get('id')}].flag", token))
    return flags


def flag_in(flag, text):
    return re.search(r"(?<![\w-])" + re.escape(flag) + r"(?![\w-])", text) is not None


def check_flags(box, decl):
    info = box.ask({"op": "cli"})
    if "error" in info:
        return "FAIL", info["error"]
    if not info.get("command"):
        return "skip", "no MOOSE_TERMINAL_COMMAND (a plain shell)"
    if not info.get("command_path"):
        return "FAIL", f"{info['command']} (MOOSE_TERMINAL_COMMAND) is not on PATH"
    cli, cli_path = info.get("cli"), info.get("cli_path")
    if not cli_path:
        return "FAIL", f"{info['command']} is a wrapper, but the CLI it runs with `exec` was not found on PATH"
    flags = declared_flags(decl)
    if not flags:
        return "ok", f"{cli} is installed; app.yml declares no flags"
    mine = [(w, f) for w, f in flags if f.startswith("--moose-")]
    real = [(w, f) for w, f in flags if not f.startswith("--moose-")]
    # A CLI can print its help on stderr, so both are read.
    helps = {}

    def help_of(*sub):
        if sub not in helps:
            r = box.ask({"op": "run", "argv": [cli, *sub, "--help"], "timeout": 30}, timeout=60)
            if r.get("rc") is None or "error" in r:
                helps[sub] = (False, r.get("error") or "no answer within 30 seconds")
            else:
                helps[sub] = (r["rc"] == 0, (r.get("out") or "") + (r.get("err") or ""))
        return helps[sub]

    bad = []
    for where, flag in real:
        if flag.startswith("-"):
            ok, text = help_of()
            if not ok:
                bad.append(f"`{cli} --help` failed: {text.strip()[:200]}")
                break
            if not flag_in(flag, text):
                bad.append(f"{where} {flag} is not in `{cli} --help`")
        else:
            # A word with no dash is a subcommand (codex resume): its own help must work.
            ok, text = help_of(flag)
            if not ok:
                bad.append(f"{where} {flag} is not a subcommand: `{cli} {flag} --help` failed: {text.strip()[:200]}")
            elif text == help_of()[1]:
                # A CLI that does not know the word can fall back to its root help and exit 0.
                bad.append(f"{where} {flag} is not a subcommand: `{cli} {flag} --help` prints the same as `{cli} --help`")
    if bad:
        return "FAIL", "; ".join(bad)
    note = f"{len(real)} flags found in `{cli} --help`: {', '.join(f for _, f in real)}"
    if mine:
        note += f"; skipped {', '.join(f for _, f in mine)} (ours, read by a wrapper script, not a CLI flag)"
    return "ok", note


def check_status(box, decl):
    cmd = (decl.get("auth") or {}).get("status")
    if cmd is None:
        return "skip", "no auth.status declared"
    if not argv_list(cmd):
        return "FAIL", f"auth.status must be a list of strings, got {cmd!r}"
    # Run through the same environment the page server uses. The page is not asked as well: GET /
    # runs auth.status again, and two cold runs in a row could time out on a slow runner. The
    # sessions and start checks load the page anyway.
    r = box.ask({"op": "run", "argv": cmd, "timeout": STATUS_TIMEOUT}, timeout=STATUS_TIMEOUT + 30)
    if "error" in r:
        return "FAIL", r["error"]
    # The page treats a timeout, or a command that cannot run, as "signed out". That would hide a
    # broken command, so here each of them is a FAIL.
    if r.get("timeout"):
        return "FAIL", f"auth.status did not finish in {STATUS_TIMEOUT} s (the page kills it then)"
    if r.get("missing"):
        return "FAIL", f"auth.status could not run: {r.get('error')}"
    text = (r.get("out") or "") + (r.get("err") or "")
    if r["rc"] in (126, 127):
        return "FAIL", f"auth.status crashed: exit {r['rc']} (command not found or not executable). Output: {text.strip()[:200]}"
    if "Traceback (most recent call last)" in text:
        return "FAIL", f"auth.status crashed with a Python traceback: {text.strip()[-300:]}"
    if r["rc"] == 0:
        return "FAIL", f"auth.status exits 0 (logged in) but the probe holds no login. Output: {(r.get('out') or '').strip()[:200]}"
    return "ok", f"auth.status exits {r['rc']} in {r['seconds']} s (not logged in)"


def make_project(box, name):
    """Make and add a project through the page's own endpoints, like the Add project dialog."""
    status, _, body = box.http("POST", "/folders", {"in": "projects", "name": name})
    # 409 is also what the server answers for any other mkdir error (a folder that is not writable),
    # so only its "already there" message counts as fine. That happens when an earlier check made it.
    if status != 200 and not (status == 409 and "already there" in body):
        return f"POST /folders answered {status}: {body[:200]}"
    status, _, body = box.http("POST", "/projects", {"folder": f"projects/{name}"})
    if status != 200:
        return f"POST /projects answered {status}: {body[:200]}"
    return None


def project_cards_missing(box):
    """None when the base page can add a project and shows it as a card. Else why not."""
    err = make_project(box, "probe-capability")
    if err:
        return err
    status, _, page = box.http("GET", "/")
    if 'data-folder="projects/probe-capability"' not in page:
        return "an added project has no card on the page"
    return None


def card_names(page, rel):
    """The session names in one project's card on the page."""
    start = page.find(f'<div class="card" data-folder="{html.escape(rel, quote=True)}"')
    if start < 0:
        return None
    end = page.find('<div class="card"', start + 10)
    card = page[start:end if end > 0 else len(page)]
    return [html.unescape(n) for n in re.findall(r'<span class="name">([^<]*)', card)]


def fixture_tar(folder):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tar:
        tar.add(folder, arcname=".")
    return buf.getvalue()


def check_sessions(box, decl, image):
    sessions = decl.get("sessions") or {}
    if not (sessions.get("dir") or sessions.get("list")):
        return "skip", "app.yml declares no sessions.dir or sessions.list"
    folder = os.path.join(ROOT, "tests", "terminal", image)
    expected_file = os.path.join(folder, "expected.json")
    if not os.path.isfile(expected_file):
        return "FAIL", f"app.yml declares sessions, so tests/terminal/{image}/ needs home/ and expected.json (see README)"
    with open(expected_file, encoding="utf-8") as f:
        expected = json.load(f)["projects"]
    for name in expected:
        err = make_project(box, name)
        if err:
            return "FAIL", err
    # The files go in as the identity under test, so they belong to the uid the app runs as.
    # tar --no-same-owner keeps it from trying chown, which cap_drop: ALL forbids.
    r = box.exec(["sh", "-c", 'cd "$HOME" && tar -x --no-same-owner -f -'], stdin=fixture_tar(os.path.join(folder, "home")))
    if r.returncode != 0:
        return "FAIL", f"could not copy the fixture into HOME: {r.stderr.decode('utf-8', 'replace').strip()}"
    status, _, page = box.http("GET", "/")
    if status != 200:
        return "FAIL", f"GET / answered {status}"
    bad, shown = [], 0
    for rel, want in expected.items():
        names = card_names(page, f"projects/{rel}")
        if names is None:
            bad.append(f"no card for project {rel}")
            continue
        for n in want.get("show", []):
            if names.count(n) != 1:
                bad.append(f"in {rel}, {n!r} shows {names.count(n)} times, not once (the card has {names})")
            else:
                shown += 1
        for n in want.get("hide", []):
            if n in names:
                bad.append(f"in {rel}, {n!r} must not show, but it does")
    if bad:
        return "FAIL", "; ".join(bad)
    hidden = sum(len(w.get("hide", [])) for w in expected.values())
    return "ok", f"{shown} fixture sessions show once, {hidden} stay hidden, in {len(expected)} projects"


def check_start(box, cli_words):
    """Start a session like the New session button, and see that the CLI lives on."""
    name = "probe-start"
    err = make_project(box, name)
    if err:
        return "FAIL", err
    status, headers, body = box.http("POST", "/start", {"folder": f"projects/{name}"})
    location = headers.get("Location", "")
    if status != 303 or "?t=" not in location:
        return "FAIL", f"POST /start answered {status} {location}: {re.sub('<[^>]+>', ' ', body)[:200].strip()}"
    session = urllib.parse.parse_qs(urllib.parse.urlparse(location).query)["t"][0]  # "?t=" is in location, checked above
    conf = f"{BASE}/tmux.conf"

    def pane():
        r = box.ask({"op": "run", "argv": ["tmux", "-f", conf, "list-sessions", "-F", "#{session_name} #{pane_pid}"]})
        for line in (r.get("out") or "").splitlines():
            n, _, pid = line.partition(" ")
            if n == session:
                return int(pid)
        return None

    if pane() is None:
        return "FAIL", f"POST /start answered, but tmux has no session {session}"
    if not cli_words:
        return "ok", f"session {session} exists (a plain shell, nothing more to check)"
    time.sleep(SESSION_WAIT)
    pid = pane()
    if pid is None:
        return "FAIL", f"the tmux session {session} ended within {SESSION_WAIT} s"
    procs = box.ask({"op": "tree", "pid": pid})
    alive = [p for p in procs if p["comm"] not in SHELLS and any(w in p["cmd"] for w in cli_words)]
    if not alive:
        shown = box.ask({"op": "run", "argv": ["tmux", "-f", conf, "capture-pane", "-p", "-t", f"={session}:"]})
        text = "\n".join(l for l in (shown.get("out") or "").splitlines() if l.strip())[-400:]
        return "FAIL", (f"after {SESSION_WAIT} s the session holds only a shell, the CLI ({'/'.join(cli_words)}) has ended. "
                        f"Processes: {[p['cmd'] for p in procs]}. Last screen: {text}")
    return "ok", f"after {SESSION_WAIT} s `{alive[0]['cmd'][:60]}` still runs in session {session}"


def check_end(box, words):
    """End the CLI in a session and see the session go, as a tab sees it.

    A session that only falls back to a shell would pass `start`, and the user would find a
    shell they did not ask for. This kills the CLI like a crash and needs the tmux session to be
    gone, with the end code written by attach.js. A detach must leave the session and write no code.
    """
    if not words:
        return "skip", "a plain shell base: the session is a shell by design"
    name = "probe-end"
    err = make_project(box, name)
    if err:
        return "FAIL", err
    seen = []
    for mode in ("detach", "exit"):
        status, headers, body = box.http("POST", "/start", {"folder": f"projects/{name}"})
        location = headers.get("Location", "")
        if status != 303 or "?t=" not in location:
            return "FAIL", f"POST /start answered {status} {location}: {re.sub('<[^>]+>', ' ', body)[:200].strip()}"
        session = urllib.parse.parse_qs(urllib.parse.urlparse(location).query)["t"][0]
        r = box.ask({"op": "attach", "session": session, "folder": f"projects/{name}", "words": words,
                     "mode": mode, "shells": sorted(SHELLS)}, timeout=90)
        if "error" in r:
            return "FAIL", r["error"]
        shown = re.sub(r"\s+", " ", re.sub(r"\x1b(\[[0-9;?]*[A-Za-z]|\(B)", "", r["out"]))[-200:].strip()
        if mode == "detach":
            # attach.js must have returned on its own. If it was killed at the time limit, the
            # keys never detached it, and "no code" would prove nothing.
            if not r["exited"]:
                return "FAIL", f"Ctrl+B d did not detach attach.js within the time limit, so the detach case was not tested. Screen: {shown}"
            if r["gone"] or END_CODE in r["out"]:
                return "FAIL", f"a plain detach must leave the session and write no end code (session gone: {r['gone']}, code: {END_CODE in r['out']})"
            box.ask({"op": "run", "argv": ["tmux", "-f", f"{BASE}/tmux.conf", "kill-session", "-t", f"={session}"]})
            continue
        if not r["killed"]:
            return "FAIL", f"the CLI ({'/'.join(words)}) did not run in the session within 15 s, so its end could not be tested. Screen: {shown}"
        if not r["gone"]:
            return "FAIL", (f"after the CLI was killed ({r['killed'][0]}) the tmux session {session} is still there, "
                            f"so the user lands in a shell. Check session.sh. Screen: {shown}")
        if END_CODE not in r["out"]:
            return "FAIL", f"the session ended, but attach.js did not write the end code (ESC ] 7681 ; ended BEL). It wrote: {shown}"
        seen.append(r["killed"][0])
    return "ok", f"killing `{seen[0]}` ended the session and attach.js wrote the end code; a detach wrote none"


def cli_words(box):
    info = box.ask({"op": "cli"})
    return [w for w in (info.get("command"), info.get("cli")) if w]


def run_checks(box, image, base=None):
    """Run every check that applies. Returns (ok, [lines]).

    `base` is the number of the moose-terminal image this one builds on (None when unknown).
    Only a base older than MIN_BASE may skip checks because its page differs. On a current base,
    a page or a project card that is not there is a FAIL, never a skip.
    """
    start = time.time()
    lines, ok = [], True
    old = base is not None and base < MIN_BASE
    pre_end = base is not None and base < END_BASE

    def report(check, status, text):
        nonlocal ok
        lines.append(f"{status:<4} {check}: {text}")
        if status == "FAIL":
            ok = False

    def guarded(check, fn, *args):
        # One broken check must not end the build with a traceback: the other identity still runs.
        try:
            report(check, *fn(*args))
        except Exception as e:  # noqa: BLE001 (every kind of error is a FAIL line for this check)
            report(check, "FAIL", f"the check itself failed: {type(e).__name__}: {e}")

    if not serves_page(box):
        if old:
            return True, [f"skip terminal checks: the page of moose-terminal {base} (older than {MIN_BASE}) is not the one these checks read"]
        return False, ["FAIL page: the port does not serve the moose-terminal project page (GET / has no /static/app.js and <main>)"]
    # An image with no app.yml (oh-my-pi, herdr, moose-terminal) gets the page's defaults. Each
    # check then says why it has nothing to do.
    try:
        decl = declaration(box) or {}
    except Exception as e:  # noqa: BLE001
        report("app.yml", "FAIL", f"could not read it: {type(e).__name__}: {e}")
        decl = {}
    guarded("commands", check_commands, box, decl)
    guarded("flags", check_flags, box, decl)
    guarded("status", check_status, box, decl)
    if old:
        for check in ("sessions", "start"):
            report(check, "skip", f"moose-terminal {base} is older than {MIN_BASE}: its page has no project cards to read")
    else:
        # On a current base the project endpoints and cards must work. A problem is a FAIL.
        try:
            err = project_cards_missing(box)
        except Exception as e:  # noqa: BLE001
            err = f"{type(e).__name__}: {e}"
        if err:
            for check in ("sessions", "start"):
                report(check, "FAIL", f"the base page cannot add a project: {err}")
        else:
            guarded("sessions", check_sessions, box, decl, image)
            guarded("start", lambda: check_start(box, cli_words(box)))
            if pre_end:
                report("end", "skip", f"moose-terminal {base} is older than {END_BASE}: its session falls back to a shell")
            else:
                guarded("end", lambda: check_end(box, cli_words(box)))
    lines.append(f"info terminal checks took {time.time() - start:.0f} s")
    return ok, lines
