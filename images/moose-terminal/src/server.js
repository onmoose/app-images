// The one HTTP port of a terminal app. It serves:
//   /                         the project page
//   /p/<folder>/<path>        the terminal page for that folder
//   /clone?repo=<url>&into=<folder>   a page that clones a repo into a folder
//   /tty/...                  ttyd (xterm.js and its WebSocket), proxied from a unix socket
// A <folder> is written as its path under /moose: "projects/<path>" or
// "extra/<Name>/<path>". No dependencies: only Node's own modules.
"use strict";

const { execFile, spawn, spawnSync } = require("child_process");
const fs = require("fs");
const http = require("http");
const net = require("net");
const path = require("path");
const { PROJECTS, EXTRA, resolveFolder, loadDeclaration, startSession, readRecent } = require("./lib");

const PORT = Number(process.env.PORT || 7681);
const SOCK = "/tmp/moose-terminal/ttyd.sock";
const STATIC = path.join(__dirname, "static");
const APP = process.env.MOOSE_TERMINAL_NAME || "Terminal";

// --- ttyd ------------------------------------------------------------------

fs.mkdirSync(path.dirname(SOCK), { recursive: true, mode: 0o700 });
fs.rmSync(SOCK, { force: true });
// -a: the folder comes from the URL (?arg=), and attach.js checks it again.
// -W: let the tab type (ttyd is read-only by default).
// -O: refuse a WebSocket whose Origin is not this host.
// A unix socket keeps ttyd off the network: only this server reaches it.
const ttyd = spawn("ttyd", ["-i", SOCK, "-b", "/tty", "-a", "-W", "-O",
  "-t", "disableLeaveAlert=true", "-t", "fontSize=15", "-t", `titleFixed=${APP}`,
  "node", path.join(__dirname, "attach.js")], { stdio: "inherit" });
ttyd.on("exit", (code, sig) => {
  console.error(`ttyd stopped (${sig || code}), stopping too`);
  process.exit(1);
});
for (const s of ["SIGTERM", "SIGINT"]) process.on(s, () => { ttyd.kill(); process.exit(0); });

// --- helpers ---------------------------------------------------------------

const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
const folderUrl = (rel) => "/p/" + rel.split("/").map(encodeURIComponent).join("/");
const conversationUrl = (rel, id) => folderUrl(rel) + "?s=" + encodeURIComponent(id);
const CONVERSATION = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;

const HEADERS = {
  "Content-Security-Policy": "default-src 'self'; frame-ancestors 'self'; base-uri 'none'; form-action 'self'",
  "X-Content-Type-Options": "nosniff",
  "Referrer-Policy": "same-origin",
  "Cache-Control": "no-store",
};

function send(res, status, body, type = "text/html; charset=utf-8", extra = {}) {
  res.writeHead(status, { ...HEADERS, "Content-Type": type, ...extra });
  res.end(body);
}

function redirect(res, to) {
  res.writeHead(303, { ...HEADERS, Location: to });
  res.end();
}

function page(title, body, opts = {}) {
  return `<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, interactive-widget=resizes-content">
<title>${esc(title)}</title><link rel="stylesheet" href="/static/style.css"></head>
<body class="${opts.cls || ""}">${body}<script src="/static/${opts.script || "app.js"}"></script></body></html>`;
}

function errorPage(res, status, msg) {
  send(res, status, page(APP, `<main><h1>${esc(APP)}</h1><p class="error">${esc(msg)}</p><p><a href="/">Back to projects</a></p></main>`));
}

// A request that changes something must come from this host's own pages.
// A form POST and a WebSocket both carry Origin. This stops another site, or
// another app on the same box, from acting with the user's login cookie.
function sameOrigin(req) {
  const origin = req.headers.origin;
  if (!origin || !req.headers.host) return false;
  try {
    return new URL(origin).host === req.headers.host;
  } catch {
    return false;
  }
}

function readForm(req) {
  return new Promise((resolve, reject) => {
    let body = "";
    req.setEncoding("utf8");
    req.on("data", (c) => {
      body += c;
      if (body.length > 16384) reject(new Error("form too large"));
    });
    req.on("end", () => resolve(new URLSearchParams(body)));
    req.on("error", reject);
  });
}

