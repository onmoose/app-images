// The one HTTP port of a terminal app. It serves:
//   /                         the project page
//   /p/<folder>/<path>        the terminal page for that folder
//   /logo                     the app's logo, when the image has one
//   /browse?rel=<folder>      the folder picker's directory listing (JSON)
//   /tty/...                  ttyd (xterm.js and its WebSocket), proxied from a unix socket
// A <folder> is written as its path under /moose: "projects/<path>" or
// "extra/<Name>/<path>". No dependencies: only Node's own modules.
"use strict";

const { execFile, spawn, spawnSync } = require("child_process");
const fs = require("fs");
const http = require("http");
const net = require("net");
const path = require("path");
const { SESSION_NAME, EXTRA, resolveFolder, loadDeclaration, startSession, runningSessions, openFiles, readRecent, readProjects, addProject } = require("./lib");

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
const sessionUrl = (rel, name) => folderUrl(rel) + "?t=" + encodeURIComponent(name);
const CONVERSATION = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;

// The app's logo. An app image may put one at /opt/moose-terminal/logo.svg or
// logo.png. It is looked up once at start. SVG comes first because it is sharp
// at any size and is the usual brand format; PNG is accepted for the apps that
// only have a raster logo. Other formats (jpg, webp) are not, to keep the list
// short. With no file, the pages show the app name as text.
const LOGO = [["logo.svg", "image/svg+xml"], ["logo.png", "image/png"]]
  .map(([f, type]) => ({ file: path.join(__dirname, f), type }))
  .find((l) => fs.existsSync(l.file)) || null;

// The h1 of the project page and the error page: the logo when there is one,
// else the name. The <img> alt keeps the name for screen readers and search.
// The page loads the SVG through <img>, and a browser never runs script in an
// SVG that is loaded that way. The /logo response also carries its own CSP, so
// opening /logo in a tab cannot run script either.
const heading = () => (LOGO
  ? `<h1 class="logo"><img src="/logo" alt="${esc(APP)}"></h1>`
  : `<h1>${esc(APP)}</h1>`);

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

function json(res, status, obj) {
  send(res, status, JSON.stringify(obj), "application/json; charset=utf-8");
}

function page(title, body, opts = {}) {
  return `<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, interactive-widget=resizes-content">
<title>${esc(title)}</title><link rel="stylesheet" href="/static/style.css"></head>
<body class="${opts.cls || ""}">${body}<script src="/static/${opts.script || "app.js"}"></script></body></html>`;
}

function errorPage(res, status, msg) {
  send(res, status, page(APP, `<main>${heading()}<p class="error">${esc(msg)}</p><p><a href="/">Back to projects</a></p></main>`));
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
    description: o.description || "",
    flag: o.flag,
    requiresAuth: o.requires_auth || null,
    available: !o.requires_auth || o.requires_auth === method,
    remote: Boolean(o.remote),
    prepare: Array.isArray(o.prepare) && o.prepare.length ? o.prepare : null,
  }));
}

function authLabel(auth) {
  if (!auth.loggedIn) return { text: "Not logged in", dot: "dot-muted" };
  if (auth.method === "api_key") return { text: "Using an API key", dot: "dot-info" };
  return { text: `Logged in with ${auth.method}`, dot: "dot-success" };
}

