// ttyd runs this for each terminal tab, with the folder from the URL as its
// first argument and an optional conversation id as the second (ttyd -a). It
// checks both again, starts the app fresh or resuming that conversation, and
// attaches to the new tmux session.
"use strict";

const { resolveFolder, loadDeclaration, startSession, attachTo, markUsed } = require("./lib");

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;

const folder = resolveFolder(process.argv[2]);
if (!folder || (process.argv.length !== 3 && process.argv.length !== 4)) {
  process.stdout.write("This folder cannot be opened. Go back to the projects page and pick a folder.\r\n");
  process.exit(1);
}

let resumeArgs = "";
if (process.argv[3]) {
  if (!UUID.test(process.argv[3])) {
    process.stdout.write("That conversation is not valid.\r\n");
    process.exit(1);
  }
  const decl = loadDeclaration();
  const flag = (decl && decl.sessions && decl.sessions.resume_flag) || "--resume";
  resumeArgs = `${flag} ${process.argv[3]}`;
}

const name = startSession(folder.rel, "", resumeArgs);
if (!name) {
  process.stdout.write("This folder cannot be opened.\r\n");
  process.exit(1);
}
try {
  markUsed(folder.rel);
} catch (e) {
  process.stderr.write(`could not save when ${folder.rel} was used: ${e.message}\n`);
}
process.exit(attachTo(name));