function ago(ms) {
  if (!ms) return "never";
  const s = Math.max(0, (Date.now() - ms) / 1000);
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
  return `${Math.floor(s / 86400)} days ago`;
}

function subdirs(dir) {
  try {
    return fs.readdirSync(dir, { withFileTypes: true })
      .filter((d) => !d.name.startsWith(".") && (d.isDirectory() || d.isSymbolicLink()))
      .map((d) => d.name);
  } catch {
    return [];
  }
}

// --- the app declaration ---------------------------------------------------

// The app image ships an app.yml declaring its auth, launch options and
// sessions. start.sh turns it into JSON here; loadDeclaration (in lib.js) reads it.
const DECL = loadDeclaration();

const LOGIN_STATE = "/tmp/moose-terminal/login.json";
const LOGIN_CODE = "/tmp/moose-terminal/login.code";

// Run the declared auth status command. Exit 0 means logged in. The command
// prints JSON whose authMethod field names the method ("claude.ai", "api_key",
// "none", ...). A command that is not declared means there is no auth to show.
function authStatus() {
  const cmd = DECL && DECL.auth && DECL.auth.status;
  if (!Array.isArray(cmd) || !cmd.length) return { loggedIn: false, method: "none" };
  let r;
  try {
    r = spawnSync(cmd[0], cmd.slice(1), { encoding: "utf8", timeout: 10000 });
  } catch {
    return { loggedIn: false, method: "none" };
  }
  const loggedIn = r.status === 0;
  let method = loggedIn ? "unknown" : "none";
  if (loggedIn && r.stdout) {
    try {
      method = JSON.parse(r.stdout).authMethod || "unknown";
    } catch {
      method = "unknown";
    }
  }
  return { loggedIn, method };
}

// The login flow, if one is running: /login started login.py, which writes this.
function readLogin() {
  try {
    return JSON.parse(fs.readFileSync(LOGIN_STATE, "utf8"));
  } catch {
    return null;
  }
}

// A launch option is offered only when its requires_auth matches the method.
function launchOptions(method) {
  return ((DECL && DECL.launch_options) || []).map((o) => ({
    id: o.id,
    label: o.label,
    flag: o.flag,
    requiresAuth: o.requires_auth || null,
    available: !o.requires_auth || o.requires_auth === method,
  }));
}

function authLabel(auth) {
  if (!auth.loggedIn) return { text: "Not logged in", dot: "dot-muted" };
  if (auth.method === "api_key") return { text: "Using an API key", dot: "dot-info" };
  return { text: `Logged in with ${auth.method}`, dot: "dot-success" };
}

// --- the CLI's conversations ----------------------------------------------

// The CLI keeps its conversations as transcripts under HOME. The declaration
// says where (sessions.dir, with {folder} as the project's path). Claude Code
// replaces every non-alphanumeric character in the path with "-", which is the
// encoding used here.
function encodedFolder(dir) {
  return dir.replace(/[^a-zA-Z0-9]/g, "-");
}

function conversationDir(folder) {
  const dir = (DECL && DECL.sessions && DECL.sessions.dir) || "";
  if (!dir) return null;
  return path.join(process.env.HOME || "/tmp", dir.replace("{folder}", encodedFolder(folder.dir)));
}

// The first user message is the conversation's name; the first timestamp is when
// it started. Both are near the top, so only the head of the file is read.
function readSessionInfo(file) {
  let name = "";
  let started = 0;
  try {
    const fd = fs.openSync(file, "r");
    const buf = Buffer.alloc(65536);
    const n = fs.readSync(fd, buf, 0, buf.length, 0);
    fs.closeSync(fd);
    for (const line of buf.toString("utf8", 0, n).split("\n")) {
      if (!line) continue;
      let obj;
      try {
        obj = JSON.parse(line);
      } catch {
        continue;
      }
      if (!started && obj.timestamp) started = Date.parse(obj.timestamp) || 0;
      if (!name && obj.type === "user" && obj.message && obj.message.content) {
        name = String(obj.message.content).replace(/\s+/g, " ").trim().slice(0, 80);
      }
      if (name && started) break;
    }
  } catch {
    // Unreadable transcript: fall through to the file time below.
  }
  if (!started) {
    try {
      started = fs.statSync(file).mtimeMs;
    } catch {
      started = 0;
    }
  }
  if (!name) name = "Session";
  return { name, started };
}

