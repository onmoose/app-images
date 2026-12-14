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
      box.querySelector("[data-copy]").dataset.copy = login.url + (login.code ? " " + login.code : "");
    }
  }

  // The code-paste input: only while the login URL is shown. Once a code is
  // submitted, show "Signing in…" instead of the input.
  const hint = document.getElementById("login-hint");
  if (hint) hint.hidden = !waiting;
  const codeForm = document.getElementById("login-code-form");
  if (codeForm) codeForm.hidden = !waiting;
  const verifyingEl = document.getElementById("login-verifying");
  if (verifyingEl) verifyingEl.hidden = !verifying;

  // A claude.ai login is the full setup, so the login button is not needed then.
  const loginAction = document.getElementById("login-action");
  if (loginAction) loginAction.hidden = status.auth.loggedIn && status.auth.method === "claude.ai";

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

// Poll only when the page carries auth or launch options.
if (document.querySelector("[data-auth], .toggle[data-requires-auth]")) {
  poll();
  setInterval(poll, 3000);
}
