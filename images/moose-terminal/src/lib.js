// Shared by server.js and attach.js: the path check and the tmux session names.
//
// Every path comes from a URL, so none is trusted. A folder is written as its
// path under /moose: "projects/<path>" or "extra/<Name>/<path>". It must be a
// directory inside a mounted folder, with no "." or ".." part, and its real
// path (after every symlink) must still be inside that mounted folder.
"use strict";

const crypto = require("crypto");
const { spawnSync } = require("child_process");
const fs = require("fs");
const path = require("path");

const MOOSE = process.env.MOOSE_ROOT || "/moose";
const PROJECTS = path.join(MOOSE, "projects");
const EXTRA = path.join(MOOSE, "extra");

function isDir(p) {
  try {
    return fs.statSync(p).isDirectory();
  } catch {
    return false;
  }
}

// The mounted folder a path starts in, as [root dir, number of parts it uses].
function rootOf(parts) {
  if (parts[0] === "projects") return [PROJECTS, 1];
  if (parts[0] === "extra" && parts.length >= 2) return [path.join(EXTRA, parts[1]), 2];
  return [null, 0];
}

// Returns { rel, dir } for a safe folder, or null. `rel` is the clean form of
// the path ("projects/app"), `dir` the real directory to open.
function resolveFolder(rel) {
  if (typeof rel !== "string" || rel.length > 4096 || rel.includes("\0")) return null;
  const parts = rel.split("/").filter((p) => p !== "");
  if (parts.some((p) => p === "." || p === "..")) return null;
  const [root, used] = rootOf(parts);
  if (!root) return null;
  let rootReal;
  let real;
  try {
    rootReal = fs.realpathSync(root);
    real = fs.realpathSync(path.join(root, ...parts.slice(used)));
  } catch {
    return null;
  }
  // The mounted folder itself must not be a symlink, and the target must stay inside it.
  if (rootReal !== root) return null;
  if (real !== rootReal && !real.startsWith(rootReal + "/")) return null;
  if (!isDir(real)) return null;
  return { rel: parts.join("/"), dir: real };
}

// The app image may ship an app.yml declaring its auth, launch options and
// sessions. start.sh turns it into JSON here; both server.js and attach.js read it.
function loadDeclaration() {
  try {
    return JSON.parse(fs.readFileSync("/tmp/moose-terminal/app.json", "utf8"));
  } catch {
    return null;
  }
}

// A project can have several tmux sessions, each its own agent conversation.
// tmux names cannot hold "." or ":", so a name is the folder's short hash plus
// a random suffix, and the folder is also stored in the session's @moose_folder
// option so the page can list a project's sessions.
function newSessionName(rel) {
  const h = crypto.createHash("sha256").update(rel).digest("hex").slice(0, 12);
  return "m" + h + "-" + crypto.randomBytes(3).toString("hex");
}

const TMUX = ["-f", path.join(__dirname, "tmux.conf")];
const SESSION_NAME = /^m[0-9a-f]{12}-[0-9a-f]{6}$/;

// Start a new tmux session for the folder and run session.sh in it. `flags` are
// the launch-option flags to append to the app's command, `resume` the id of a
// saved conversation to go on with, and `remote` marks a session that can also
// be steered from another device. `shell` starts a plain bash in the folder
// instead of the app's command (the "Open the terminal" button of the Session
// ended section). Returns the session name, or null when the folder cannot be
// opened.
//
// The page needs to know which conversation a running session writes, so it
// lists it once. A resumed one is known. A fresh one is known when the app can
// be told the id to use (sessions.new_id_flag in app.yml). Other apps are
// matched by the file they hold open (see openFiles).
function startSession(rel, { flags = "", resume = "", remote = false, shell = false } = {}) {
  const folder = resolveFolder(rel);
  if (!folder) return null;
  const name = newSessionName(rel);
  const sessions = (loadDeclaration() || {}).sessions || {};
  let conversation = resume;
  let args_ = "";
  if (shell) {
    // A shell is not a conversation: it takes no resume id and no launch flags.
    conversation = "";
  } else if (resume) {
    args_ = `${sessions.resume_flag || "--resume"} ${resume}`;
  } else if (sessions.new_id_flag) {
    conversation = crypto.randomUUID();
    args_ = `${sessions.new_id_flag} ${conversation}`;
  }
  const args = [...TMUX, "new-session", "-d", "-s", name, "-c", folder.dir, "-e", `MOOSE_FOLDER=${rel}`];
  // Only pass an env var when it has a value: tmux rejects an empty one, and a
  // missing var is the same as empty to session.sh.
  if (shell) args.push("-e", "MOOSE_TERMINAL_SHELL=1");
  if (flags && !shell) args.push("-e", `MOOSE_LAUNCH_FLAGS=${flags}`);
  if (args_) args.push("-e", `MOOSE_RESUME_ARGS=${args_}`);
  args.push("/opt/moose-terminal/session.sh");
  spawnSync("tmux", args, { stdio: "inherit" });
  // set-option takes a pane target, so the exact session name needs the ":" after it.
  const set = (key, value) => spawnSync("tmux", [...TMUX, "set-option", "-t", `=${name}:`, key, value], { stdio: "ignore" });
  set("@moose_folder", rel);
  if (conversation) set("@moose_conversation", conversation);
  if (remote) set("@moose_remote", "1");
  // The project page lists a shell as "Terminal", not as a new conversation.
  if (shell) set("@moose_shell", "1");
  return name;
}