// A project's conversations, newest first, as { id, name, started }.
function listConversations(folder) {
  const dir = conversationDir(folder);
  if (!dir) return [];
  let files;
  try {
    files = fs.readdirSync(dir).filter((f) => f.endsWith(".jsonl"));
  } catch {
    return [];
  }
  const out = files.map((f) => ({ id: f.slice(0, -6), ...readSessionInfo(path.join(dir, f)) }));
  out.sort((a, b) => b.started - a.started);
  return out;
}

// --- pages -----------------------------------------------------------------

// One conversation row: the name as the link, and when it started underneath.
function conversationRow(rel, c) {
  return `<li><a class="sess" href="${esc(conversationUrl(rel, c.id))}" target="_blank" rel="noopener">
<span class="name">${esc(c.name)}</span>
<span class="sub">Started ${esc(ago(c.started))}</span></a></li>`;
}

// A project panel: the folder name (not a link), an "Open terminal" link, the
// list of its conversations, and a "New session" reveal with the launch options.
function panel(rel, label, conversations, method) {
  const rows = conversations.map((c) => conversationRow(rel, c)).join("");
  const opts = launchOptions(method).map((o) =>
    `<label class="toggle" data-requires-auth="${esc(o.requiresAuth || "")}" ${o.available ? "" : "hidden"}>
<input type="checkbox" name="opt" value="${esc(o.id)}" class="toggle-input"><span class="toggle-track"><span class="toggle-knob"></span></span>
<span class="toggle-label">${esc(o.label)}</span></label>`).join("");
  return `<div class="card"><div class="card-head">
<span class="proj-name">${esc(label)}</span>
<a class="open" href="${esc(folderUrl(rel))}" target="_blank" rel="noopener">Open terminal</a></div>
${rows ? `<ul class="rows">${rows}</ul>` : `<p class="empty">No sessions.</p>`}
<details class="new-session"><summary>New session</summary>
<form method="post" action="/start" class="session">
<input type="hidden" name="folder" value="${esc(rel)}">${opts}
<button class="btn btn-primary btn-sm" type="submit">Start</button></form></details>
</div>`;
}

function authCard(auth) {
  const a = authLabel(auth);
  const connected = auth.loggedIn && auth.method === "claude.ai";
  return `<section class="card" data-auth>
<h3>Login</h3>
<span class="badge auth-badge"><span class="dot ${a.dot}"></span><span class="auth-text">${esc(a.text)}</span></span>
<div class="auth-actions" id="login-action" ${connected ? "hidden" : ""}><form method="post" action="/login"><button class="btn btn-primary">Get login URL</button></form></div>
<div class="login-code" id="login-code" hidden>
<a class="url" href="#" target="_blank" rel="noopener"></a><span class="code"></span>
<button type="button" class="btn btn-secondary btn-sm" data-copy="">Copy</button></div>
<p class="hint" id="login-hint" hidden>After you sign in, the browser shows a code. Paste it here.</p>
<form method="post" action="/login-code" id="login-code-form" hidden>
<input name="code" placeholder="Authorization code" aria-label="Authorization code" required>
<button class="btn btn-primary" type="submit">Submit</button></form>
<p class="hint" id="login-verifying" hidden>Signing in…</p>
</section>`;
}

