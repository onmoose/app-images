// ttyd runs this for each terminal tab, with the folder from the URL as its
// first argument and an optional second one (ttyd -a). It checks both again,
// then joins the running session, or starts one (fresh, or resuming a saved
// conversation) and attaches to it.
"use strict";

const { SESSION_NAME, resolveFolder, runningSessions, startSession, sessionExists, attachTo, markUsed } = require("./lib");

// The page learns that a session ended from this hidden escape code (an OSC
// sequence, which a terminal reads and does not draw). static/term.js registers
// a handler for 7681 on ttyd's terminal. It is written here, after tmux has
// finished, so tmux cannot swallow it. A dropped network never reaches this
// line, so ttyd's own reconnect still handles that.
const ENDED = "\x1b]7681;ended\x07";

// Write the end code, then stay alive for up to 5 seconds. ttyd closes the
// WebSocket as soon as this process exits, even when it has not sent the last
// output yet. On a busy box the code was then lost, and the page reconnected
// instead of showing "Session ended". For a tab opened from a saved
// conversation, that reconnect started the app again. When the page reads the
// code it drops the terminal frame, and ttyd then stops this process (SIGHUP).
// So the full wait only happens when no page reads the code.
function endTab(status) {
  process.stdout.write(ENDED);
  Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, 5000);
  process.exit(status);
}

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;

const folder = resolveFolder(process.argv[2]);
if (!folder || (process.argv.length !== 3 && process.argv.length !== 4)) {
  process.stdout.write("This folder cannot be opened. Go back to the projects page and pick a folder.\r\n");
  process.exit(1);
}

// The second argument is a running session's name, or a saved conversation's id.
const want = process.argv[3] || "";
const running = runningSessions().filter((s) => s.rel === folder.rel);
let name;
if (SESSION_NAME.test(want)) {
  if (!running.some((s) => s.name === want)) {
    process.stdout.write("That session has ended. Go back to the projects page.\r\n");
    endTab(1);
  }
  name = want;
} else {
  if (want && !UUID.test(want)) {
    process.stdout.write("That conversation is not valid.\r\n");
    process.exit(1);
  }
  // A conversation that is already running is joined, not started twice.
  const open = want && running.find((s) => s.conversation === want);
  name = open ? open.name : startSession(folder.rel, { resume: want });
}
if (!name) {
  process.stdout.write("This folder cannot be opened.\r\n");
  process.exit(1);
}
try {
  markUsed(folder.rel);
} catch (e) {
  process.stderr.write(`could not save when ${folder.rel} was used: ${e.message}\n`);
}
const status = attachTo(name);
// tmux also returns when the user only detaches, so check the session is gone.
if (!sessionExists(name)) endTab(status);
process.exit(status);
