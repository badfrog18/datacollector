// Anomalie-Erkennung im Reiter „Benachrichtigung“ (Auswertung in app/anomaly.py).
"use strict";
(function () {
  const MODES = [["level", "Verlauf (Mittelwert je Raster)"], ["cycles", "Schaltspiele je Raster"]];
  const SLOTS = {level: [15, 30, 60], cycles: [60, 120, 240]};
  const PROFILES = [["day", "jeder Tag gleich"], ["workweek", "Werktag / Wochenende"], ["week", "je Wochentag"]];
  const DIRS = [["both", "zu hoch oder zu niedrig"], ["high", "nur zu hoch"], ["low", "nur zu niedrig"]];
  const SENS = [[6, "niedrig"], [4, "normal"], [3, "hoch"]];
  const STATE = {ok: "ok", Alarm: "err", "auffällig": "warn", lernt: "", "kein Wert": "warn"};
  const num = x => x == null ? "–" : Number(x).toLocaleString(window.DCI18N ? DCI18N.locale() : undefined, {maximumFractionDigits: 3});

  // Variablen-Id → {v: Variable, c: Verbindung}. Regeln speichern nur die Id.
  function allVars() {
    const out = new Map();
    for (const c of (typeof CONNS !== "undefined" ? CONNS : [])) for (const v of c.variables) out.set(v.id, {v, c});
    return out;
  }
  const unitOf = v => (v && (v.unit || (v.meter && v.meter.kind ? v.meter.unit : ""))) || "";
  const vname = x => x ? `${x.v.name} (${x.c.name})` : "–";

  // Spalte „Was“: Variable, Verhältnis zweier Variablen oder Schaltspiele.
  function what(r, vars) {
    const x = vars.get(r.vid);
    if (r.mode === "cycles") return `<span translate="no">${esc(vname(x))}</span><br><span class="help">Schaltspiele je Raster</span>`;
    if (r.ref_vid) return `<span translate="no">${esc(vname(x))} / ${esc(vname(vars.get(r.ref_vid)))}</span>`;
    return `<span translate="no">${esc(vname(x))}</span>`;
  }

  // Letzter Wert und was üblich wäre. Beim Verhältnis zweier Variablen gibt es keine Einheit.
  function devHtml(r, s, unit) {
    const l = s.last || {};
    if (l.med == null || l.q == null) return "–";
    const u = r.mode === "level" && !r.ref_vid && unit ? " " + unit : "";
    return `<span class="notr">${esc(num(l.q) + u)}</span> <span class="muted"><span>üblich</span> <span class="notr">${esc(num(l.med))} ± ${esc(num(l.th) + u)}</span></span>`;
  }

  // Wird von loadNotify (app.js) mit der Antwort von /api/notify aufgerufen.
  window.renderAnomalies = function (N) {
    const vars = allVars(), st = N.anomaly_state || {};
    const body = $("#anomalyList");
    if (!body) return;
    body.innerHTML = (N.anomalies || []).map(r => {
      const s = st[r.id] || {}, x = vars.get(r.vid);
      const state = !x ? "Variable fehlt" : (r.enabled ? (s.status || "–") : "aus");
      const learn = s.learn_pct != null && s.learn_pct < 100 ? ` <span class="help notr" style="white-space:nowrap">${s.learn_pct} %</span>` : "";
      return `<tr data-id="${esc(r.id)}">
        <td><input type="checkbox" class="anEn"${r.enabled ? " checked" : ""}></td>
        <td translate="no">${esc(r.name)}</td>
        <td>${what(r, vars)}</td>
        <td><span class="badge ${STATE[state] || ""}">${esc(state)}</span>${learn}</td>
        <td>${devHtml(r, s, x ? unitOf(x.v) : "")}</td>
        <td><button class="anProf">Profil</button> <button class="anEdit">Bearbeiten</button> <button class="anDel danger">✕</button></td></tr>`;
    }).join("") || `<tr><td colspan="6" class="muted">Noch keine Regel. Beispiele: Wärmepumpe taktet ungewöhnlich oft, PV liefert im Verhältnis zur Einstrahlung zu wenig, Verbrauch nachts zu hoch.</td></tr>`;
    $$("#anomalyList tr[data-id]").forEach(tr => {
      const r = N.anomalies.find(a => a.id === tr.dataset.id);
      $(".anEdit", tr).onclick = () => editAnomaly(r);
      $(".anProf", tr).onclick = () => showProfile(r, st[r.id] || {});
      $(".anDel", tr).onclick = async () => {
        if (confirm(`Regel "${r.name}" löschen? Das gelernte Profil geht verloren.`)) {
          await api(`/api/notify/anomalies/${r.id}`, {method: "DELETE"}); loadNotify();
        }
      };
      $(".anEn", tr).onchange = async e => { await api("/api/notify/anomalies", {method: "POST", body: {...r, enabled: e.target.checked}}); loadNotify(); };
    });
  };

  const opts = (list, sel) => list.map(([k, t]) => `<option value="${k}"${String(k) === String(sel) ? " selected" : ""}>${esc(t)}</option>`).join("");

  // Auswahlliste aller Variablen, nach Verbindung gruppiert.
  function varOptions(sel, empty) {
    const groups = (typeof CONNS !== "undefined" ? CONNS : []).filter(c => c.variables.length).map(c =>
      `<optgroup label="${esc(c.name)}" data-folder="${esc(JSON.stringify(c.folder || []))}" translate="no">${c.variables.map(v =>
        `<option value="${v.id}"${v.id === sel ? " selected" : ""}>${esc(v.name)}</option>`).join("")}</optgroup>`).join("");
    return (empty ? `<option value="">${esc(empty)}</option>` : "") + groups;
  }

  // Dialog für eine Regel; ohne r mit Startwerten für eine neue.
  function editAnomaly(r) {
    r = r || {name: "", enabled: true, vid: null, mode: "level", ref_vid: null, ref_min: 0, on_above: 0, slot_min: 60,
      profile: "day", direction: "both", k: 4, min_dev: null, slots: 2, learn_days: 28, min_samples: 5, window_from: "", window_to: ""};
    if (!(typeof CONNS !== "undefined" ? CONNS : []).some(c => c.variables.length)) { alert("Bitte zuerst eine Verbindung mit Variablen anlegen."); return; }
    const sens = SENS.some(([k]) => k === r.k) ? SENS : [...SENS, [r.k, String(r.k)]];
    openDialog(`<h2 class="full">${r.id ? "Regel bearbeiten" : "Neue Anomalie-Regel"}</h2>
      <label>Name *<input name="name" value="${esc(r.name)}" required maxlength="100" placeholder="z. B. Wärmepumpe taktet"></label>
      <label>Variable *<select name="vid" class="treeSel" required>${varOptions(r.vid)}</select></label>
      <label>Art<select name="mode">${opts(MODES, r.mode)}</select></label>
      <label>Raster (Minuten)<select name="slot_min"></select></label>
      <label class="anLevel">Bezugsvariable<select name="ref_vid" class="treeSel">${varOptions(r.ref_vid, "keine")}</select>
        <span class="help">Gelernt wird dann Wert ÷ Bezug, z. B. PV-Leistung ÷ Einstrahlung. So lösen trübe Tage keinen Alarm aus.</span></label>
      <label class="anRef">Bezug mindestens<input name="ref_min" type="number" step="any" min="0" value="${esc(r.ref_min || 0)}">
        <span class="help">Darunter zählt das Raster nicht (z. B. nachts)</span></label>
      <label class="anCyc">Einschaltschwelle<input name="on_above" type="number" step="any" value="${esc(r.on_above || 0)}">
        <span class="help">„Ein“ heißt Wert größer als dieser (z. B. 100 W). Bool: Ein = wahr.</span></label>
      <label>Profil<select name="profile">${opts(PROFILES, r.profile)}</select></label>
      <label>Melden bei<select name="direction">${opts(DIRS, r.direction)}</select></label>
      <label>Empfindlichkeit<select name="k">${opts(sens, r.k)}</select>
        <span class="help">Schwelle in Vielfachen der üblichen Streuung (niedrig 6, normal 4, hoch 3)</span></label>
      <label>Mindestabweichung<input name="min_dev" type="number" step="any" min="0" value="${esc(r.min_dev ?? "")}" placeholder="automatisch">
        <span class="help">Kleinere Abweichungen meldet die Regel nie</span></label>
      <label>Raster in Folge<input name="slots" type="number" min="1" max="48" value="${esc(r.slots)}">
        <span class="help">So viele auffällige Raster hintereinander, bevor gemeldet wird</span></label>
      <label>Lerntage<input name="learn_days" type="number" min="7" max="120" value="${esc(r.learn_days)}">
        <span class="help">Ältere Werte vergisst die Regel, das Profil folgt so den Jahreszeiten</span></label>
      <label>Mindestanzahl je Raster<input name="min_samples" type="number" min="3" max="60" value="${esc(r.min_samples)}">
        <span class="help">Lernphase: so viele Tage (bzw. Wochen bei „je Wochentag“) braucht jedes Raster</span></label>
      <label>Zeitfenster von<input name="window_from" type="time" value="${esc(r.window_from)}"></label>
      <label>bis<input name="window_to" type="time" value="${esc(r.window_to)}">
        <span class="help">Leer = immer. Gelernt wird trotzdem rund um die Uhr.</span></label>
      <label class="inline full"><input type="checkbox" name="enabled"${r.enabled ? " checked" : ""}> Regel aktiv</label>
      <p class="help full">Ändern sich Variable, Art, Bezug, Schwelle, Raster oder Profil, beginnt die Lernphase neu.</p>`,
      async form => {
        const e = form.elements, md = e.min_dev.value.trim();
        await api("/api/notify/anomalies", {method: "POST", body: {
          id: r.id, name: e.name.value, enabled: e.enabled.checked, vid: Number(e.vid.value), mode: e.mode.value,
          ref_vid: e.mode.value === "level" && e.ref_vid.value ? Number(e.ref_vid.value) : null,
          ref_min: Number(e.ref_min.value || 0), on_above: Number(e.on_above.value || 0), slot_min: Number(e.slot_min.value),
          profile: e.profile.value, direction: e.direction.value, k: Number(e.k.value), min_dev: md === "" ? null : Number(md.replace(",", ".")),
          slots: Number(e.slots.value || 2), learn_days: Number(e.learn_days.value || 28), min_samples: Number(e.min_samples.value || 5),
          window_from: e.window_from.value, window_to: e.window_to.value}});
        loadNotify();
      },
      form => {
        treeSelects(form);
        const e = form.elements;
        const upd = () => {
          const m = e.mode.value, cur = Number(e.slot_min.value) || r.slot_min;
          e.slot_min.innerHTML = SLOTS[m].map(s => `<option value="${s}"${s === cur ? " selected" : ""}>${s}</option>`).join("");
          if (!SLOTS[m].includes(cur)) e.slot_min.value = String(m === "cycles" ? 60 : 60);
          $(".anLevel", form).classList.toggle("hidden", m !== "level");
          $(".anRef", form).classList.toggle("hidden", m !== "level" || !e.ref_vid.value);
          $(".anCyc", form).classList.toggle("hidden", m !== "cycles");
        };
        e.mode.onchange = () => { if (!r.id) e.direction.value = e.mode.value === "cycles" ? "high" : "both"; upd(); };
        e.ref_vid.onchange = upd;
        upd();
      });
  }

  // Profil als SVG: Band = üblich ± Schwelle, Linie = Erwartung, Punkte = heutige Raster
  function chart(p, unit) {
    const W = 600, H = 220, L = 54, R = 10, T = 10, B = 22;
    const ax = v => Number(v).toLocaleString(window.DCI18N ? DCI18N.locale() : undefined, {maximumSignificantDigits: 3});
    const ys = [];
    for (const [, m, th] of p.rows) if (m != null) ys.push(m - th, m + th);
    for (const [, q] of p.today) if (q != null) ys.push(q);
    if (!ys.length) return `<p class="muted">Noch keine Daten.</p>`;
    let lo = Math.min(...ys), hi = Math.max(...ys);
    if (hi - lo < 1e-9) { hi += 1; lo -= 1; }
    const pad = (hi - lo) * 0.08; lo -= pad; hi += pad;
    const x = min => L + (W - L - R) * (min + p.slot_min / 2) / 1440, y = v => T + (H - T - B) * (1 - (v - lo) / (hi - lo));
    let band = "", line = "", up = [], dn = [];
    const flush = () => {
      if (up.length) band += `<polygon points="${up.concat(dn.reverse()).join(" ")}" fill="var(--acc)" opacity=".15"/>`;
      up = []; dn = [];
    };
    let path = [];
    for (const [min, m, th] of p.rows) {
      if (m == null) { flush(); if (path.length) line += `<polyline points="${path.join(" ")}" fill="none" stroke="var(--acc)" stroke-width="2"/>`; path = []; continue; }
      up.push(`${x(min).toFixed(1)},${y(m + th).toFixed(1)}`); dn.push(`${x(min).toFixed(1)},${y(m - th).toFixed(1)}`);
      path.push(`${x(min).toFixed(1)},${y(m).toFixed(1)}`);
    }
    flush();
    if (path.length) line += `<polyline points="${path.join(" ")}" fill="none" stroke="var(--acc)" stroke-width="2"/>`;
    const dots = p.today.filter(t => t[1] != null).map(([min, q, s]) =>
      `<circle cx="${x(min).toFixed(1)}" cy="${y(q).toFixed(1)}" r="3.5" fill="${s === "anomal" ? "var(--err)" : "var(--fg)"}"><title>${String(Math.floor(min / 60)).padStart(2, "0")}:${String(min % 60).padStart(2, "0")} ${num(q)}</title></circle>`).join("");
    let axes = "";
    for (let h = 0; h <= 24; h += 6) axes += `<text x="${x(h * 60 - p.slot_min / 2)}" y="${H - 6}" font-size="10" fill="var(--muted)" text-anchor="${h === 24 ? "end" : h ? "middle" : "start"}">${h}:00</text>`;
    for (const v of [lo + pad, (lo + hi) / 2, hi - pad]) axes += `<text x="${L - 4}" y="${y(v) + 3}" font-size="10" fill="var(--muted)" text-anchor="end">${esc(ax(v))}</text>`;
    return `<svg viewBox="0 0 ${W} ${H}" style="width:100%;height:auto" translate="no">${axes}
      <line x1="${L}" x2="${W - R}" y1="${H - B}" y2="${H - B}" stroke="var(--line)"/>${band}${line}${dots}</svg>
      <p class="help"><span>Linie: üblicher Wert, Fläche: Bereich ohne Meldung, Punkte: heutige Raster (rot = auffällig).</span>${unit ? ` <span class="notr">[${esc(unit)}]</span>` : ""}</p>`;
  }

  // Gelerntes Profil ansehen, aus der Datenbank anlernen oder verwerfen.
  async function showProfile(r, s) {
    const vars = allVars(), x = vars.get(r.vid);
    const unit = r.mode === "level" && !r.ref_vid && x ? unitOf(x.v) : "";
    let p, series;
    try {
      [p, series] = await Promise.all([api(`/api/notify/anomalies/${r.id}/profile`), api("/api/history/series")]);
    } catch (e) { alert(e.message); return; }
    const tg = series.targets || [];
    const dt = {day: "", workweek: ["Werktag", "Wochenende"][p.day_type], week: null}[r.profile];
    const wd = r.profile === "week" ? new Date(2024, 0, 1 + p.day_type).toLocaleDateString(window.DCI18N ? DCI18N.locale() : undefined, {weekday: "long"}) : "";
    openDialog(`<h2 class="full"><span>Profil</span> <span translate="no">${esc(r.name)}</span></h2>
      <div class="full"><p class="muted">${dt ? `<span>Tagestyp</span>: <span>${esc(dt)}</span> · ` : ""}${wd ? `<span>Tagestyp</span>: <span class="notr">${esc(wd)}</span> · ` : ""}<span>Lernstand</span> <span class="notr">${s.learn_pct ?? 0} %</span></p>
      <div id="anChart">${chart(p, unit)}</div></div>
      <div class="full row" style="gap:8px;align-items:flex-end">
        ${tg.length ? `<label style="margin:0">Aus Datenbank anlernen<select name="target">${tg.map(t => `<option value="${t.id}" translate="no">${esc(t.name)}</option>`).join("")}</select></label>
        <button type="button" class="anLearn">Anlernen</button>` : `<span class="help">Ohne Datenbank mit Verlauf lernt die Regel nur aus laufenden Werten.</span>`}
        <button type="button" class="anReset danger">Neu lernen</button></div>
      <p class="help full">Anlernen ersetzt das Profil durch die letzten Lerntage aus der Datenbank, die Regel ist danach sofort scharf. Schaltspiele werden dabei aus Minutenwerten gezählt (kürzere Takte gehen verloren).</p>
      <pre class="result full anRes"></pre>`,
      async () => {},
      form => {
        const ok = $("button[value=ok]", form);
        if (ok) ok.classList.add("hidden");
        const res = $(".anRes", form);
        const reload = async () => { $("#anChart", form).innerHTML = chart(await api(`/api/notify/anomalies/${r.id}/profile`), unit); loadNotify(); };
        const learn = $(".anLearn", form);
        if (learn) learn.onclick = async () => {
          learn.disabled = true; res.textContent = "Lade Verlauf …";
          try {
            const o = await api(`/api/notify/anomalies/${r.id}/learn`, {method: "POST", body: {target: Number(form.elements.target.value)}});
            res.textContent = `${o.samples} Rasterwerte gelernt, Lernstand ${o.learn_pct} %`;   // Muster-Schlüssel
            await reload();
          } catch (e) { res.textContent = e.message; } finally { learn.disabled = false; }
        };
        $(".anReset", form).onclick = async () => {
          if (!confirm("Gelerntes Profil verwerfen und neu lernen?")) return;
          await api(`/api/notify/anomalies/${r.id}/reset`, {method: "POST"});
          res.textContent = "Profil verworfen, Lernphase beginnt neu.";
          await reload();
        };
      });
  }

  $("#newAnomaly").onclick = () => editAnomaly();
})();
