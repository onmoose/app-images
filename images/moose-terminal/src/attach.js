// ttyd runs this for each terminal tab, with the folder from the URL as its
// first argument and an optional session name as the second (ttyd -a). It checks
// the folder again, attaches to the named session, or the folder's newest
// session, or starts a fresh one.
"use strict";

const { resolveFolder, listSessions, startSession, attachTo, markUsed } = require("./lib");

const folder = resolveFolder(process.argv[2]);
if (!folder || (process.argv.length !== 3 && process.argv.length !== 4)) {
  process.stdout.write("This folder cannot be opened. Go back to the projects page and pick a folder.\r\n");
  process.exit(1);
}

let name = process.argv[3] || "";
if (name) {
  // A named session must exist and belong to this folder.
  const s = listSessions().find((s) => s.name === name && s.rel === folder.rel);
  if (!s) {
    process.stdout.write("That session is not running. Go back and start a new one.\r\n");
    process.exit(1);
  }
} else {
  // No name: attach to the folder's newest session, or start a fresh one.
  const sessions = listSessions().filter((s) => s.rel === folder.rel);
  name = sessions.length ? sessions[0].name : startSession(folder.rel, "");
  if (!name) {
    process.stdout.write("This folder cannot be opened.\r\n");
    process.exit(1);
  }
}

try {
  markUsed(folder.rel);
} catch (e) {
  process.stderr.write(`could not save when ${folder.rel} was used: ${e.message}\n`);
}
process.exit(attachTo(name));
