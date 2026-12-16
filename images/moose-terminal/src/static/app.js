// The project page: confirm before a form that ends a session, copy buttons,
// and the live auth state from /status (the login badge, the login URL and code,
// and which launch options the auth method allows).
"use strict";

document.querySelectorAll("form[data-confirm]").forEach((f) => {
  f.addEventListener("submit", (e) => {
    if (!confirm(f.dataset.confirm)) e.preventDefault();
  });
});

// Same mapping as the server's authLabel, so the badge follows /status.
function authLabel(auth) {
  if (!auth.loggedIn) return { text: "Not logged in", dot: "dot-muted" };
  if (auth.method === "api_key") return { text: "Using an API key", dot: "dot-info" };
  return { text: "Logged in with " + auth.method, dot: "dot-success" };
}

// True while the request that starts a login is on its way.
let startingLogin = false;

function applyStatus(status) {
  const badge = document.querySelector(".auth-badge");
  if (badge) {
    const a = authLabel(status.auth);
    badge.querySelector(".dot").className = "dot " + a.dot;
    badge.querySelector(".auth-text").textContent = a.text;
  }

  const login = status.login;
  const waiting = login && login.state === "waiting" && login.url;
  const verifying = login && login.state === "verifying";

  const box = document.getElementById("login-code");
  if (box) {
    box.hidden = !waiting;
    if (waiting) {
      const url = box.querySelector(".url");
      const code = box.querySelector(".code");
      url.href = login.url;
      url.textContent = login.url;
      code.textContent = login.code || "";
      // The code is what the user types on the login page, so copy only that.
      // A login with no code copies the link.
      box.querySelector("[data-copy]").dataset.copy = login.code || login.url;
    }
  }

  // A login that prints a code is a device-code flow: the user enters that code
  // in the browser, and nothing is pasted back. A login that prints only a URL
  // (Claude Code) is the paste-back flow: the browser shows a code to paste.
  const deviceCode = Boolean(login && login.code);
  const failed = login && login.state === "error" && !status.auth.loggedIn;
  const loginButton = document.querySelector("#login-action button");
  if (loginButton) {
    loginButton.disabled = startingLogin || Boolean(login && ["running", "waiting", "verifying"].includes(login.state));
  }

  const hint = document.getElementById("login-hint");
  if (hint) {
    hint.hidden = !waiting && !failed;
    if (failed) hint.textContent = "Sign-in did not finish. Try again.";
    if (waiting) hint.textContent = deviceCode
      ? "Open the link and enter this code."
      : "After you sign in, the browser shows a code. Paste it here.";
  }
  const codeForm = document.getElementById("login-code-form");
  if (codeForm) codeForm.hidden = !waiting || deviceCode;
  const verifyingEl = document.getElementById("login-verifying");
  if (verifyingEl) verifyingEl.hidden = !verifying;

  // Same rule as the server's connected(): logged in with the account method,
  // not an API key. The account login is the full setup, so the login button
  // hides then and the Disconnect button shows. Every CLI names its API key
  // method "api_key"; its account method has its own name.
  const conn = status.auth.loggedIn && status.auth.method !== "api_key";
  const loginAction = document.getElementById("login-action");
  if (loginAction) loginAction.hidden = conn;

  // The Disconnect button is the reverse: it shows only while connected.
  const logoutAction = document.getElementById("logout-action");
  if (logoutAction) logoutAction.hidden = !conn;

  document.querySelectorAll(".toggle[data-requires-auth]").forEach((t) => {
    const want = t.dataset.requiresAuth;
    t.hidden = Boolean(want) && want !== status.auth.method;
  });
}

async function poll() {
  let status;
  try {
    const r = await fetch("/status", { headers: { Accept: "application/json" } });
    if (!r.ok) return;
    status = await r.json();
  } catch {
    return;
  }
  applyStatus(status);
}

// Start the login without leaving the page. The button stays disabled while the
// app's login command works, and the poll below shows the link when it is there.
const loginForm = document.querySelector('form[action="/login"]');
if (loginForm) {
  loginForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    const button = loginForm.querySelector("button");
    button.disabled = true;
    startingLogin = true;
    let ok = false;
    try {
      ok = (await fetch("/login", { method: "POST" })).ok;
    } catch {
      // The server did not answer; the button comes back below.
    }
    startingLogin = false;
    if (ok) await poll();
    else button.disabled = false;
  });
}