// "Connected" means logged in with the account method, not an API key. The
// account login is the full setup, so the Disconnect button shows then and the
// "Get login URL" button hides. An API key login keeps the login button, since
// the user can still switch to the account. Every CLI reports its API key
// method as "api_key"; its account method has its own name (claude.ai,
// chatgpt, ...). The same rule lives in static/app.js.
function connected(auth) {
  return auth.loggedIn && auth.method !== "api_key";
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

// The text of a transcript message. It is a string, or a list of blocks (a
// message sent from another device, or one with an image), of which only the
// text ones count. Claude Code's own wrappers around slash commands are not what
// the user wrote.
function messageText(content) {
  const text = Array.isArray(content)
    ? content.filter((b) => b && b.type === "text" && typeof b.text === "string").map((b) => b.text).join(" ")
    : typeof content === "string" ? content : "";
  const clean = text.replace(/\s+/g, " ").trim();
  return /^<(command-|local-command-)/.test(clean) ? "" : clean;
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
      // isMeta marks a line the app added itself.
      if (!name && obj.type === "user" && !obj.isMeta && obj.message) {
        name = messageText(obj.message.content).slice(0, 80);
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
  // An app whose transcripts are not a flat folder of <id>.jsonl declares a
  // sessions.list command instead. The base runs it and reads JSON
  // [{id, name, started}] from stdout; it gets the project's absolute path as
  // MOOSE_PROJECT_DIR. Codex needs this: its threads are nested rollout files,
  // and each records the folder it ran in. `id` must still be what the app's
  // resume flag takes.
  const listCmd = DECL && DECL.sessions && DECL.sessions.list;
  if (Array.isArray(listCmd) && listCmd.length) {
    let r;
    try {
      r = spawnSync(listCmd[0], listCmd.slice(1), {
        encoding: "utf8", timeout: 15000,
        env: { ...process.env, MOOSE_PROJECT_DIR: folder.dir, MOOSE_PROJECT_REL: folder.rel },
      });
    } catch {
      return [];
    }
    if (r.status !== 0) return [];
    try {
      const out = JSON.parse(r.stdout);
      if (!Array.isArray(out)) return [];
      return out
        .map((c) => ({ file: String(c && c.file || ""), id: String(c && c.id || ""), name: String(c && c.name || "Session").slice(0, 80), started: Number(c && c.started) || 0 }))
        .filter((c) => c.id)
        .sort((a, b) => b.started - a.started);
    } catch {
      return [];
    }
  }

  const dir = conversationDir(folder);
  if (!dir) return [];
  let files;
  try {
    files = fs.readdirSync(dir).filter((f) => f.endsWith(".jsonl"));
  } catch {
    return [];
  }
  const out = files.map((f) => ({ id: f.slice(0, -6), file: path.join(dir, f), ...readSessionInfo(path.join(dir, f)) }));
  out.sort((a, b) => b.started - a.started);
  return out;
}

// --- pages -----------------------------------------------------------------

// A project's sessions, newest first: the running ones, then the saved
// conversations no running session has. A running session takes the name of its
// conversation. An open transcript wins over the id the session started with,
// since the user can change conversation inside the app.
function projectSessions(folder, running) {
  const saved = listConversations(folder);
  const taken = new Set();
  const mine = running.filter((s) => s.rel === folder.rel);
  // A shell session runs no conversation, so it never takes a saved one's name.
  const agents = mine.filter((s) => !s.shell);
  const found = new Map();
  const claim = (s, c) => {
    if (!c) return;
    found.set(s.name, c);
    taken.add(c.id);
  };
  // The exact matches first, so a guess by time cannot take one of theirs.
  for (const s of agents) {
    const files = openFiles(s.pid);
    claim(s, saved.find((c) => !taken.has(c.id) && c.file && files.has(c.file))
      || saved.find((c) => !taken.has(c.id) && c.id === s.conversation));
  }
  // An app that declares sessions.match_start stamps a conversation as the
  // session starts, so a fresh session takes the one stamped closest to it.
  if (DECL && DECL.sessions && DECL.sessions.match_start) {
    // A conversation is stamped after its session starts, never before (the
    // second of slack is for tmux counting in whole seconds). The closest pairs
    // are taken first, so a newer session cannot take an older one's.
    const pairs = [];
    for (const s of agents.filter((s) => !found.has(s.name) && !s.conversation)) {
      for (const c of saved) {
        const after = c.started - s.started;
        if (after >= -1000 && after < 15000) pairs.push({ s, c, after });
      }
    }
    for (const { s, c } of pairs.sort((a, b) => a.after - b.after)) {
      if (!found.has(s.name) && !taken.has(c.id)) claim(s, c);
    }
  }
  const live = mine.map((s) => {
    const c = found.get(s.name);
    // A shell is never a saved conversation, so it always shows as "Terminal".
    return { url: sessionUrl(folder.rel, s.name), name: s.shell ? "Terminal" : c ? c.name : "New session", started: s.started, running: true, remote: s.remote };
  });
  const rest = saved.filter((c) => !taken.has(c.id))
    .map((c) => ({ url: conversationUrl(folder.rel, c.id), name: c.name, started: c.started }));
  return [...live, ...rest];
}

// One session row: the name as the link, and when it started underneath.
function sessionRow(s) {
  const state = s.running ? "Running · " : "";
  const remote = s.remote ? ` <span class="badge"><span class="dot dot-info"></span>Remote</span>` : "";
  return `<li><a class="sess" href="${esc(s.url)}" target="_blank" rel="noopener">
<span class="name">${esc(s.name)}${remote}</span>
<span class="sub">${state}Started ${esc(ago(s.started))}</span></a></li>`;
}

// A project panel: the folder path (not a link), an "Open terminal" link, the
// list of its sessions, and "New session". With launch options, that is a reveal
// holding the toggles and Start. An app with none declared (whatever the login)
// has nothing to reveal, so "New session" is one button that starts at once.
function panel(rel, sessions, method) {
  const rows = sessions.map(sessionRow).join("");
  const options = launchOptions(method);
  const opts = options.map((o) =>
    `<label class="toggle" ${o.remote ? "data-remote" : ""} data-requires-auth="${esc(o.requiresAuth || "")}" ${o.available ? "" : "hidden"}>
<input type="checkbox" name="opt" value="${esc(o.id)}" class="toggle-input"><span class="toggle-track"><span class="toggle-knob"></span></span>
<span class="toggle-label">${esc(o.label)}${o.description ? `<small>${esc(o.description)}</small>` : ""}</span></label>`).join("");
  return `<div class="card" data-folder="${esc(rel)}"><div class="card-head">
<span class="proj-name">${esc(rel)}</span>
<a class="open" href="${esc(folderUrl(rel))}" target="_blank" rel="noopener">Open terminal</a></div>
${rows ? `<ul class="rows">${rows}</ul>` : `<p class="empty">No sessions.</p>`}
${options.length ? `<details class="new-session"><summary>New session</summary>
<form method="post" action="/start" class="session" target="_blank">
<input type="hidden" name="folder" value="${esc(rel)}">${opts}
<button class="btn btn-primary btn-sm" type="submit">Start</button></form></details>` : `<form method="post" action="/start" class="session session-plain" target="_blank">
<input type="hidden" name="folder" value="${esc(rel)}">
<button class="btn btn-secondary btn-sm" type="submit">New session</button></form>`}
<p class="hint start-status" role="status" hidden></p>
<div class="login-code pair" hidden><span class="code"></span>
<button type="button" class="btn btn-secondary btn-sm" data-copy="">Copy</button></div>
</div>`;
}

// A login in one of these states is still going, so the button stays disabled.
function loginBusy() {
  const login = readLogin();
  return Boolean(login) && ["running", "waiting", "verifying"].includes(login.state);
}

function authCard(auth) {
  const a = authLabel(auth);
  const conn = connected(auth);
  // A logout command is declared only when the app can break its login.
  const canLogout = DECL && DECL.auth && Array.isArray(DECL.auth.logout) && DECL.auth.logout.length;
  return `<section class="card" data-auth>
<h3>Login</h3>
<span class="badge auth-badge"><span class="dot ${a.dot}"></span><span class="auth-text">${esc(a.text)}</span></span>
<div class="auth-actions" id="login-action" ${conn ? "hidden" : ""}><form method="post" action="/login"><button class="btn btn-primary" ${loginBusy() ? "disabled" : ""}>Get login URL</button></form></div>
${canLogout ? `<div class="auth-actions" id="logout-action" ${conn ? "" : "hidden"}><form method="post" action="/logout"><button class="btn btn-secondary">Disconnect</button></form></div>` : ""}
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
  let body = `<main>${heading()}`;

  // Top: the login status, when the app declares an auth command.
  if (DECL && DECL.auth && Array.isArray(DECL.auth.status) && DECL.auth.status.length) {
    body += authCard(auth);
  }

  // A project is a folder the user added with "Add project" (kept in the saved
  // list), plus each extra folder the user pointed the app at. Extra folders are
  // already a choice made in moose, so they always show; a projects/ folder is
  // added explicitly, not auto-discovered, so the user can pick a nested one.
  const projects = resolveFolder("projects");
  const projectRows = [];
  for (const rel of readProjects()) {
    const f = resolveFolder(rel);
    if (f) projectRows.push({ rel: f.rel, label: f.rel, dir: f.dir });
  }
  for (const n of subdirs(EXTRA)) {
    const f = resolveFolder(`extra/${n}`);
    if (f) projectRows.push({ rel: f.rel, label: n, dir: f.dir });
  }
  projectRows.sort(byRecent);
  const running = runningSessions();

  if (projects || projectRows.length) {
    body += `<section><h2>Projects</h2>${projectRows.length
      ? projectRows.map((r) => panel(r.rel, projectSessions(r, running), auth.method)).join("")
      : `<p class="empty">No projects yet.</p>`}</section>`;
  }

  // Add a project: one button that opens a folder navigator over the projects
  // tree. The header is a breadcrumb path, each part a link to that folder,
  // plus a "New folder" button that reveals a row to type a name and create it.
  // The body lists subfolders: click a name to go inside, or select a folder and
  // press Select at the bottom to add it to the saved project list.
  if (projects) {
    body += `<section><button class="btn btn-secondary" id="add-project" type="button">Add project</button></section>
<dialog id="add-dialog">
<div class="add-head">
<nav class="crumbs" id="add-crumbs" aria-label="Folder path"></nav>
<button class="btn btn-secondary btn-sm" id="add-new-btn" type="button">New folder</button>
<button class="close" type="button" id="add-close" aria-label="Close">×</button>
</div>
<form id="add-new" class="add-new" hidden>
<input type="hidden" name="in" id="add-in" value="projects">
<input name="name" id="add-name" placeholder="New folder" required pattern="[^/.][^/]*" aria-label="New folder name">
<button class="btn btn-primary btn-sm" type="submit">Create</button>
<button class="close" type="button" id="add-new-close" aria-label="Cancel">×</button>
</form>
<ul class="rows" id="add-dirs"></ul>
<p class="add-hint">Choose the folder where the project will run</p>
<div class="add-foot">
<button class="btn btn-primary" id="add-select" type="button" disabled>Select</button>
</div>
</dialog>`;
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
<iframe id="term" src="${esc(src)}" title="Terminal"></iframe><nav id="keys" aria-label="Extra keys">${keys}</nav>
<section id="ended" hidden><h1>Session ended</h1><p>${esc(APP)} has closed.</p>
<button type="button" id="close-window" class="btn btn-primary">Close window</button>
<p id="closed-note" hidden>You can close this tab now. <a href="/">Back to projects</a></p>
<form method="post" action="/start"><input type="hidden" name="folder" value="${esc(folder.rel)}"><input type="hidden" name="shell" value="1">
<button type="submit" class="btn btn-secondary btn-sm">Open the terminal</button></form></section>`,
  { cls: "terminal", script: "term.js" }));
}