function projectPage(res) {
  const recent = readRecent();
  const auth = authStatus();
  const byRecent = (a, b) => (recent[b.rel] || 0) - (recent[a.rel] || 0) || a.label.localeCompare(b.label);
  let body = `<main><h1>${esc(APP)}</h1>`;

  // Top: the login status, when the app declares an auth command.
  if (DECL && DECL.auth && Array.isArray(DECL.auth.status) && DECL.auth.status.length) {
    body += authCard(auth);
  }

  // A project is a subfolder of projects/ or one of the extra folders the user added.
  const projects = resolveFolder("projects");
  const projectRows = [];
  const addFolder = (prefix, name) => {
    const f = resolveFolder(`${prefix}/${name}`);
    if (f) projectRows.push({ rel: f.rel, label: name, dir: f.dir });
  };
  if (projects) for (const n of subdirs(PROJECTS)) addFolder("projects", n);
  for (const n of subdirs(EXTRA)) addFolder("extra", n);
  projectRows.sort(byRecent);

  if (projects || projectRows.length) {
    body += `<section><h2>Projects</h2>${projectRows.length
      ? projectRows.map((r) => panel(r.rel, r.label, listConversations(r), auth.method)).join("")
      : `<p class="empty">No projects yet.</p>`}</section>`;
  }

  // New folder and clone, only where a projects folder exists to put them.
  if (projects) {
    body += `<section><h2>Add</h2>
<div class="actions">
<form method="post" action="/folders"><input type="hidden" name="in" value="projects">
<input name="name" placeholder="New folder name" required pattern="[^/.][^/]*" aria-label="New folder name"><button class="btn btn-primary">New folder</button></form>
<form method="post" action="/clone"><input type="hidden" name="into" value="projects">
<input name="repo" placeholder="https://github.com/owner/repo" required aria-label="Repository to clone"><button class="btn btn-primary">Clone</button></form>
</div><p class="hint">A private repo needs a GitHub login first: open any folder and run <code>gh auth login</code>.</p></section>`;
  }

  if (!projects && !projectRows.length) {
    body += `<p class="empty">This app has no folders yet. Choose them on the app's page in moose.</p>`;
  }
  send(res, 200, page(APP, body + "</main>"));
}

