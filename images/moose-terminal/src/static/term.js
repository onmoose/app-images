// The key bar under the terminal, for phones: Esc, Ctrl, Tab and the arrows.
// The terminal is ttyd's own page in a same-origin frame. ttyd puts its xterm.js
// terminal on window.term, and term.input() sends keys as if they were typed.
const frame = document.getElementById("term");
const ended = document.getElementById("ended");
const keys = document.getElementById("keys");
const SEQ = { esc: "\x1b", tab: "\t", up: "\x1b[A", down: "\x1b[B", right: "\x1b[C", left: "\x1b[D" };
const ctrlButton = document.querySelector('#keys [data-key="ctrl"]');
let ctrl = false;

const term = () => frame.contentWindow && frame.contentWindow.term;

function setCtrl(on) {
  ctrl = on;
  ctrlButton.classList.toggle("armed", on);
}

// Ctrl and a letter: the control character, as a real keyboard sends it.
function ctrlChar(ch) {
  if (ch === " ") return "\x00";
  if (ch === "?") return "\x7f";
  const c = ch.toUpperCase().charCodeAt(0);
  return c >= 64 && c <= 95 ? String.fromCharCode(c - 64) : ch;
}

document.querySelectorAll("#keys button").forEach((b) => {
  // Keep the focus (and the phone's keyboard) in the terminal.
  b.addEventListener("pointerdown", (e) => e.preventDefault());
  b.addEventListener("click", () => {
    const t = term();
    if (!t) return;
    if (b.dataset.key === "ctrl") {
      setCtrl(!ctrl);
    } else {
      t.input(SEQ[b.dataset.key]);
      setCtrl(false);
    }
    t.focus();
  });
});

// With Ctrl on, the next typed character becomes a control character. These run
// in the capture phase, before xterm.js sees the key. A phone keyboard often
// sends no usable keydown, so beforeinput covers it.
frame.addEventListener("load", () => {
  if (sessionEnded) return; // the frame now holds about:blank
  const doc = frame.contentDocument;
  const take = (e, ch) => {
    if (!ctrl || !ch || ch.length !== 1) return;
    e.preventDefault();
    e.stopImmediatePropagation();
    setCtrl(false);
    term().input(ctrlChar(ch));
  };
  doc.addEventListener("keydown", (e) => take(e, e.key), true);
  doc.addEventListener("beforeinput", (e) => take(e, e.data), true);
});

// The session ended. attach.js writes the hidden code ESC ] 7681 ; ended BEL
// after tmux has finished. xterm.js hands it to this handler and draws nothing.
// The frame and key bar go away. The frame is also pointed at about:blank:
// ttyd would reconnect when its command exits, and that would run attach.js
// again (for a tab opened from a saved conversation, it would start the app).
let sessionEnded = false;
function showEnded() {
  if (sessionEnded) return;
  sessionEnded = true;
  frame.src = "about:blank";
  frame.hidden = true;
  keys.hidden = true;
  ended.hidden = false;
  document.getElementById("close-window").focus();
}

// ttyd sets window.term a few milliseconds after the frame's load event, and
// the first output can follow soon after. A setter on the frame's window runs
// the moment ttyd assigns it, so the handler is in place before any output,
// including the end code that a reconnect to an ended session prints at once.
frame.addEventListener("load", () => {
  if (sessionEnded) return;
  const w = frame.contentWindow;
  const hook = (t) => t.parser.registerOscHandler(7681, (data) => {
    if (data !== "ended") return false;
    showEnded();
    return true;
  });
  if (w.term) return hook(w.term);
  let value;
  Object.defineProperty(w, "term", {
    configurable: true,
    get: () => value,
    set: (t) => {
      value = t;
      Object.defineProperty(w, "term", { value: t, writable: true, configurable: true });
      hook(t);
    },
  });
});

// Close window works when this tab was opened by a link (or has one page of
// history). Otherwise the browser ignores it, so a moment later the button is
// replaced by a note that says what to do. It never does nothing silently.
const closeButton = document.getElementById("close-window");
closeButton.addEventListener("click", () => {
  window.close();
  setTimeout(() => {
    closeButton.hidden = true;
    document.getElementById("closed-note").hidden = false;
  }, 300);
});