const NAME = /^[A-Za-z0-9_][A-Za-z0-9._ -]*$/;

// The folder picker's view of a directory: its subfolders and the parent path.
function browseJson(res, rel) {
  const folder = resolveFolder(rel);
  if (!folder || (folder.rel !== "projects" && !folder.rel.startsWith("projects/"))) {
    return json(res, 400, { error: "That folder cannot be browsed." });
  }
  const dirs = subdirs(folder.dir).map((n) => ({ name: n, rel: `${folder.rel}/${n}` }));
  const parts = folder.rel.split("/");
  const parent = parts.length > 1 ? parts.slice(0, -1).join("/") : null;
  json(res, 200, { rel: folder.rel, parent, dirs });
}

// Make a folder in the picker. Returns JSON; the page re-lists after.
function newFolder(res, inRel, name) {
  const parent = resolveFolder(inRel);
  if (!parent || (parent.rel !== "projects" && !parent.rel.startsWith("projects/"))) {
    return json(res, 400, { error: "That folder cannot be used." });
  }
  if (!NAME.test(name) || name.length > 255) return json(res, 400, { error: "Use a name without / and that does not start with a dot." });
  const dest = path.join(parent.dir, name);
  try {
    fs.mkdirSync(dest);
  } catch (e) {
    return json(res, 409, { error: e.code === "EEXIST" ? `A folder named ${name} is already there.` : `The folder could not be made: ${e.message}` });
  }
  json(res, 200, { ok: true, rel: `${parent.rel}/${name}` });
}