function terminalPage(res, folder, session) {
  const label = folder.rel.replace(/^projects\//, "").replace(/^extra\//, "");
  const src = `/tty/?arg=${encodeURIComponent(folder.rel)}${session ? `&arg=${encodeURIComponent(session)}` : ""}`;
  const keys = [["esc", "Esc"], ["ctrl", "Ctrl"], ["tab", "Tab"], ["left", "←"], ["up", "↑"], ["down", "↓"], ["right", "→"]]
    .map(([k, l]) => `<button type="button" data-key="${k}">${l}</button>`).join("");
  send(res, 200, page(`${label} · ${APP}`, `<header><a href="/">← Projects</a><span class="folder">${esc(label)}</span></header>
<iframe id="term" src="${esc(src)}" title="Terminal"></iframe><nav id="keys" aria-label="Extra keys">${keys}</nav>`,
  { cls: "terminal", script: "term.js" }));
}

function clonePage(res, repo, into) {
  send(res, 200, page(APP, `<main><h1>Clone a repository</h1>
<form method="post" action="/clone" class="stack">
<label>Repository <input name="repo" value="${esc(repo)}" required></label>
<label>Into <input name="into" value="${esc(into || "projects")}" required></label>
<button>Clone</button></form><p><a href="/">Back to projects</a></p></main>`));
}

// https://host/path, ssh://..., or the scp form git@host:path. Never a local path or
// a git transport helper (ext::), and never a leading dash that git would read as an option.
const REPO = /^(https:\/\/[^\s]+|ssh:\/\/[^\s]+|[A-Za-z0-9._-]+@[A-Za-z0-9.-]+:[^\s]+)$/;
const NAME = /^[A-Za-z0-9_][A-Za-z0-9._ -]*$/;

function cloneRepo(res, repo, intoRel) {
  const into = resolveFolder(intoRel);
  if (!into) return errorPage(res, 400, "That folder cannot be used.");
  if (!REPO.test(repo)) return errorPage(res, 400, "That is not a repository address this page can clone. Use an https:// address.");
  const name = repo.replace(/\/+$/, "").replace(/\.git$/, "").split(/[/:]/).pop();
  if (!NAME.test(name)) return errorPage(res, 400, "The repository's name cannot be used as a folder name.");
  const dest = path.join(into.dir, name);
  if (fs.existsSync(dest)) return errorPage(res, 409, `A folder named ${name} is already there.`);
  // The credential helper uses the user's own `gh auth login`, when there is one.
  // No prompts: there is no terminal here to answer them.
  execFile("git", ["-c", "credential.helper=!gh auth git-credential", "clone", "--", repo, dest], {
    timeout: 15 * 60 * 1000,
    env: { ...process.env, GIT_TERMINAL_PROMPT: "0", GIT_SSH_COMMAND: "ssh -o BatchMode=yes -o StrictHostKeyChecking=accept-new" },
  }, (err, _out, stderr) => {
    if (err) {
      fs.rmSync(dest, { recursive: true, force: true });
      return errorPage(res, 502, `The clone failed: ${String(stderr).trim().split("\n").slice(-3).join(" ")}`);
    }
    redirect(res, folderUrl(`${into.rel}/${name}`));
  });
}

function newFolder(res, inRel, name) {
  const parent = resolveFolder(inRel);
  if (!parent) return errorPage(res, 400, "That folder cannot be used.");
  if (!NAME.test(name) || name.length > 255) return errorPage(res, 400, "Use a name without / and that does not start with a dot.");
  const dest = path.join(parent.dir, name);
  try {
    fs.mkdirSync(dest);
  } catch (e) {
    return errorPage(res, 409, e.code === "EEXIST" ? `A folder named ${name} is already there.` : `The folder could not be made: ${e.message}`);
  }
  redirect(res, folderUrl(`${parent.rel}/${name}`));
}

// Start the folder's session with the chosen launch options. The flags come from
// the declaration, never from the request: only the option ids are read.
function startSessionRequest(res, rel, ids) {
  const folder = resolveFolder(rel);
  if (!folder) return errorPage(res, 400, "That folder cannot be opened.");
  const method = authStatus().method;
  const flags = launchOptions(method)
    .filter((o) => ids.includes(o.id) && o.available)
    .map((o) => o.flag)
    .join(" ");
  startSession(folder.rel, flags);
  redirect(res, "/");
}

// Start the login flow: run the declared login command in a pty (login.py),
// which captures the URL and code. A login already running is left alone.
function startLogin(res) {
  const cmd = DECL && DECL.auth && DECL.auth.login;
  if (!Array.isArray(cmd) || !cmd.length) return errorPage(res, 400, "This app has no login command.");
  const cur = readLogin();
  if (cur && (cur.state === "running" || cur.state === "waiting")) return redirect(res, "/");
  fs.mkdirSync(path.dirname(LOGIN_STATE), { recursive: true });
  fs.rmSync(LOGIN_CODE, { force: true }); // a stale code from an earlier login must not be typed again
  const child = spawn("python3", ["/opt/moose-terminal/login.py", JSON.stringify(cmd), LOGIN_STATE, LOGIN_CODE], {
    detached: true, stdio: "ignore",
  });
  child.unref();
  redirect(res, "/");
}

// The page hands back the authorization code the browser showed. It is written
// to a file login.py types at the login command's prompt, and the state is set
// to "verifying" at once so the page shows "Signing in…" instead of flashing the
// input again (login.py takes up to a second to notice the file).
function submitCode(res, code) {
  if (!code || code.length > 4096) return errorPage(res, 400, "Paste the full authorization code from the browser.");
  fs.mkdirSync(path.dirname(LOGIN_CODE), { recursive: true });
  fs.writeFileSync(LOGIN_CODE, code);
  try {
    const cur = readLogin() || {};
    const tmp = LOGIN_STATE + ".submit";
    fs.writeFileSync(tmp, JSON.stringify({ ...cur, state: "verifying" }));
    fs.renameSync(tmp, LOGIN_STATE); // atomic, the same way login.py writes it
  } catch {
    // No state yet; login.py will write it.
  }
  redirect(res, "/");
}

// The page polls this: the auth status and, while a login is running, its URL and code.
function statusJson(res) {
  send(res, 200, JSON.stringify({ auth: authStatus(), login: readLogin() }), "application/json; charset=utf-8");
}

const TYPES = { ".css": "text/css; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".woff2": "font/woff2" };

function staticFile(res, name) {
  // Only the page's own assets: style.css, app.js and term.js at the top, and
  // the self-hosted fonts under fonts/. Nothing else, so a URL cannot read a
  // file outside the static folder.
  const ok = /^[a-z]+\.(css|js)$/.test(name) || /^fonts\/[a-z-]+\/[a-z0-9-]+\.woff2$/.test(name);
  if (!ok) return errorPage(res, 404, "Not found.");
  fs.readFile(path.join(STATIC, name), (err, data) => {
    if (err) return errorPage(res, 404, "Not found.");
    send(res, 200, data, TYPES[path.extname(name)], { "Cache-Control": "no-cache" });
  });
}

// --- proxy to ttyd ---------------------------------------------------------

function proxyHttp(req, res) {
  const up = http.request({ socketPath: SOCK, path: req.url, method: req.method, headers: req.headers }, (r) => {
    // The terminal is framed only by our own terminal page.
    res.writeHead(r.statusCode, { ...r.headers, "x-frame-options": "SAMEORIGIN" });
    r.pipe(res);
  });
  up.on("error", () => errorPage(res, 502, "The terminal is not running."));
  req.pipe(up);
}

function proxyUpgrade(req, socket, head) {
  const refuse = (code, text) => {
    socket.end(`HTTP/1.1 ${code} ${text}\r\nConnection: close\r\nContent-Length: 0\r\n\r\n`);
  };
  const url = new URL(req.url, "http://localhost");
  if (url.pathname !== "/tty/ws") return refuse(404, "Not Found");
  if (!sameOrigin(req)) return refuse(403, "Forbidden");
  const args = url.searchParams.getAll("arg");
  if (args.length < 1 || args.length > 2 || !resolveFolder(args[0])) return refuse(403, "Forbidden");
  if (args.length === 2 && !CONVERSATION.test(args[1])) return refuse(403, "Forbidden");
  const up = net.connect(SOCK, () => {
    let raw = `${req.method} ${req.url} HTTP/1.1\r\n`;
    for (let i = 0; i < req.rawHeaders.length; i += 2) raw += `${req.rawHeaders[i]}: ${req.rawHeaders[i + 1]}\r\n`;
    up.write(raw + "\r\n");
    if (head && head.length) up.write(head);
    up.pipe(socket);
    socket.pipe(up);
  });
  up.on("error", () => socket.destroy());
  socket.on("error", () => up.destroy());
}

// --- routes ----------------------------------------------------------------

async function handle(req, res) {
  const url = new URL(req.url, "http://localhost");
  const p = url.pathname;
  try {
    if (p === "/tty" || p.startsWith("/tty/")) return proxyHttp(req, res);
    if (req.method === "GET" || req.method === "HEAD") {
      if (p === "/") return projectPage(res);
      if (p === "/status") return statusJson(res);
      if (p === "/favicon.ico") return send(res, 204, "");
      if (p.startsWith("/static/")) return staticFile(res, p.slice(8));
      if (p.startsWith("/p/")) {
        let rel;
        try {
          rel = p.slice(3).split("/").map(decodeURIComponent).join("/");
        } catch {
          return errorPage(res, 400, "That folder address is not valid.");
        }
        const folder = resolveFolder(rel);
        if (!folder) return errorPage(res, 404, "That folder is not one this app can open.");
        const session = url.searchParams.get("s") || "";
        if (session && !CONVERSATION.test(session)) return errorPage(res, 400, "That conversation is not valid.");
        return terminalPage(res, folder, session);
      }
      // A GET only shows the form: cloning needs a POST from this page, so a link on another site cannot start one.
      if (p === "/clone") return clonePage(res, url.searchParams.get("repo") || "", url.searchParams.get("into") || "");
      return errorPage(res, 404, "Not found.");
    }
    if (req.method === "POST") {
      if (!sameOrigin(req)) return errorPage(res, 403, "This request did not come from this app's own page.");
      const form = await readForm(req);
      if (p === "/clone") return cloneRepo(res, form.get("repo") || "", form.get("into") || "");
      if (p === "/folders") return newFolder(res, form.get("in") || "", form.get("name") || "");
      if (p === "/start") return startSessionRequest(res, form.get("folder") || "", form.getAll("opt"));
      if (p === "/login") return startLogin(res);
      if (p === "/login-code") return submitCode(res, form.get("code") || "");
    }
    return errorPage(res, 404, "Not found.");
  } catch (e) {
    console.error(e);
    if (!res.headersSent) errorPage(res, 500, "Something went wrong.");
  }
}

// Answer only once ttyd is listening, so "the port answers" means the terminal works.
function listenWhenReady(tries = 0) {
  if (fs.existsSync(SOCK)) {
    const server = http.createServer(handle);
    server.on("upgrade", proxyUpgrade);
    server.listen(PORT, () => console.log(`moose-terminal listening on :${PORT}`));
    return;
  }
  if (tries > 100) {
    console.error("ttyd did not start");
    process.exit(1);
  }
  setTimeout(() => listenWhenReady(tries + 1), 100);
}
listenWhenReady();
