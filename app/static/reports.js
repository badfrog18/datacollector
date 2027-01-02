// Reiter „Berichte“: Verbrauchsberichte als PDF/CSV herunterladen und zeitgesteuert senden (app/report.py).
"use strict";
(function () {
  const KINDS = [["tag", "Tagesbericht"], ["woche", "Wochenbericht"], ["monat", "Monatsbericht"], ["jahr", "Jahresbericht"]];
  const ROWS = {tag: "Stunden", woche: "Tage", monat: "Tage", jahr: "Monate"};
  const WHEN = {tag: "täglich", woche: "montags", monat: "am 1. des Monats", jahr: "am 1. Januar"};
  let R = {reports: [], channels: [], max_items: 12}, META = null, LANGS = null;
  const isAdmin = () => typeof ME !== "undefined" && ME && ME.role === "admin";
  const fmtTs = ts => ts ? new Date(ts * 1000).toLocaleString(window.DCI18N ? DCI18N.locale() : undefined,
    {dateStyle: "short", timeStyle: "short"}) : "–";
  const msg = t => { $("#rpResult").textContent = t ? DCI18N.t(t) : ""; };

  // Variablen-Id → {v: Variable, c: Verbindung}. Berichte speichern nur die Id.
  function allVars() {
    const out = new Map();
    for (const c of (typeof CONNS !== "undefined" ? CONNS : [])) for (const v of c.variables) out.set(v.id, {v, c});
    return out;
  }

  // Beim Öffnen des Reiters und nach jeder Änderung. Bearbeiten und Senden sieht nur der Admin.
  window.loadReports = async function () {
    try { R = await api("/api/reports"); } catch (e) { msg(e.message); return; }
    if (!META) META = await api("/api/history/series").catch(() => ({targets: []}));
    $("#newReport").classList.toggle("hidden", !isAdmin());
    const vars = allVars(), tn = new Map((META.targets || []).map(t => [t.id, t.name]));
    const chName = new Map(R.channels.map(c => [c.id, c.name]));
    $("#rpList").innerHTML = R.reports.map(r => {
      const vs = r.items.map(id => vars.get(id)).filter(Boolean)
        .map(x => `${x.v.name} (${x.c.name})${x.v.meter && x.v.meter.kind ? " ⚡" : ""}`);
      const kind = (KINDS.find(k => k[0] === r.kind) || [, r.kind])[1];
      const to = r.channels.length ? r.channels.map(id => chName.get(id) || "?").join(", ") : DCI18N.t("alle Kanäle");
      const sched = r.send && r.enabled
        ? `<span>${esc(WHEN[r.kind])}</span> <span class="notr">${String(r.hour).padStart(2, "0")}:00</span> → <span class="notr">${esc(to)}</span>`
        : `<span class="muted">${esc(r.enabled ? "nur Download" : "aus")}</span>`;
      const st = r.state || {};
      const last = st.sent_at ? `<span class="notr">${esc(fmtTs(st.sent_at))}</span>` : "–";
      const err = st.error ? `<br><span class="badge err">Fehler</span> <span class="help notr" title="${esc(st.error)}">${esc(st.error.slice(0, 80))}</span>` : "";
      const adm = isAdmin() ? `<button class="rpSend" title="Bericht für den gewählten Zeitraum jetzt an die Kanäle senden">Senden</button>
          <button class="rpEdit">Bearbeiten</button> <button class="rpDel danger">✕</button>` : "";
      return `<tr data-id="${esc(r.id)}">
        <td translate="no"><b>${esc(r.name)}</b><br><span class="help">${esc(tn.get(r.target) || "?")}</span></td>
        <td><span>${esc(kind)}</span><br><span class="help">${esc(r.formats.map(f => f.toUpperCase()).join(" + "))}</span></td>
        <td translate="no" class="small">${vs.map(esc).join("<br>") || "–"}</td>
        <td>${sched}${r.next ? `<br><span class="help"><span>nächster</span>: <span class="notr">${esc(fmtTs(r.next))}</span></span>` : ""}</td>
        <td>${last}${err}</td>
        <td><div class="row"><button class="rpPdf">PDF</button><button class="rpCsv">CSV</button>${adm}</div></td></tr>`;
    }).join("") || `<tr><td colspan="6" class="muted">${esc(DCI18N.t(isAdmin()
      ? "Noch kein Bericht. Beispiel: Monatsbericht mit Strombezug, Einspeisung und PV-Ertrag, jeden 1. per E-Mail."
      : "Noch kein Bericht. Berichte legt ein Admin an."))}</td></tr>`;
    $$("#rpList tr[data-id]").forEach(tr => {
      const r = R.reports.find(x => x.id === tr.dataset.id);
      $(".rpPdf", tr).onclick = () => download({id: r.id}, "pdf");
      $(".rpCsv", tr).onclick = () => download({id: r.id}, "csv");
      if (!isAdmin()) return;
      $(".rpEdit", tr).onclick = () => editReport(r);
      $(".rpDel", tr).onclick = async () => {
        if (!confirm(`Bericht „${r.name}“ löschen?`)) return;
        await api(`/api/reports/${r.id}`, {method: "DELETE"}).catch(e => msg(e.message));
        loadReports();
      };
      $(".rpSend", tr).onclick = async e => {
        e.target.disabled = true; msg("Wird gesendet …");
        try {
          const res = await api(`/api/reports/${r.id}/send`, {method: "POST", body: whichBody()});
          msg(Object.entries(res.result).map(([k, v]) => `${k}: ${DCI18N.t(v)}`).join("\n"));
        } catch (err) { msg(err.message); }
        e.target.disabled = false;
      };
    });
  };

  // Gewählter Zeitraum für die API; leer = letzter abgeschlossener Zeitraum.
  function whichBody() {
    const w = $("#rpWhich").value;
    if (w === "current") return {date: new Date().toLocaleDateString("sv")};   // sv = JJJJ-MM-TT
    if (w === "date" && $("#rpDate").value) return {date: $("#rpDate").value};
    return {};
  }

  // Per fetch statt Link, weil der Kopf X-DC mitmuss und Fehler auf der Seite erscheinen sollen.
  async function download(base, format) {
    msg("Bericht wird erstellt …");
    const body = {...base, ...whichBody(), format, lang: DCI18N.lang()};
    let r;
    try {
      r = await fetch("/api/reports/render", {method: "POST", headers: {"Content-Type": "application/json", "X-DC": "1"}, body: JSON.stringify(body)});
    } catch (e) { msg(e.message); return; }
    if (!r.ok) {
      const d = await r.json().catch(() => ({}));
      msg(typeof d.detail === "string" ? d.detail : r.statusText); return;
    }
    const cd = r.headers.get("Content-Disposition") || "";
    const m = /filename\*=UTF-8''([^;]+)/.exec(cd) || /filename="([^"]+)"/.exec(cd);
    const name = m ? decodeURIComponent(m[1]) : `bericht.${format}`;
    const url = URL.createObjectURL(await r.blob());
    const a = document.createElement("a");
    a.href = url; a.download = name; document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 10000);
    msg("");
  }

  // Formular in das Format der API umsetzen, für Speichern und Vorschau gleich.
  function formBody(form, id) {
    const e = form.elements;
    return {id: id || "", name: e.name.value, enabled: e.enabled.checked, target: Number(e.target.value),
      items: $$("input[name=item]:checked", form).map(x => Number(x.value)), kind: e.kind.value,
      send: e.send.checked, hour: Number(e.hour.value || 0),
      formats: ["pdf", "csv"].filter(f => e["f_" + f].checked),
      channels: $$("input[name=ch]:checked", form).map(x => x.value), lang: e.lang.value};
  }

  // Bericht anlegen (ohne r) oder bearbeiten; die Vorschau geht auch ohne Speichern.
  async function editReport(r) {
    META = await api("/api/history/series").catch(() => META || {targets: []});
    if (!LANGS) LANGS = (await api("/api/i18n").catch(() => ({}))).languages || {de: "Deutsch"};
    const targets = META.targets || [];
    if (!targets.length) { alert(DCI18N.t("Bitte zuerst eine Datenbank mit Verlauf (InfluxDB oder SQL) anlegen.")); return; }
    const groups = (typeof CONNS !== "undefined" ? CONNS : []).filter(c => c.variables.length);
    if (!groups.length) { alert(DCI18N.t("Bitte zuerst eine Verbindung mit Variablen anlegen.")); return; }
    r = r || {name: "", enabled: true, target: targets[0].id, items: [], kind: "monat", send: false, hour: 6,
      formats: ["pdf", "csv"], channels: [], lang: ""};
    const sel = new Set(r.items);
    const group = c => `<div class="rpGroup" data-path="${esc([...(c.folder || []), c.name].join(" ").toLowerCase())}"><b translate="no">${esc(c.name)}</b>${c.variables.map(v =>
      `<label class="inline" translate="no"><input type="checkbox" name="item" value="${v.id}"${sel.has(v.id) ? " checked" : ""}>
        ${esc(v.name)}${v.meter && v.meter.kind ? ` <span class="muted">⚡ ${esc(v.unit || v.meter.unit || "")}</span>` : ""}</label>`).join("")}</div>`;
    // Mit Ordnern als Baum; offen sind zuerst nur Ordner, in denen etwas angehakt ist
    const level = n => n.dirs.map(d => `<details class="rpDir"${d.all.some(c => c.variables.some(v => sel.has(v.id))) ? " open" : ""}>
      <summary><span translate="no">${esc(d.path.at(-1))}</span> <small class="muted">${d.all.length}</small></summary>${level(d)}</details>`).join("") + n.items.map(group).join("");
    const varList = level(folderTree(groups)), hasDirs = groups.some(c => (c.folder || []).length);
    const chans = R.channels.map(c => `<label class="inline" translate="no"><input type="checkbox" name="ch" value="${esc(c.id)}"${r.channels.includes(c.id) ? " checked" : ""}>
        ${esc(c.name)}${c.enabled ? "" : ` <span class="muted">(${esc(DCI18N.t("aus"))})</span>`}</label>`).join(" ") ||
      `<span class="muted">${esc(DCI18N.t("Noch kein Kanal – unter „Benachrichtigung“ anlegen."))}</span>`;
    openDialog(`<h2 class="full">${r.id ? "Bericht bearbeiten" : "Neuer Bericht"}</h2>
      <label>Name *<input name="name" value="${esc(r.name)}" required maxlength="100" placeholder="z. B. Strom Haus"></label>
      <label>Datenbank<select name="target" translate="no">${targets.map(t => `<option value="${t.id}"${t.id === r.target ? " selected" : ""}>${esc(t.name)}</option>`).join("")}</select></label>
      <label>Zeitraum<select name="kind">${KINDS.map(([k, t]) => `<option value="${k}"${k === r.kind ? " selected" : ""}>${esc(t)}</option>`).join("")}</select>
        <span class="help rpRowsHelp"></span></label>
      <div><span>Format</span><br><label class="inline"><input type="checkbox" name="f_pdf"${r.formats.includes("pdf") ? " checked" : ""}> PDF</label>
        <label class="inline"><input type="checkbox" name="f_csv"${r.formats.includes("csv") ? " checked" : ""}> CSV</label></div>
      <div class="full"><span>Variablen</span> <span class="help">(<span class="rpCount notr"></span>; ⚡ = <span>Zähler: Verbrauch je Zeile und Summe, sonst Ø/Min/Max</span>)</span>
        <input class="rpFilter" placeholder="Variable, Gerät oder Ordner suchen …"><div class="rpVars${hasDirs ? " tree" : ""}">${varList}</div></div>
      <label class="inline full"><input type="checkbox" name="send"${r.send ? " checked" : ""}> Automatisch senden, sobald der Zeitraum abgeschlossen ist</label>
      <label class="rpSched">Uhrzeit (Stunde)<input name="hour" type="number" min="0" max="23" step="1" value="${esc(r.hour)}">
        <span class="help rpWhenHelp"></span></label>
      <label class="rpSched">Sprache<select name="lang"><option value="">wie Benachrichtigung</option>${Object.entries(LANGS).map(([k, n]) =>
        `<option value="${esc(k)}"${k === r.lang ? " selected" : ""} translate="no">${esc(n)}</option>`).join("")}</select></label>
      <div class="full rpSched"><span>An Kanäle</span> <span class="help">(keiner gewählt = alle aktiven)</span><br>${chans}
        <p class="help">E-Mail, Telegram, ntfy, Pushover und Discord bekommen PDF/CSV als Anhang, andere Kanäle nur die Zusammenfassung.</p></div>
      <label class="inline full"><input type="checkbox" name="enabled"${r.enabled ? " checked" : ""}> Bericht aktiv</label>
      <div class="full row"><button type="button" class="rpPreview">Vorschau PDF (letzter Zeitraum)</button></div>`,
      async form => {
        const b = formBody(form, r.id);
        if (!b.items.length) throw new Error(DCI18N.t("Mindestens eine Variable wählen"));
        await api("/api/reports", {method: "POST", body: b});
        loadReports();
      },
      form => {
        const upd = () => {
          const k = form.elements.kind.value, n = $$("input[name=item]:checked", form).length;
          $(".rpRowsHelp", form).textContent = DCI18N.t("Zeilen") + ": " + DCI18N.t(ROWS[k]);
          $(".rpWhenHelp", form).textContent = DCI18N.t(WHEN[k]) + ", " + DCI18N.t("für den abgelaufenen Zeitraum");
          $(".rpCount", form).textContent = `${n} / ${R.max_items}`;
          $$(".rpSched", form).forEach(x => x.classList.toggle("hidden", !form.elements.send.checked));
        };
        form.onchange = upd; upd();
        $(".rpFilter", form).oninput = e => {
          const words = e.target.value.toLowerCase().split(/\s+/).filter(Boolean);
          $$(".rpGroup", form).forEach(g => {
            let any = false;
            $$("label", g).forEach(l => {
              const t = g.dataset.path + " " + l.textContent.toLowerCase(), hit = words.every(w => t.includes(w));
              l.classList.toggle("hidden", !hit); any ||= hit;
            });
            g.classList.toggle("hidden", !any);
          });
          $$(".rpDir", form).forEach(d => {   // beim Suchen Ordner mit Treffern öffnen, danach wie vorher, mit Auswahl offen
            d.dataset.was ??= d.open ? "1" : "";
            d.classList.toggle("hidden", !$(".rpGroup:not(.hidden)", d));
            d.open = !!(words.length || d.dataset.was || $("input:checked", d));
            if (!words.length) delete d.dataset.was;
          });
        };
        $(".rpPreview", form).onclick = async () => {
          const b = formBody(form, r.id);
          if (!b.items.length) { $("#dlgErr").textContent = DCI18N.t("Mindestens eine Variable wählen"); return; }
          $("#dlgErr").textContent = "";
          const old = $("#rpWhich").value; $("#rpWhich").value = "last";
          await download({report: b}, "pdf"); $("#rpWhich").value = old;
          $("#dlgErr").textContent = $("#rpResult").textContent;
        };
      });
  }

  $("#newReport").onclick = () => editReport();
  $("#rpWhich").onchange = () => $("#rpDate").classList.toggle("hidden", $("#rpWhich").value !== "date");
})();