// Add a folder to the saved project list. The picker only offers subfolders of
// projects/, so a project is "projects/<path>", never the projects root itself.
function addProjectRequest(res, rel) {
  const folder = resolveFolder(rel);
  if (!folder || !folder.rel.startsWith("projects/")) {
    return json(res, 400, { error: "That folder cannot be a project." });
  }
  addProject(folder.rel);
  json(res, 200, { ok: true, rel: folder.rel });
}

// Run an option's prepare command. It prints JSON: what to show the user
// ({code, message}), or {error}. It can take a minute, so it must not block.
function prepare(cmd, dir) {
  return new Promise((resolve) => {
    execFile(cmd[0], cmd.slice(1), { cwd: dir, encoding: "utf8", timeout: 320000 }, (err, stdout) => {
      let out = {};
      try {
        out = JSON.parse(stdout) || {};
      } catch {
        // Not JSON; the exit status below still says whether it worked.
      }
      if (err && !out.error) out.error = "Could not get the session ready.";
      resolve(out);
    });
  });
}

// Start the folder's session with the chosen launch options. The flags come from
// the declaration, never from the request: only the option ids are read. A plain
// session is a form that opens a new tab, and gets sent to its terminal. A
// remote one is steered from elsewhere, so the page sends it in the background
// and gets JSON back.
//
// With shell set, it starts a plain bash in the folder instead. The "Session
// ended" section posts this from its Open the terminal button. It goes through
// the same Origin check and code path as any start, and takes no options.
async function startSessionRequest(req, res, rel, ids, shell) {
  const wantsJson = String(req.headers.accept || "").includes("application/json");
  const fail = (status, msg) => (wantsJson ? json(res, status, { error: msg }) : errorPage(res, status, msg));
  const folder = resolveFolder(rel);
  if (!folder) return fail(400, "That folder cannot be opened.");
  if (shell) {
    const name = startSession(folder.rel, { shell: true });
    if (!name) return fail(400, "That folder cannot be opened.");
    if (wantsJson) return json(res, 200, { url: sessionUrl(folder.rel, name) });
    return redirect(res, sessionUrl(folder.rel, name));
  }
  const method = authStatus().method;
  const asked = launchOptions(method).filter((o) => ids.includes(o.id));
  const chosen = asked.filter((o) => o.available);
  // Starting without an option the user turned on would look like it worked.
  if (chosen.length < asked.length) return fail(409, "Could not turn that option on. Check that you are signed in, then try again.");
  const shown = {};
  for (const o of chosen.filter((o) => o.prepare)) {
    const out = await prepare(o.prepare, folder.dir);
    if (out.error) return fail(502, String(out.error));
    Object.assign(shown, { code: out.code, message: out.message });
  }
  const remote = chosen.some((o) => o.remote);
  const name = startSession(folder.rel, { flags: chosen.map((o) => o.flag).join(" "), remote });
  if (!name) return fail(400, "That folder cannot be opened.");
  if (wantsJson) return json(res, 200, { ...shown, url: sessionUrl(folder.rel, name) });
  redirect(res, sessionUrl(folder.rel, name));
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
  // Written before login.py starts, so the page never reads an older login's
  // state while this one comes up.
  fs.writeFileSync(LOGIN_STATE, JSON.stringify({ state: "running", url: null, code: null, output: "" }));
  const child = spawn("python3", ["/opt/moose-terminal/login.py", JSON.stringify(cmd), LOGIN_STATE, LOGIN_CODE], {
    detached: true, stdio: "ignore",
  });
  child.unref();
  redirect(res, "/");
}