// Load the project page again and take this folder's session list from it, so
// a session started in the background shows without losing the pairing code.
async function refreshSessions(card) {
  const r = await fetch("/");
  if (!r.ok) return;
  const page = new DOMParser().parseFromString(await r.text(), "text/html");
  const fresh = [...page.querySelectorAll("[data-folder]")].find((c) => c.dataset.folder === card.dataset.folder);
  const list = fresh && fresh.querySelector("ul.rows, p.empty");
  const old = card.querySelector("ul.rows, p.empty");
  if (list && old) old.replaceWith(list);
}

// A remote session is steered from another device, so starting one opens no
// terminal: it runs in the background, and the button waits for the answer.
document.querySelectorAll("form.session").forEach((form) => {
  form.addEventListener("submit", async (e) => {
    const remote = [...form.querySelectorAll(".toggle[data-remote]")].some((t) => !t.hidden && t.querySelector("input").checked);
    // A plain start opens its own tab, so the section closes right away. After a
    // moment, so the browser has sent the form first. A form with no reveal
    // (an app with no launch options) has no section to close.
    if (!remote) {
      setTimeout(() => {
        const reveal = form.closest("details");
        if (reveal) reveal.open = false;
        form.reset();
      });
      return;
    }
    e.preventDefault();
    const card = form.closest("[data-folder]");
    const button = form.querySelector('button[type="submit"]');
    const status = card.querySelector(".start-status");
    const pair = card.querySelector(".pair");
    const say = (text) => {
      status.textContent = text;
      status.hidden = false;
    };
    button.disabled = true;
    button.textContent = "Starting…";
    pair.hidden = true;
    say("Starting remote control. The first time can take a minute.");
    try {
      const r = await fetch("/start", { method: "POST", headers: { Accept: "application/json" }, body: new URLSearchParams(new FormData(form)) });
      const data = await r.json();
      if (!r.ok) {
        say(data.error || "The session did not start.");
      } else {
        say(data.message || "Session started. Continue on your other device.");
        if (data.code) {
          pair.querySelector(".code").textContent = data.code;
          pair.querySelector("[data-copy]").dataset.copy = data.code;
          pair.hidden = false;
        }
        // Started: close "New session". A failed start stays open to try again.
        const reveal = form.closest("details");
        if (reveal) reveal.open = false;
        form.reset();
        await refreshSessions(card);
      }
    } catch {
      say("The app did not answer. Try again.");
    }
    button.disabled = false;
    button.textContent = "Start";
  });
});

document.querySelectorAll("[data-copy]").forEach((b) => {
  b.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(b.dataset.copy || "");
      const before = b.textContent;
      b.textContent = "Copied";
      setTimeout(() => (b.textContent = before), 1500);
    } catch {
      // The Clipboard API can be refused outside a secure context; ignore.
    }
  });
});

// The list of sessions is drawn by the server, so load the page again when the
// user comes back to this tab. Not while they are adding a project or signing in.
document.addEventListener("visibilitychange", () => {
  if (document.visibilityState !== "visible" || document.querySelector("dialog[open]")) return;
  // A session being started, or a pairing code being typed into another tab.
  if (document.querySelector(".pair:not([hidden]), form.session button[disabled]")) return;
  const code = document.getElementById("login-code");
  const verifying = document.getElementById("login-verifying");
  if ((code && !code.hidden) || (verifying && !verifying.hidden)) return;
  location.reload();
});

// Poll only when the page carries auth or launch options.
if (document.querySelector("[data-auth], .toggle[data-requires-auth]")) {
  poll();
  setInterval(poll, 3000);
}

