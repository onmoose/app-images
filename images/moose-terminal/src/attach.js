// ttyd runs this for each terminal tab, with the folder from the URL as its one
// argument (ttyd -a). It checks the folder again, makes the folder's tmux session
// if it is not running yet, and attaches to it. Two tabs on one folder share it.
"use strict";

const { spawnSync } = require("child_process");
const { resolveFolder, sessionName, startSession, markUsed } = require("./lib");

const TMUX = ["-f", "/opt/moose-terminal/tmux.conf"];

const folder = resolveFolder(process.argv[2]);
if (!folder || process.argv.length !== 3) {
  process.stdout.write("This folder cannot be opened. Go back to the projects page and pick a folder.\r\n");
  process.exit(1);
}

// No launch flags here: a deep link to /p/<folder> starts a plain terminal. The
// "Add session" form on the project page passes the flags instead.
startSession(folder.rel, "");

try {
  markUsed(folder.rel);
} catch (e) {
  process.stderr.write(`could not save when ${folder.rel} was used: ${e.message}\n`);
}
const r = spawnSync("tmux", [...TMUX, "attach-session", "-t", `=${sessionName(folder.rel)}`], { stdio: "inherit" });
process.exit(r.status ?? 1);