// Run the declared logout command and wait, so the page that loads next already
// shows "Not logged in". A logout that fails is left alone: the page shows the
// real state from auth.status, which is the truth either way.
function startLogout(res) {
  const cmd = DECL && DECL.auth && DECL.auth.logout;
  if (!Array.isArray(cmd) || !cmd.length) return errorPage(res, 400, "This app has no logout command.");
  try {
    spawnSync(cmd[0], cmd.slice(1), { encoding: "utf8", timeout: 15000, stdio: "ignore" });
  } catch {
    // The command was not runnable; the next page shows the real state.
  }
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

function logoFile(res) {
  if (!LOGO) return errorPage(res, 404, "Not found.");
  fs.readFile(LOGO.file, (err, data) => {
    if (err) return errorPage(res, 404, "Not found.");
    // The CSP blocks script and everything else in an SVG opened on its own
    // (the default-src 'none' also stops it loading other files). Inline style
    // is allowed because SVG logos use it. The logo only changes with the image,
    // so a day of cache is safe, and a new image shows its logo after a day at most.
    send(res, 200, data, LOGO.type, {
      "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; sandbox",
      "Cache-Control": "public, max-age=86400",
    });
  });
}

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
  if (args.length === 2 && !CONVERSATION.test(args[1]) && !SESSION_NAME.test(args[1])) return refuse(403, "Forbidden");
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
      if (p === "/browse") return browseJson(res, url.searchParams.get("rel") || "projects");
      if (p === "/logo") return logoFile(res);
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
        const conversation = url.searchParams.get("s") || "";
        if (conversation && !CONVERSATION.test(conversation)) return errorPage(res, 400, "That conversation is not valid.");
        const running = url.searchParams.get("t") || "";
        if (running && !SESSION_NAME.test(running)) return errorPage(res, 400, "That session is not valid.");
        return terminalPage(res, folder, running || conversation);
      }
      return errorPage(res, 404, "Not found.");
    }
    if (req.method === "POST") {
      if (!sameOrigin(req)) return errorPage(res, 403, "This request did not come from this app's own page.");
      const form = await readForm(req);
      if (p === "/folders") return newFolder(res, form.get("in") || "", form.get("name") || "");
      if (p === "/projects") return addProjectRequest(res, form.get("folder") || "");
      if (p === "/start") return await startSessionRequest(req, res, form.get("folder") || "", form.getAll("opt"), form.get("shell") === "1");
      if (p === "/login") return startLogin(res);
      if (p === "/login-code") return submitCode(res, form.get("code") || "");
      if (p === "/logout") return startLogout(res);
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