// The "Add project" folder navigator. The header is a breadcrumb path (each
// part a link, with a "/" before and between). A folder row selects it: a radio
// on the right, or a click anywhere but the name. The name alone goes inside.
// The Select button adds the chosen folder to the saved project list.
const addBtn = document.getElementById("add-project");
const addDialog = document.getElementById("add-dialog");
if (addBtn && addDialog) {
  const crumbs = document.getElementById("add-crumbs");
  const dirs = document.getElementById("add-dirs");
  const newForm = document.getElementById("add-new");
  const inField = document.getElementById("add-in");
  const nameField = document.getElementById("add-name");
  const selectBtn = document.getElementById("add-select");
  let selected = null;

  function setSelected(rel) {
    selected = rel || null;
    selectBtn.disabled = !selected;
  }

  function render(list, selectRel) {
    dirs.replaceChildren();
    setSelected(selectRel || null);
    if (!list.length) {
      const li = document.createElement("li");
      li.className = "empty";
      li.textContent = "No folders.";
      dirs.appendChild(li);
      return;
    }
    for (const d of list) {
      const li = document.createElement("li");
      const a = document.createElement("a");
      a.href = "#";
      a.className = "dir-name";
      a.textContent = d.name;
      a.addEventListener("click", (e) => { e.preventDefault(); browse(d.rel); });
      const radio = document.createElement("input");
      radio.type = "radio";
      radio.name = "project";
      radio.value = d.rel;
      radio.className = "dir-radio";
      radio.setAttribute("aria-label", `Select ${d.name}`);
      if (d.rel === selectRel) radio.checked = true;
      li.appendChild(a);
      li.appendChild(radio);
      // A click on the row (not the name) selects; the name alone goes inside.
      li.addEventListener("click", (e) => {
        if (a.contains(e.target)) return;
        radio.checked = true;
        setSelected(d.rel);
      });
      radio.addEventListener("change", () => setSelected(d.rel));
      dirs.appendChild(li);
    }
  }

  // The breadcrumb path: each folder in the path is a link, with "/" before and
  // between them. The ".." row is gone; the breadcrumb is how to go back up.
  function renderCrumbs(rel) {
    crumbs.replaceChildren();
    const parts = rel.split("/");
    let up = [];
    parts.forEach((part, i) => {
      up.push(part);
      const target = up.join("/");
      const sep = document.createElement("span");
      sep.className = "sep";
      sep.textContent = "/";
      crumbs.appendChild(sep);
      const a = document.createElement("a");
      a.href = "#";
      a.textContent = part;
      if (i === parts.length - 1) a.setAttribute("aria-current", "location");
      a.addEventListener("click", (e) => { e.preventDefault(); browse(target); });
      crumbs.appendChild(a);
    });
    // Keep the current (rightmost) folder in view on a long path.
    crumbs.scrollLeft = crumbs.scrollWidth;
  }

  async function browse(rel, selectRel) {
    const r = await fetch("/browse?rel=" + encodeURIComponent(rel));
    if (!r.ok) return;
    const data = await r.json();
    renderCrumbs(data.rel);
    inField.value = data.rel;
    render(data.dirs, selectRel);
  }

  addBtn.addEventListener("click", () => {
    addDialog.showModal();
    newForm.hidden = true;
    browse("projects");
  });

  document.getElementById("add-new-btn").addEventListener("click", () => {
    newForm.hidden = !newForm.hidden;
    if (!newForm.hidden) nameField.focus();
  });

  document.getElementById("add-new-close").addEventListener("click", () => {
    newForm.hidden = true;
  });

  newForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    const name = nameField.value.trim();
    if (!name) return;
    const body = new URLSearchParams({ in: inField.value, name });
    const r = await fetch("/folders", {
      method: "POST",
      headers: { "Content-Type": "application/x-www-form-urlencoded" },
      body,
    });
    if (r.ok) {
      const data = await r.json();
      nameField.value = "";
      newForm.hidden = true;
      // Re-list the folder we just made and select it, so the user can add it at once.
      browse(inField.value, data.rel);
    }
  });

  selectBtn.addEventListener("click", async () => {
    if (!selected) return;
    const body = new URLSearchParams({ folder: selected });
    const r = await fetch("/projects", {
      method: "POST",
      headers: { "Content-Type": "application/x-www-form-urlencoded" },
      body,
    });
    if (r.ok) window.location = "/";
  });

  document.getElementById("add-close").addEventListener("click", () => addDialog.close());
}