// The running sessions, newest first. The folder is the last field, since it is
// the only one that can hold the "|" that separates them.
function runningSessions() {
  const format = "#{session_name}|#{session_created}|#{pane_pid}|#{@moose_conversation}|#{@moose_remote}|#{@moose_shell}|#{@moose_folder}";
  const r = spawnSync("tmux", [...TMUX, "list-sessions", "-F", format], { encoding: "utf8" });
  if (r.status !== 0) return []; // no tmux server yet
  return r.stdout.split("\n").filter(Boolean).map((line) => {
    const [name, created, pid, conversation, remote, shell, ...rest] = line.split("|");
    return { name, started: Number(created) * 1000, pid: Number(pid), conversation, remote: remote === "1", shell: shell === "1", rel: rest.join("|") };
  }).filter((s) => SESSION_NAME.test(s.name)).sort((a, b) => b.started - a.started);
}

// The files held open by a session's processes. This is how a running session
// is matched to its transcript for an app that cannot be told the id up front.
function openFiles(pid) {
  const children = new Map();
  for (const entry of fs.readdirSync("/proc")) {
    if (!/^[0-9]+$/.test(entry)) continue;
    try {
      // The parent pid is the second field after the ")" that ends the name.
      const stat = fs.readFileSync(`/proc/${entry}/stat`, "utf8");
      const ppid = Number(stat.slice(stat.lastIndexOf(")") + 2).split(" ")[1]);
      if (!children.has(ppid)) children.set(ppid, []);
      children.get(ppid).push(Number(entry));
    } catch {
      // The process ended while we were reading.
    }
  }
  const files = new Set();
  const queue = [pid];
  while (queue.length) {
    const p = queue.shift();
    queue.push(...(children.get(p) || []));
    try {
      for (const fd of fs.readdirSync(`/proc/${p}/fd`)) {
        try {
          files.add(fs.readlinkSync(`/proc/${p}/fd/${fd}`));
        } catch {
          // Closed since the listing.
        }
      }
    } catch {
      // Ended, or not ours to read.
    }
  }
  return files;
}

// True while the tmux session exists. attach.js asks it after tmux returns, to
// tell a session that ended from a client that only detached or lost its network.
function sessionExists(name) {
  return spawnSync("tmux", [...TMUX, "has-session", "-t", `=${name}`], { stdio: "ignore" }).status === 0;
}

// Attach to a running session by name. Returns the tmux exit status.
function attachTo(name) {
  const r = spawnSync("tmux", ["-f", path.join(__dirname, "tmux.conf"), "attach-session", "-t", `=${name}`], { stdio: "inherit" });
  return r.status ?? 1;
}

// When each folder was last opened, kept in the persisted home.
function stateDir() {
  return path.join(process.env.HOME || "/tmp", ".local", "state", "moose-terminal");
}

function readRecent() {
  try {
    return JSON.parse(fs.readFileSync(path.join(stateDir(), "recent.json"), "utf8"));
  } catch {
    return {};
  }
}

function markUsed(rel) {
  const dir = stateDir();
  const recent = readRecent();
  recent[rel] = Date.now();
  fs.mkdirSync(dir, { recursive: true });
  const tmp = path.join(dir, `recent.json.${process.pid}`);
  fs.writeFileSync(tmp, JSON.stringify(recent));
  fs.renameSync(tmp, path.join(dir, "recent.json"));
}

// The folders the user added as projects, newest first. The page lists these,
// not every subfolder of projects/, so a project is added with "Add project",
// not auto-discovered. A folder the user later deletes stays in the file and is
// skipped on the page (resolveFolder returns null for it).
function readProjects() {
  try {
    const list = JSON.parse(fs.readFileSync(path.join(stateDir(), "projects.json"), "utf8"));
    return Array.isArray(list) ? list.filter((r) => typeof r === "string") : [];
  } catch {
    return [];
  }
}

function addProject(rel) {
  const list = readProjects().filter((r) => r !== rel);
  list.unshift(rel);
  const dir = stateDir();
  fs.mkdirSync(dir, { recursive: true });
  const tmp = path.join(dir, `projects.json.${process.pid}`);
  fs.writeFileSync(tmp, JSON.stringify(list));
  fs.renameSync(tmp, path.join(dir, "projects.json"));
}

module.exports = { SESSION_NAME, runningSessions, openFiles, MOOSE, PROJECTS, EXTRA, isDir, resolveFolder, loadDeclaration, startSession, sessionExists, attachTo, readRecent, markUsed, readProjects, addProject };
