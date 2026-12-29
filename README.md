# app-images

Container images that [moose](https://github.com/onmoose/os) builds for apps whose upstream publishes none.

moose installs apps from prebuilt images. Some good apps never publish one: their docs say "clone and run `pnpm dev`", or their compose only has `build:`. For those, this repo builds the image from upstream's own source and publishes it to `ghcr.io/onmoose/<image>`.

This repo holds **packaging only**. It never changes an app's code. A fix to the app goes upstream as a pull request. When upstream starts publishing its own image, we switch to theirs and delete the folder here.

It also builds moose's **terminal apps**: command-line tools such as AI coding agents, opened in a browser tab. They build on one base image, `moose-terminal`, whose small project page and start script are our own source (`images/moose-terminal/src/`). Some of these tools come as an npm package or a GitHub release binary, not as a git repo to build. See [Other kinds of source](#other-kinds-of-source).

A terminal app that ships **its own web UI** builds on the base for the tools it brings (git, gh, Node, Python, ripgrep, mise) and runs its own server instead of the base's project page. `images/opencode` is the first one: `opencode serve`, behind a small proxy on port 4096 that adds the server password OpenCode always asks for.

An app image can give its project page a logo: put `logo.svg` (or `logo.png`) in `/opt/moose-terminal/`, for example with `COPY logo.svg /opt/moose-terminal/logo.svg`. The page then shows the logo in place of the app name (the name stays as the image's `alt` text). An image with no logo shows the name as text. Keep the logo's license in the comment next to that `COPY` line.

## How it works

One folder per image under `images/`. A folder points at the upstream repo at a pinned commit. There are no forks: the build fetches exactly that commit and builds it.

```
images/<image>/
  upstream.yml   # where the source comes from, and how to probe the result
  Dockerfile     # ours, only when upstream has none
  ...            # any file our Dockerfile needs (it sees this folder as the `packaging` context)
```

Every build runs a **probe** before anything is published. The probe runs the image the way moose runs every app: `--cap-drop ALL` and `no-new-privileges`, once as root and once as uid 10001, and waits for the app to answer. It also fails an image whose start binary carries file capabilities, since the kernel refuses to run those under `cap_drop: ALL`. An image that fails the probe is never pushed.

### Checks for terminal apps

A terminal app also gets checks in the probe. Renovate moves the app's CLI to its newest release every week and merges on a green build, so these checks are what catch a release that broke our packaging. They run with `docker exec` after the page answers, as both identities (root and uid 10001). `as:` only decides whether a failure counts: a failure as an identity that `as:` leaves out is printed as `info`, as for the rest of the probe. The code is `tools/terminal_checks.py`, and the part that runs inside the container is `tools/terminal_container.py`. Nothing is added to an image.

Each check runs only where it applies. That is read from the image itself (does it start through `/opt/moose-terminal/start.sh`, does `/opt/moose-terminal/app.yml` exist, does the port serve the project page), so `upstream.yml` has no new keys. A check that does not apply prints `skip` with the reason. An image that does not start through `start.sh` (`opencode`) gets none of them, and the probe prints a `skip` line. A terminal app with no `probe.port` fails the probe, because start.sh always runs the page server, and without a port every check would be skipped and the build would look green.

**Older bases.** `sessions` and `start` read the project cards of the page, which exist from moose-terminal 9, and they are tested from moose-terminal 12 (the first with a one-click New session). The probe reads the number from the `FROM ghcr.io/onmoose/moose-terminal:<N>@...` line of the image's Dockerfile (for the `moose-terminal` folder, its own `revision:`). Only when N is below 12 do `sessions` and `start` print `skip` with N in the line, and the whole set skips if the page is not the one the checks read. For N of 12 or more, a page that is missing, a project that cannot be added (for example `/moose/projects` is not writable) or a card that is not there is a `FAIL`, never a skip. The cutoff is `MIN_BASE` in `tools/terminal_checks.py`. If a check cannot run (a crash or a timeout inside the check itself), that check prints a `FAIL` line and the other identity still runs.

| Check | What it catches |
| --- | --- |
| `commands` | A command in `app.yml` (`auth.*`, `sessions.list`, `launch_options[].prepare`) is not on PATH, or a file under `/opt/moose-terminal` that it names is missing. A `sh -c "..."` string is read command by command. |
| `flags` | `resume_flag`, `new_id_flag` or a launch option's `flag` is not in the CLI's own `--help` (a word like codex's `resume` must be a subcommand whose `--help` works and prints something other than the root `--help`, since a CLI can answer an unknown word with its root help). The CLI is the first word of `MOOSE_TERMINAL_COMMAND`, or what a wrapper script `exec`s (`codex-session` runs `codex`). A flag that starts with `--moose-` is ours, read by a wrapper, so it is skipped and the line says so. |
| `status` | `auth.status` does not finish in the 10 seconds the page allows, or exits 0 (logged in) while the probe holds no login, exits 126 or 127 (command not found), or prints a Python traceback. The page treats a timeout or a crash as signed out, so only this check can see them. The page is not asked as well, because `GET /` would run the command a second time. |
| `sessions` | An app with `sessions.dir` or `sessions.list` must list its saved sessions. The check copies fixture files into the data dir (owned by the identity), adds two projects through the page's own endpoints, and reads the project cards on `GET /`. Each name in `expected.json` under `show` must appear once. Each name under `hide` must not appear. |
| `start` | `POST /start` with no options opens a tmux session, and after 10 seconds the CLI is still running in it (not only the bash that `session.sh` falls back to). Signed out, the CLI waits at its login screen, which counts. For a plain shell the session only has to exist. |
| `end` | A session that outlives its CLI, which would leave the user in a shell. The check starts a session, attaches `attach.js` in a pty (a pseudo terminal, as ttyd does for a tab), and kills the CLI like a crash. The tmux session must be gone within 10 seconds, and `attach.js` must have written the end code (`ESC ] 7681 ; ended BEL`) that the page reads to show "Session ended". A second session is detached with Ctrl+B d: it must stay, and no code may be written, so a dropped network never shows the end page. A plain shell base (no `MOOSE_TERMINAL_COMMAND`) prints `skip`, since its session is a shell by design. It runs from moose-terminal 13 (`END_BASE` in `tools/terminal_checks.py`), and older bases print `skip` with the number. |

For this the probe adds a `/moose/projects` tmpfs, owned by the identity, to a terminal app's container. moose binds that folder on a box.

**Fixtures.** An app that declares `sessions.dir` or `sessions.list` needs `tests/terminal/<image>/`:

```
tests/terminal/<image>/
  home/            # copied into the app's HOME; the same layout and field names the CLI writes
  expected.json    # {"projects": {"fixture-alpha": {"show": [...], "hide": [...]}, "fixture-other": {...}}}
```

The two projects are always `fixture-alpha` and `fixture-other`, so a path in a fixture is `/moose/projects/fixture-alpha`. Put a session of the other project in `fixture-other`: it must not show in `fixture-alpha`. Add the edge cases the app's list helper handles (for Grok, a session with no title; for Claude Code, a first message stored as a list of blocks). Every id is a made-up UUID and every text is fake, because this repo is public. A change under `tests/terminal/<image>/` rebuilds and probes that image, and does not need a `revision:` bump, because the image does not change.

These checks do not cover anything after a real login. That needs a secret, and this repo never gives one to a build.

Published images carry an SBOM (a list of what is inside), build provenance, and a cosign signature made with this workflow's own GitHub identity. To check one:

```bash
cosign verify ghcr.io/onmoose/<image>@<digest> \
  --certificate-identity-regexp '^https://github.com/onmoose/app-images/' \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com
```

## app.yml

A terminal app image tells the base what its CLI can do in a file at `/opt/moose-terminal/app.yml`. At start, `start.sh` turns it into JSON (`load-declaration.py`) for the page server. Every key is optional. With no file, or a file that does not parse (the start log says so), the page has no login card and no launch options, and a project panel only has its sessions. The probe checks the file in the [checks above](#checks-for-terminal-apps). The files this page reads are in `images/moose-terminal/src/`.

An example, from `images/claude-code/app.yml`:

```yaml
auth:
  status: ["claude", "auth", "status"]
  login:  ["claude", "auth", "login"]
  logout: ["claude", "auth", "logout"]
sessions:
  dir: ".claude/projects/{folder}"
  resume_flag: "--resume"
  new_id_flag: "--session-id"
launch_options:
  - id: remote_control
    label: "Steer from your other devices"
    description: "Continue this session in the Claude app or on claude.ai."
    flag: "--remote-control"
    remote: true
    prepare: ["python3", "/opt/moose-terminal/claude-setup.py", "trust"]
    requires_auth: claude.ai
  - id: remove_safeguards
    label: "Remove safeguards"
    description: "Claude runs commands and edits files without asking you first."
    flag: >-
      --dangerously-skip-permissions
      --settings '{"skipDangerousModePermissionPrompt":true}'
```

Every command is a list (an argv array), not a string. To use a pipe or `;`, run `["sh", "-c", "..."]`.

**auth.** The login card shows only when `auth.status` is set.

| Key | What the base does |
| --- | --- |
| `auth.status` | Run each time the page loads and on every `/status` poll, with a 10 second limit. Exit 0 means logged in. The `authMethod` field of its JSON output names the method (`claude.ai`, `chatgpt`, `api_key`, ...). Output that is not JSON gives the method `unknown`. A non-zero exit, a timeout or a crash gives "Not logged in" and the method `none`. The page shows "Logged in with <method>", "Using an API key" for `api_key`, or "Not logged in". |
| `auth.login` | Run by "Get login URL" in a pseudo-terminal (a fake terminal, `login.py`), because many CLIs print their login URL only when a terminal is attached. The page shows the first `https://` URL in the output, and a one-time code if the output has one (like `ABCD-1234`). With a code, the user enters it in the browser. Without one, the browser shows a code after sign-in, and the page shows a field to paste it into. The pasted code is typed at the command's prompt. The login stops after 10 minutes. `MOOSE_LOGIN_PROMPT` (a regex) and `MOOSE_LOGIN_REPLY`, set in the image's environment, make the base type one reply when the output matches, for a CLI that waits for a key before it prints the URL. |
| `auth.logout` | Run by "Disconnect", with a 15 second limit. Without it the page has no Disconnect button. |

"Get login URL" shows when the user is not connected, and "Disconnect" when they are. Connected means logged in with a method other than `api_key`, so a user with an API key can still switch to the account login.

**sessions.** These keys decide how the page lists the saved conversations of a project and goes on with one. A saved conversation id must be a UUID, or the page cannot open it.

| Key | What the base does |
| --- | --- |
| `sessions.dir` | A folder under `HOME` with one `<id>.jsonl` file per conversation. `{folder}` is the project's absolute path with every character that is not a letter or digit replaced by `-` (Claude Code's own encoding). The name is the first user message (up to 80 characters), and the start is the first `timestamp` in the file. |
| `sessions.list` | A command for a layout that is not flat. It runs with a 15 second limit and gets `MOOSE_PROJECT_DIR` (the project's absolute path) and `MOOSE_PROJECT_REL` (for example `projects/app`) as environment variables. It prints a JSON array on stdout, `[{"id": "...", "name": "...", "started": 1760000000000, "file": "..."}]`, and exits 0. `started` is epoch milliseconds. `file` is optional: the absolute path of the transcript. Any other exit, or output that is not an array, gives an empty list. It is used instead of `sessions.dir`. |
| `sessions.resume_flag` | How a saved conversation is opened: the base appends `<resume_flag> <id>` to the command. The default is `--resume`. It can also be a subcommand, like `resume` for Codex. |
| `sessions.new_id_flag` | When set, a new session starts with `<new_id_flag> <uuid>`, with a UUID the base picks. The page then knows which saved conversation the running session writes, and lists it once. |
| `sessions.match_start` | `true` for an app that cannot be given an id and does not keep the transcript file open. A new session takes the conversation whose `started` is up to 15 seconds after the session began. |

The page matches a running session to its conversation in this order: by the transcript file the session holds open (this needs `file`, or `sessions.dir`), then by the id the base gave it (with `new_id_flag`, or the id it resumed), and last, with `match_start`, by start time.

**launch_options.** Each entry is a toggle in the "New session" form of a project panel.

| Key | What the base does |
| --- | --- |
| `id` | What the page sends when the toggle is on. The page never sends a flag: the base looks the id up in this file. |
| `label` | The text next to the toggle. Keep it short. |
| `description` | Optional. One sentence in small text under the label, to say what the toggle does. |
| `flag` | Appended to the CLI command when the toggle is on. A flag that starts with `--moose-` is ours, read by a wrapper script (`codex-session.sh`), not by the CLI. |
| `requires_auth` | The toggle shows only when this equals the method from `auth.status`. With no value it always shows. A start that asks for an option that is not available fails with an error, so it never looks as if it worked. |
| `remote` | `true` marks a session that is steered from another device. The page starts it in the background, with no new tab, and shows the `code` and `message` that `prepare` printed. The session gets a "Remote" label in the list. |
| `prepare` | A command run in the project folder before the session starts, with a 320 second limit. It prints JSON on stdout: `{"code": "...", "message": "..."}` for what to show, or `{"error": "..."}` to stop the start. A failing exit with no `error` shows "Could not get the session ready." |

Every toggle is off by default. With no launch options, "New session" is one plain button.

**What a session gets.** The base starts every session in tmux (so it survives a closed tab) with `session.sh`, in the project folder. The environment:

| Variable | Set by | Meaning |
| --- | --- | --- |
| `MOOSE_TERMINAL_COMMAND` | the image (`ENV`) | The CLI to run, for example `claude`. With none, the session is a shell. |
| `MOOSE_TERMINAL_NAME` | the image (`ENV`) | The app's name: the page title, the logo's `alt` text and the "Session ended" text. The default is `Terminal`. |
| `MOOSE_FOLDER` | the base | The project's folder, for example `projects/app`. |
| `MOOSE_RESUME_ARGS` | the base | `<resume_flag> <id>`, or `<new_id_flag> <uuid>` for a new session. Empty with neither. |
| `MOOSE_LAUNCH_FLAGS` | the base | The `flag` of each toggle that is on, separated by spaces. |
| `MOOSE_TERMINAL_SHELL` | the base | `1` for a session that runs a plain `bash` and ignores the command and flags (see Session ended below). |

The command that runs is `$MOOSE_TERMINAL_COMMAND $MOOSE_RESUME_ARGS $MOOSE_LAUNCH_FLAGS`. When the CLI exits, the session ends. There is no shell after it.

**The project page.** Top to bottom: the logo (see the logo paragraph at the top of this file) or the app name, the login card, one panel for each project, and "Add project". The page asks `/status` every 3 seconds (only when the app declares auth or launch options). `GET /status` returns `{"auth": {"loggedIn": bool, "method": "..."}, "login": null or {"state": "running|waiting|verifying|done|error", "url": "...", "code": "...", "output": "..."}}`. A project is a folder the user added with "Add project" or a folder the user gave the app in moose. A panel lists the running sessions first, then the saved ones, newest first. "Open terminal" starts a new session in that folder.

**Session ended.** When the CLI exits, `attach.js` writes a hidden code (`ESC ] 7681 ; ended BEL`) and the terminal page shows "Session ended" with two buttons. `attach.js` then waits up to 5 seconds for the page to close the connection, because ttyd can drop the last output of a command that exits. "Close window" closes the tab (when the browser refuses, a note says to close it by hand). "Open the terminal" starts a session with `MOOSE_TERMINAL_SHELL=1`, a plain shell in the same folder, which the panel lists as "Terminal". A dropped network or a detach (Ctrl+B d) does not show this page.

**Copy from a program.** Some programs (`gh`, for one) copy text by running `xclip`. The base has its own small `xclip` (`src/xclip`, not the real one, which needs an X display). In a session it hands the text to tmux, which sends it to the browser clipboard. It copies only: a read (`-o`) fails, and so does a run outside tmux. A browser lets a page write the clipboard only over HTTPS or on `localhost`.

**start.d.** `start.sh` runs each `/opt/moose-terminal/start.d/*.sh` in name order before the page starts. A step that fails is logged and the page still starts. Claude Code uses a step to install its pinned version on the box (see `images/claude-code/start.d/claude-code.sh`).

## upstream.yml

```yaml
repo: CopilotKit/openfuse        # owner/name on the host below
ref_type: branch                 # branch or tag: what we follow
ref: main                        # the branch or tag name
commit: fed01e9d...              # the full commit SHA we build, never a tag object's SHA (Renovate keeps it current)
revision: 1                      # our rebuild counter for the same source; bump it to republish
license: MIT                     # upstream's license
host: github.com                 # optional: the git host, if it is not GitHub (`tangled.org`). Put it after `commit`.
context: apps/worker             # optional: build context inside upstream's repo (default: the root)
dockerfile: apps/worker/Dockerfile   # optional: upstream's Dockerfile; omit to use the one in this folder
build_args: {}                   # optional
probe:
  port: 8790                     # the port the app listens on; omit for an app with no HTTP port
  path: /health                  # any answer below 500 passes
  env: {}                        # throwaway values the app needs to start. Never a real secret.
  tmpfs: [/tmp]                  # scratch dirs moose's compose will mount as tmpfs
  data: [/data]                  # data dirs moose will bind and chown to the runtime identity
  as: [root, nonroot]            # which identities must pass (default: both)
  log: "is installed"            # optional: a line the app must also print before the probe passes
  expect:                        # optional: pages whose body must hold a string (an answer alone is not enough)
    - path: /tty/                # fetched from the same port, after the main path answers
      contains: ClipboardAddon   # fail if the body does not hold this exact string
  timeout: 60
  services:                      # optional: companion containers the app needs to boot (a database, ...)
    - name: database               # reachable from the app container as this hostname
      image: postgres:17.6@sha256:...   # pinned by tag and digest, same as any other image
      env: { POSTGRES_PASSWORD: probe-only-pw }   # throwaway values, never a real secret
      ready:                        # optional: how to tell the companion is up
        cmd: ["pg_isready", "-U", "postgres"]   # run with `docker exec` until it exits 0
        timeout: 30                              # seconds to wait for cmd (or, with no cmd, a fixed sleep)
```

`probe.services` starts each companion on its own docker network before the app container, and attaches the app container to that same network, so it can reach a companion by the `name` given. Companions are plain helpers: only the app container under test runs with `--cap-drop ALL`, `no-new-privileges`, and both identities. Everything (companions and their network) is removed after the probe, pass or fail.

`probe.expect` checks that a page holds a feature, not just that it answers. Each entry fetches `path` from the same port and fails when the body lacks `contains`. `moose-terminal` uses it to hold the ttyd client that handles OSC 52, the escape a program uses to put text on the browser clipboard. The base builds that client from upstream's source and patches one check in it, because tmux sends an empty selection and the client only wrote for `c`.

### The provider check

Some terminal apps take an extra model provider from three variables: `<APP>_CUSTOM_BASE_URL`, `<APP>_CUSTOM_MODEL` and `<APP>_CUSTOM_API_KEY`. The image turns them into the app's own config at each start (see `images/opencode/custom-provider.js`). A model id that starts with `moose-` is Antler, moose's AI service, and shows as "Antler" with its size (`moose-medium` is "Medium"). Any other server shows as its host name.

A new app version can change its config format, and Renovate merges on a green build. So the probe also runs the app against a mock server (`tools/provider_mock.py`), once per identity in `as:`. An image declares it in `upstream.yml`, next to `probe:`:

```yaml
provider_check:
  env: OPENCODE_CUSTOM           # the start of the variable names: _BASE_URL, _MODEL and _API_KEY are added
  api: chat                      # the API the app calls: chat, responses or messages (APIS in tools/provider_mock.py)
  edit:                          # the tool call the mock sends when it is asked for a file edit
    tool: edit                   # the app's own tool, and its arguments (an object, or a string)
    arguments: { path: "{file}", oldString: "{old}", newString: "{new}" }
  not_first: "why"               # optional: the app's order cannot be set. Without it, our model must be listed first
  needs_internet: "why"          # optional: the app downloads something at start. It has internet until its probe.log line, never after
  no_key_token: "no-key"         # optional: the app cannot send a request with no key, so with an empty key it sends this one
  own_block:                     # optional: the image must write into the user's own file (see below)
    file: .app/config.yml        # the file, under HOME. It must be one of the files in home/
    start: "# start of ours"     # a whole line that opens our block, and one that closes it
    end: "# end of ours"
    why: "why"                   # why no file of our own works
```

**An image that reads these variables must have the block.** `build.py` refuses the image when a file in its folder names one of them and the block, the driver or the config file is missing. So the variable names must keep the form above.

Three containers run at the same time under the probe's sandbox:

| Container | Values | What must hold |
| --- | --- | --- |
| `antler` | `moose-medium` and a fake key, with a config file of the user's own | The app lists Antler / Medium, first and as the default. A prompt and a file edit work. Every request has the right path, model and key. The user's file is the same byte for byte. The key is in no file written since the start, and not in the log |
| `other` | another server, and an empty key | The host is the provider's name, it is the default, a prompt works, and no key is sent |
| `none` | none | The app starts and lists no provider of ours |

`tests/provider/<image>/` holds the files it needs. A change there rebuilds and probes that image, with no `revision:` bump.

- `home/`: the user's own config, copied into `HOME` before the app starts. Give it a comment and a provider of the user's own, and no default model.
- `driver.py` or `driver.js`: speaks to the app from inside the container. It runs with `python3 -c` or `node -e`, gets one JSON object as its argument (`sys.argv[1]`, `process.argv[1]`), and prints one. Use `driver.js` for an image with no `python3`. The search for the key then runs in Node too, and the mock server runs in our `moose-terminal` image (`MOCK_IMAGE` in `tools/provider_check.py`) next to the app:

| Request | Answer |
| --- | --- |
| `{"op": "list"}` | `{"models": [{"provider": "Antler", "model": "Medium"}, ...], "default": {"provider": ..., "model": ...}}`: the names a user sees, in the order a user sees |
| `{"op": "prompt", "text": "..."}` | `{"text": "..."}`: what the app answered. It runs in `/moose/projects`, with the default model and every tool allowed |
| any, when it fails or the app is not ready yet | `{"error": "..."}` |

**`own_block` is for an app whose only place for a provider is the user's own file.** Prefer a file, flag or variable of our own, which needs none of this. With it, the `antler` container's file must hold each marker line exactly once, and the file without the lines from `start` to `end` must be the user's file, byte for byte. Then a fourth container starts with no values on that same file: our block must be gone, and the file must be the user's again. An image without `own_block` keeps the plain rule: the file may not change at all.

Ask the app itself, through its API or CLI. When neither gives the names, the order or the default, read its real screen (in tmux, for example) and say so at the top of the driver. Never read back the config our own script wrote: that proves nothing about the app.

Keep `repo`, `ref_type`, `ref` and `commit` as the first four keys, in that order. Renovate finds them by that pattern. When `host:` is set, it must be the line right after `commit:`. When it is not set, `revision:` must be the line right after `commit:`. Renovate reads it to look up tags on that host, and skips the GitHub rules for that file.

**A source on another git host.** Set `host:` and the build fetches `https://<host>/<repo>.git` instead of GitHub. It still fetches the one pinned commit and nothing else. The `io.onmoose.upstream.repo` label carries the real URL. Only hosts that let a client fetch a commit by its SHA over plain HTTPS work.

**The tag** is `<ref>-moose.<revision>` when following a tag, and `git-<short sha>-moose.<revision>` when following a branch. A published tag is never overwritten. If a folder changes and its tag already exists, CI fails until `revision` is bumped.

## Other kinds of source

The first key of `upstream.yml` says where the source comes from. `repo:` (above) is a git commit. Three more kinds exist, for terminal apps:

```yaml
# An npm package. Our Dockerfile installs it; it gets the version as the VERSION build arg.
npm: "@scope/package"            # quoted: a YAML value cannot start with @
version: 1.2.3                   # one exact version (Renovate keeps it current)
revision: 1
license: MIT
```

```yaml
# A binary on a GitHub release. Our Dockerfile downloads it; it gets the version as VERSION.
release: owner/name              # the GitHub repo that publishes the release
version: v1.2.3                  # the release tag (Renovate keeps it current); a lowercase prefix like `rust-v0.177.1` is allowed
revision: 1
license: Apache-2.0
```

```yaml
# Our own source, with no upstream (moose-terminal).
source: own
revision: 1
license: MIT
```

These kinds have no upstream files, so the folder is the build context and needs its own `Dockerfile`. `host:`, `context:` and `dockerfile:` work only with `repo:`. `build_args:` and `probe:` work the same for every kind. Keep the keys in the order shown: Renovate finds `npm:` or `release:` with `version:` and `revision:` right after it.

The tag is `<version>-moose.<revision>` for an npm package or a release. For our own source it is the revision alone (`1`, `2`), so every change to the folder bumps `revision:`.

A tool that our own Dockerfile downloads (gh and mise in `moose-terminal`) is pinned with an `ARG <NAME>_VERSION=` line and a `# renovate: datasource=<name> depName=<name>` comment on the line above it. The Dockerfile checks the download against the checksum file of the same release. ttyd is built from upstream's source at a pinned commit instead, because its client is embedded in the binary and needs one patch. That commit moves by hand: Renovate's `git-refs` datasource tracks ref names, not commits. `git apply` fails the build when upstream changes the patched line, so the patch cannot rot silently. The patch is packaging for our terminal, and the same change is worth sending upstream; it stays here until a ttyd release carries it.

## Build one locally

Needs Docker with buildx and Python with PyYAML.

```bash
python3 tools/build.py openfuse-server     # fetch, build, probe; nothing is pushed
```

## Adding an image

1. Add `images/<image>/upstream.yml`, plus a `Dockerfile` if upstream has none.
2. Run `tools/build.py` locally until the probe passes.
3. Open a pull request. CI builds and probes it again.
4. Merge. CI publishes `ghcr.io/onmoose/<image>:<tag>`. A package this public repo's workflow creates comes out public, since the image's `org.opencontainers.image.source` label links it here. A box pulls without logging in, so the publish job then reads the new image with no login, and fails if it cannot.

## Keeping current

Renovate opens one pull request per upstream each week. It moves the pinned commit when the followed branch moves or the followed tag gets a new release (or the `version:` of an npm package or a release), and it moves the base images and the pinned tools in our Dockerfiles in the same pull request. A base image change alone keeps the tag the same, so CI fails until someone bumps `revision:` on that pull request. Merging it publishes the new image. The catalog then picks up the new digest in its own version bump.
