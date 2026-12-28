"use strict";
// Benutzerverwaltung, Domänen-Anmeldung, Web-Zugang, Änderungsprotokoll (nur Admin)
(() => {
  let DATA = null;
  const ROLE = {admin: "Admin", bearbeiter: "Bearbeiter", betrachter: "Betrachter"};
  const SRC = {lokal: "lokal", ad: "Domäne"};
  const fmtTs = t => t ? new Date(t * 1000).toLocaleString(DCI18N.locale()) : "–";

  // Beim Öffnen des Reiters: Benutzerliste, danach alle anderen Karten der Seite.
  window.loadUsers = async function () {
    DATA = await api("/api/users");
    const vn = Object.fromEntries(DATA.views.map(v => [v.id, v.name]));
    const shared = DATA.views.filter(v => v.shared).length;
    $("#userList").innerHTML = DATA.users.map(u => `<tr>
      <td><b>${esc(u.username)}</b></td><td>${esc(u.display)}</td><td>${ROLE[u.role]}</td><td>${SRC[u.source] || u.source}</td>
      <td>${u.role === "betrachter" ? esc([shared ? `${shared} freigegebene` : "", ...u.views.map(id => vn[id]).filter(Boolean)].filter(Boolean).join(", ") || "keine") : "alle"}</td>
      <td>${fmtTs(u.last_login)}</td><td>${!u.enabled ? "<span class='verr'>gesperrt</span>" : u.ad_block ? `<span class="verr">gesperrt (Domäne)</span> <span class="muted">${esc(u.ad_block)}</span>` : "✓"}</td>
      <td class="row"><button data-edit="${u.id}">Bearbeiten</button><button class="danger" data-del="${u.id}">Löschen</button></td></tr>`).join("")
      || `<tr><td colspan="8" class="muted">Noch kein Benutzer. Der erste Benutzer muss ein Admin sein – danach ist die Anmeldung aktiv.</td></tr>`;
    $$("#userList [data-edit]").forEach(b => b.onclick = () => editUser(DATA.users.find(u => u.id === +b.dataset.edit)));
    $$("#userList [data-del]").forEach(b => b.onclick = async () => {
      const u = DATA.users.find(x => x.id === +b.dataset.del);
      if (!confirm(`Benutzer „${u.username}“ löschen?`)) return;
      try { await api(`/api/users/${u.id}`, {method: "DELETE"}); loadUsers(); } catch (e) { alert(e.message); }
    });
    $("#envAdminHint").textContent = DATA.env_admin ? "Notfall-Zugang über WEBUI_USER/WEBUI_PASSWORD ist aktiv (funktioniert immer, auch wenn die Domäne nicht erreichbar ist)." : "";
    loadLdap(); loadWebAccess(); loadAudit(); loadTokens();
  };

  // Benutzer anlegen (ohne u) oder bearbeiten. Bei Domänen-Benutzern kommen Rolle und Passwort aus dem AD. Nach
  // dem ersten Benutzer ist die Anmeldung aktiv, deshalb wird neu geladen.
  function editUser(u) {
    const isNew = !u;
    u = u || {username: "", display: "", role: DATA.users.length ? "betrachter" : "admin", enabled: true, views: [], source: "lokal"};
    const ad = u.source === "ad";
    openDialog(`<h2 class="full">${isNew ? "Neuer Benutzer" : "Benutzer „" + esc(u.username) + "“"}</h2>
      ${isNew ? `<label>Benutzername *<input name="username" required autocomplete="off"></label>` : ""}
      <label>Anzeigename<input name="display" value="${esc(u.display)}"></label>
      <label>Rolle<select name="role"${ad ? " disabled" : ""}>${Object.entries(ROLE).map(([k, t]) => `<option value="${k}"${k === u.role ? " selected" : ""}>${t}</option>`).join("")}</select>
        ${ad ? `<span class="help">kommt aus den AD-Gruppen</span>` : ""}</label>
      ${ad ? "" : `<label>${isNew ? "Passwort *" : "Neues Passwort"}<input name="password" type="password" autocomplete="new-password" minlength="8"${isNew ? " required" : ""} placeholder="${isNew ? "mind. 8 Zeichen" : "leer = unverändert"}"></label>`}
      <label class="inline"><input type="checkbox" name="enabled"${u.enabled ? " checked" : ""}> aktiv</label>
      <div class="full viewsBox"><span class="lbl">Zusätzlich freigegebene Ansichten (für Betrachter; „für alle“ freigegebene sieht jeder)</span>
        <div class="row">${DATA.views.filter(v => !v.shared).map(v => `<label class="inline"><input type="checkbox" name="v" value="${v.id}"${u.views.includes(v.id) ? " checked" : ""}> ${esc(v.name)}</label>`).join("")
          || `<span class="muted">Keine eingeschränkten Ansichten vorhanden (im Reiter Verlauf anlegen).</span>`}</div></div>`,
      async f => {
        const body = {username: isNew ? f.elements.username.value : u.username, display: f.elements.display.value,
          role: f.elements.role.value, enabled: f.elements.enabled.checked, password: f.elements.password ? f.elements.password.value : "",
          views: $$("input[name=v]:checked", f).map(x => +x.value)};
        if (isNew) {
          const r = await api("/api/users", {method: "POST", body});
          if (r.login_required) { location.reload(); return; }
        } else await api(`/api/users/${u.id}`, {method: "PUT", body});
        loadUsers();
      },
      f => { const upd = () => $(".viewsBox", f).classList.toggle("hidden", f.elements.role.value !== "betrachter"); f.elements.role.onchange = upd; upd(); });
  }
  $("#newUser").onclick = () => editUser(null);

  // ---------- API-Tokens ----------
  let TOK = null;
  const SCOPE = {read: "nur lesen", write: "lesen und ändern"};
  // Liste der API-Tokens. Das Token selbst kennt der Server nicht im Klartext, angezeigt wird nur das Ende.
  async function loadTokens() {
    TOK = await api("/api/tokens");
    $("#tokList").innerHTML = TOK.tokens.map(t => `<tr>
      <td><b>${esc(t.name)}</b> <span class="muted" translate="no">…${esc(t.hint)}</span></td>
      <td translate="no">${esc(t.username)}</td><td>${SCOPE[t.scope] || esc(t.scope)}</td><td>${fmtTs(t.created)}</td>
      <td>${t.expires ? (t.expired ? `<span class='verr'>abgelaufen</span>` : fmtTs(t.expires)) : "nie"}</td>
      <td>${fmtTs(t.last_used)}${t.last_ip ? ` <span class="muted" translate="no">${esc(t.last_ip)}</span>` : ""}${t.user_enabled ? "" : ` <span class='verr'>Benutzer gesperrt</span>`}</td>
      <td><button class="danger" data-revoke="${t.id}">Widerrufen</button></td></tr>`).join("")
      || `<tr><td colspan="7" class="muted">Noch kein Token.</td></tr>`;
    $$("#tokList [data-revoke]").forEach(b => b.onclick = async () => {
      const t = TOK.tokens.find(x => x.id === +b.dataset.revoke);
      if (!confirm(`Token „${t.name}“ widerrufen? Skripte mit diesem Token erhalten sofort keinen Zugriff mehr.`)) return;
      try { await api(`/api/tokens/${t.id}`, {method: "DELETE"}); hideTokenOut(); loadTokens(); } catch (e) { alert(e.message); }
    });
  }
  // Klartext-Token und QR nur einmal zeigen: weg mit „Fertig“, beim Reiterwechsel und sobald das Token benutzt wurde
  let tokWatch = null;
  function hideTokenOut() {
    clearInterval(tokWatch); tokWatch = null;
    $("#tokOut").classList.add("hidden");
    $("#tokValue").value = ""; $("#tokExample").textContent = ""; $("#tokQr").removeAttribute("src");
  }
  $("#tokHide").onclick = hideTokenOut;
  $$(".tab[data-view]").forEach(b => b.addEventListener("click", () => { if (b.dataset.view !== "users") hideTokenOut(); }));
  // Alle 5 s nachsehen, ob das neue Token schon benutzt wurde (App gekoppelt), dann ausblenden.
  function watchTokenUse(id) {
    clearInterval(tokWatch);
    tokWatch = setInterval(async () => {
      if ($("#tokOut").classList.contains("hidden")) { clearInterval(tokWatch); return; }
      try {
        const d = await api("/api/tokens");
        const t = d.tokens.find(x => x.id === id);
        if (!t || t.last_used) { hideTokenOut(); loadTokens(); }
      } catch (e) { /* nächster Versuch */ }
    }, 5000);
  }
  // QR-Code für die Android-App: datacollector://pair?url=…&token=…&name=… (wird nur im Browser erzeugt)
  function showPairQr(token, name) {
    const inp = $("#tokQrUrl");
    const draw = () => {
      const url = inp.value.trim().replace(/\/+$/, "");
      const ok = /^https?:\/\/[^\s/?#]+$/i.test(url);
      $("#tokQrHttp").classList.toggle("hidden", !ok || url.toLowerCase().startsWith("https://"));
      const img = $("#tokQr");
      if (!ok || typeof qrcode !== "function") { img.removeAttribute("src"); return; }
      const q = qrcode(0, "M");
      q.addData(`datacollector://pair?url=${encodeURIComponent(url)}&token=${encodeURIComponent(token)}&name=${encodeURIComponent(name || "")}`);
      q.make();
      img.src = q.createDataURL(Math.max(2, Math.floor(220 / (q.getModuleCount() + 8))), 4);
    };
    if (!inp.value) inp.value = location.origin;
    inp.oninput = draw;
    draw();
  }
  $("#newToken").onclick = () => {
    const users = (TOK ? TOK.users : []).filter(u => u.enabled);
    openDialog(`<h2 class="full">Neues API-Token</h2>
      <label>Name *<input name="name" required maxlength="80" placeholder="z. B. n8n Tagesbericht"></label>
      <label>Benutzer (Rechte)<select name="user_id">${users.map(u => `<option value="${u.id}" translate="no">${esc(u.username)} (${ROLE[u.role]})</option>`).join("")}</select>
        <span class="help">Betrachter-Tokens gelten nur für Dashboards und Ansichten (z. B. Android-App), nicht für die API.</span></label>
      <label>Umfang<select name="scope"><option value="read">nur lesen</option><option value="write">lesen und ändern</option></select></label>
      <label>Gültig<select name="days"><option value="30">30 Tage</option><option value="90">90 Tage</option><option value="365" selected>1 Jahr</option><option value="">unbegrenzt</option></select></label>`,
      async f => {
        if (!f.elements.user_id.value) throw new Error("Kein aktiver Benutzer vorhanden");
        const r = await api("/api/tokens", {method: "POST", body: {name: f.elements.name.value, user_id: +f.elements.user_id.value,
          scope: f.elements.scope.value, days: f.elements.days.value ? +f.elements.days.value : null}});
        $("#tokValue").value = r.token;
        const o = location.origin;
        $("#tokExample").textContent = `curl -H "Authorization: Bearer ${r.token}" ${o}/api/v1/values\n`
          + `curl -H "Authorization: Bearer ${r.token}" "${o}/api/v1/history?connection=<connection>&variable=<variable>&start=-24h"\n\n`
          + `# n8n: HTTP Request → Authentication: Generic Credential Type → Bearer Auth`;
        showPairQr(r.token, r.name);
        $("#tokOut").classList.remove("hidden");
        watchTokenUse(r.id);
        await loadTokens();
        setTimeout(() => $("#tokValue").select(), 50);
      });
  };

  // ---------- Domäne ----------
  const LF = () => $("#ldapForm");
  // Domänen-Einstellungen ins Formular; die Feldnamen entsprechen denen der API.
  async function loadLdap() {
    const d = await api("/api/auth/ldap");
    const f = LF();
    for (const [k, v] of Object.entries(d)) {
      const el = f.elements[k];
      if (!el) continue;
      if (el.type === "checkbox") el.checked = !!v; else el.value = v ?? "";
    }
    showRecheck(d.recheck_state);
  }
  // Stand der regelmäßigen Neuprüfung: Sind Domänen-Benutzer noch aktiv und in ihrer Gruppe?
  function showRecheck(st) {
    const el = $("#ldapRecheckInfo");
    $("#ldapRecheckBtn").hidden = !st || !st.active;
    if (!st || !st.enabled) { el.textContent = ""; return; }
    let t;
    if (st.no_service_account) t = "Ohne Dienstkonto keine regelmäßige Neuprüfung: Sitzungen enden nur nach der Höchstdauer, API-Tokens von Domänenbenutzern bleiben gültig.";
    else if (!st.active) t = "Neuprüfung ist aus.";
    else if (!st.last_run) t = "Neuprüfung: noch nicht gelaufen.";
    else if (st.ok === false) t = `Neuprüfung fehlgeschlagen (${fmtTs(st.last_run)}): ${st.error}`;
    else t = `Letzte Neuprüfung ${fmtTs(st.last_run)}: ${st.checked} Benutzer geprüft.`;
    el.innerHTML = `<span>${esc(t)}</span>` + (st.blocked_users && st.blocked_users.length
      ? ` <span class="verr">${esc("Von der Domäne gesperrt: " + st.blocked_users.join(", "))}</span>` : "");
  }
  // Leere Zahlenfelder weglassen, dann gilt der Standard des Servers.
  function readLdap() {
    const f = LF(), out = {};
    for (const el of f.elements) {
      if (!el.name) continue;
      if (el.type === "number") { if (el.value !== "") out[el.name] = +el.value; }
      else out[el.name] = el.type === "checkbox" ? el.checked : el.value;
    }
    return out;
  }
  LF().onsubmit = async e => {
    e.preventDefault();
    try { await api("/api/auth/ldap", {method: "PUT", body: readLdap()}); $("#ldapResult").textContent = "Gespeichert ✓"; }
    catch (err) { $("#ldapResult").textContent = "Fehler: " + err.message; }
  };
  $("#ldapRecheckBtn").onclick = async () => {
    $("#ldapRecheckInfo").textContent = "Prüfe …";
    try { showRecheck(await api("/api/auth/ldap/recheck", {method: "POST"})); loadUsers(); }
    catch (err) { $("#ldapRecheckInfo").textContent = "Fehler: " + err.message; }
  };
  $("#ldapTestBtn").onclick = async () => {
    $("#ldapResult").textContent = "Prüfe …";
    try {
      const r = await api("/api/auth/ldap/test", {method: "POST", body: {settings: readLdap(), username: $("#ldapTestUser").value, password: $("#ldapTestPw").value}});
      if (!r.ok) { $("#ldapResult").textContent = "✗ " + r.error; return; }
      const gd = Object.entries(r.group_dns).map(([role, dn]) => `  ${ROLE[role]}: ${dn || "(nicht eingetragen oder nicht gefunden)"}`).join("\n");
      $("#ldapResult").textContent = `✓ Anmeldung OK: ${r.display || r.username} (${r.dn})\nRolle: ${r.role ? ROLE[r.role] : "KEINE – Benutzer ist in keiner der Gruppen"}\n`
        + `Gruppen-DNs:\n${gd}\nMitglied in ${r.groups.length} Gruppe(n):\n` + r.groups.map(g => "  " + g).join("\n");
    } catch (err) { $("#ldapResult").textContent = "Fehler: " + err.message; }
  };

  // ---------- Web-Zugang (Windows) ----------
  // Karte nur unter Windows; dort lauscht das Programm sonst nur lokal.
  async function loadWebAccess() {
    const d = await api("/api/web-access");
    $("#webAccessCard").classList.toggle("hidden", !d.windows);
    const f = $("#webAccessForm");
    f.elements.enabled.checked = d.enabled; f.elements.port.value = d.port; f.elements.https.checked = d.https;
    $("#fwCmd").textContent = `netsh advfirewall firewall add rule name="Datencollector" dir=in action=allow protocol=TCP localport=${d.port}`;
  }
  $("#webAccessForm").onsubmit = async e => {
    e.preventDefault();
    const f = e.target;
    try {
      await api("/api/web-access", {method: "PUT", body: {enabled: f.elements.enabled.checked, port: +f.elements.port.value, https: f.elements.https.checked}});
      $("#webAccessResult").textContent = "Gespeichert ✓ – wirksam nach Neustart des Programms (Infobereich → Beenden, neu öffnen) bzw. des Dienstes.";
      loadWebAccess();
    } catch (err) { $("#webAccessResult").textContent = "Fehler: " + err.message; }
  };

  // ---------- Änderungsprotokoll ----------
  // Wer hat wann was geändert (letzte 300 Einträge).
  async function loadAudit() {
    const rows = await api("/api/audit?limit=300");
    $("#auditList").innerHTML = rows.map(r => `<tr><td>${fmtTs(r.ts)}</td><td>${esc(r.username)}</td><td>${esc(r.action)}</td><td class="muted">${esc(r.detail)}</td></tr>`).join("")
      || `<tr><td colspan="4" class="muted">Noch keine Einträge.</td></tr>`;
  }
  $("#auditReload").onclick = loadAudit;
  exportLink($("#auditXml"), "/api/audit/export", "xml");
  exportLink($("#auditTxt"), "/api/audit/export", "txt");
})();
