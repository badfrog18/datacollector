// Grenzwert-Alarme im Reiter „Benachrichtigung“ (Regeln je Variable, Auswertung in app/alarms.py).
"use strict";
(function () {
  const OPS = [[">", "über"], ["<", "unter"], ["=", "gleich"], ["!=", "ungleich"], ["stale", "kein neuer Wert"]];
  const STATE = {ok: "ok", Alarm: "err", "verzögert": "warn", "kein Wert": "warn"};
  const num = x => Number(x).toLocaleString(window.DCI18N ? DCI18N.locale() : undefined, {maximumFractionDigits: 6});

  // Variablen-Id → {v: Variable, c: Verbindung}. Regeln speichern nur die Id.
  function allVars() {
    const out = new Map();
    for (const c of (typeof CONNS !== "undefined" ? CONNS : [])) for (const v of c.variables) out.set(v.id, {v, c});
    return out;
  }

  const unitOf = v => (v && (v.unit || (v.meter && v.meter.kind ? v.meter.unit : ""))) || "";

  // Bedingung lesbar, z. B. „< 50 W Hysterese 5 W“.
  function condHtml(r, unit) {
    const u = unit ? " " + unit : "";
    if (r.op === "stale") return `<span>kein neuer Wert seit</span> <span class="notr">${num(r.delay_min)} min</span>`;
    const lim = typeof r.limit === "number" ? num(r.limit) + u : `„${r.limit}“`;
    let h = `<span class="notr">${esc(r.op === "!=" ? "≠" : r.op)} ${esc(lim)}</span>`;
    if (r.hyst) h += ` <span class="muted"><span>Hysterese</span> <span class="notr">${esc(num(r.hyst) + u)}</span></span>`;
    if (r.delay_min) h += ` <span class="muted"><span>Verzögerung</span> <span class="notr">${num(r.delay_min)} min</span></span>`;
    return h;
  }

  // Wird von loadNotify (app.js) mit der Antwort von /api/notify aufgerufen.
  window.renderAlarms = function (N) {
    const vars = allVars(), st = N.alarm_state || {};
    const body = $("#alarmList");
    body.innerHTML = (N.alarms || []).map(r => {
      const x = vars.get(r.vid), s = st[r.id] || {};
      const state = !x ? "Variable fehlt" : (r.enabled ? (s.status || "–") : "aus");
      const unit = x ? unitOf(x.v) : "";
      const val = s.value != null && x ? ` <span class="muted notr">(${esc(typeof s.value === "number" ? num(s.value) + (unit ? " " + unit : "") : s.value)})</span>` : "";
      return `<tr data-id="${esc(r.id)}">
        <td><input type="checkbox" class="alEn"${r.enabled ? " checked" : ""}></td>
        <td translate="no">${esc(r.name)}</td>
        <td translate="no">${x ? esc(`${x.v.name} (${x.c.name})`) : "–"}</td>
        <td>${condHtml(r, unit)}</td>
        <td class="notr">${r.window_from ? esc(`${r.window_from}–${r.window_to}`) : "–"}</td>
        <td><span class="badge ${STATE[state] || ""}">${esc(state)}</span>${val}</td>
        <td><button class="alEdit">Bearbeiten</button> <button class="alDel danger">✕</button></td></tr>`;
    }).join("") || `<tr><td colspan="7" class="muted">Noch keine Regel. Beispiel: PV-Leistung unter 50 W zwischen 10:00 und 16:00 für 30 min.</td></tr>`;
    $$("#alarmList tr[data-id]").forEach(tr => {
      const r = N.alarms.find(a => a.id === tr.dataset.id);
      $(".alEdit", tr).onclick = () => editAlarm(r);
      $(".alDel", tr).onclick = async () => {
        if (confirm(`Regel "${r.name}" löschen?`)) { await api(`/api/notify/alarms/${r.id}`, {method: "DELETE"}); loadNotify(); }
      };
      $(".alEn", tr).onchange = async e => { await api("/api/notify/alarms", {method: "POST", body: {...r, enabled: e.target.checked}}); loadNotify(); };
    });
  };

  // Dialog für eine Regel; ohne r mit Startwerten für eine neue.
  function editAlarm(r) {
    r = r || {name: "", enabled: true, vid: null, op: "<", limit: "", hyst: 0, delay_min: 5, window_from: "", window_to: ""};
    const groups = (typeof CONNS !== "undefined" ? CONNS : []).filter(c => c.variables.length).map(c =>
      `<optgroup label="${esc(c.name)}" data-folder="${esc(JSON.stringify(c.folder || []))}" translate="no">${c.variables.map(v =>
        `<option value="${v.id}"${v.id === r.vid ? " selected" : ""}>${esc(v.name)}</option>`).join("")}</optgroup>`).join("");
    if (!groups) { alert("Bitte zuerst eine Verbindung mit Variablen anlegen."); return; }
    openDialog(`<h2 class="full">${r.id ? "Regel bearbeiten" : "Neue Regel"}</h2>
      <label>Name *<input name="name" value="${esc(r.name)}" required maxlength="100" placeholder="z. B. PV liefert nichts"></label>
      <label>Variable *<select name="vid" class="treeSel" required>${groups}</select></label>
      <label>Bedingung<select name="op">${OPS.map(([k, t]) => `<option value="${k}"${k === r.op ? " selected" : ""}>${esc(t)}</option>`).join("")}</select></label>
      <label class="alLimit">Grenzwert *<input name="limit" value="${esc(r.limit ?? "")}">
        <span class="help">Zahl; bei „gleich“/„ungleich“ auch Text</span></label>
      <label class="alHyst">Hysterese<input name="hyst" type="number" step="any" min="0" value="${esc(r.hyst || 0)}">
        <span class="help">Alarm geht erst, wenn der Wert den Grenzwert um so viel wieder verlassen hat</span></label>
      <label>Verzögerung (Minuten)<input name="delay_min" type="number" step="any" min="0" value="${esc(r.delay_min || 0)}">
        <span class="help alDelayHelp">So lange muss die Bedingung ununterbrochen anstehen</span></label>
      <label>Zeitfenster von<input name="window_from" type="time" value="${esc(r.window_from)}"></label>
      <label>bis<input name="window_to" type="time" value="${esc(r.window_to)}">
        <span class="help">Leer = immer. Auch über Mitternacht, z. B. 22:00 bis 06:00</span></label>
      <label class="inline full"><input type="checkbox" name="enabled"${r.enabled ? " checked" : ""}> Regel aktiv</label>`,
      async form => {
        const e = form.elements, op = e.op.value;
        const lim = e.limit.value.trim();
        await api("/api/notify/alarms", {method: "POST", body: {
          id: r.id, name: e.name.value, enabled: e.enabled.checked, vid: Number(e.vid.value), op,
          limit: op === "stale" ? null : (lim !== "" && !isNaN(Number(lim.replace(",", "."))) ? Number(lim.replace(",", ".")) : lim),
          hyst: Number(e.hyst.value || 0), delay_min: Number(e.delay_min.value || 0),
          window_from: e.window_from.value, window_to: e.window_to.value}});
        loadNotify();
      },
      form => {
        treeSelects(form);
        const upd = () => {
          const op = form.elements.op.value;
          $(".alLimit", form).classList.toggle("hidden", op === "stale");
          form.elements.limit.required = op !== "stale";
          $(".alHyst", form).classList.toggle("hidden", op !== ">" && op !== "<");
          $(".alDelayHelp", form).textContent = op === "stale" ? "Alarm, wenn so lange kein gültiger neuer Wert kam"
            : "So lange muss die Bedingung ununterbrochen anstehen";
        };
        form.elements.op.onchange = upd; upd();
      });
  }

  $("#newAlarm").onclick = () => editAlarm();
})();
