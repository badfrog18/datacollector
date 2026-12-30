"use strict";
// Anmeldeseite, eigenständig ohne app.js.
const f = document.getElementById("loginForm");
f.onsubmit = async e => {
  e.preventDefault();
  const err = document.getElementById("loginErr");
  err.textContent = "";
  const r = await fetch("/api/login", {method: "POST", headers: {"Content-Type": "application/json", "X-DC": "1"},
    body: JSON.stringify({username: f.username.value, password: f.password.value})});
  const d = await r.json().catch(() => ({}));
  if (!r.ok) { err.textContent = d.detail || "Anmeldung fehlgeschlagen"; f.password.select(); return; }
  // Rücksprung nur auf Pfade dieser Seite, sonst wäre ein Link auf eine fremde Seite möglich. Der Browser löst die
  // Adresse selbst auf: Er lässt z. B. Tabs weg, aus „/<Tab>/fremde.seite“ würde sonst „//fremde.seite“.
  const next = new URLSearchParams(location.search).get("next");
  let to = null;
  try { to = next && next.startsWith("/") ? new URL(next, location.origin) : null; } catch { /* ungültig: Startseite */ }
  location.href = to && to.origin === location.origin && d.role !== "betrachter" ? to.href : d.home;
};
fetch("/api/login-info").then(r => r.json()).then(d => { document.getElementById("ldapHint").hidden = !d.ldap; }).catch(() => {});
// Schon angemeldet: gleich weiter. Noch kein Benutzer angelegt: zur Ersteinrichtung.
fetch("/api/me").then(async r => {
  if (r.ok) { const d = await r.json(); location.href = d.role === "betrachter" ? "/ansicht" : "/"; return; }
  const d = await r.json().catch(() => ({}));
  if (d.setup) location.href = "/einrichtung";
}).catch(() => {});
