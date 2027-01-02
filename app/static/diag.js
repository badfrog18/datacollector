// Verbindungstest (Stufen-Anzeige) und Diagnose-Seite.
"use strict";
(function () {
  const ICON = {ok: "✓", warn: "!", fail: "✗", skip: "–"};
  const loc = () => (window.DCI18N ? DCI18N.locale() : undefined);
  const time = ts => ts ? new Date(ts * 1000).toLocaleTimeString(loc()) : "–";
  const dateTime = ts => ts ? new Date(ts * 1000).toLocaleString(loc()) : "–";
  function dur(s) {
    if (s == null) return "–";
    s = Math.max(0, Math.round(s));
    const d = Math.floor(s / 86400), h = Math.floor(s % 86400 / 3600), m = Math.floor(s % 3600 / 60);
    return d ? `${d} d ${h} h` : h ? `${h} h ${m} min` : m ? `${m} min ${s % 60} s` : `${s} s`;
  }
  const num = (x, d = 0) => x == null ? "–" : Number(x).toLocaleString(loc(), {maximumFractionDigits: d});

  // ---------- Ergebnis eines Verbindungstests ----------
  // Ergebnis Stufe für Stufe (z. B. Netzwerk, Anmeldung, Lesen), damit klar ist, wo es hängt.
  function render(r, variables) {
    if (!r) return "";
    if (r.error && !r.steps) return `<p class="error">${esc("Test fehlgeschlagen: " + r.error)}</p>`;
    const failed = r.steps.find(s => s.status === "fail");
    const head = r.ok ? (r.steps.some(s => s.status === "warn") ? ["warn", "Verbindung OK, mit Hinweisen"] : ["ok", "Verbindung OK"])
      : ["err", failed ? `Fehler bei: ${failed.title}` : "Verbindung fehlgeschlagen"];
    let html = `<div class="dtest"><div class="row"><span class="badge ${head[0]}">${esc(head[1])}</span>`;
    if (r.ip) html += `<span class="muted"><span>Ziel</span>: <span class="notr">${esc(r.ip)}${r.endpoint && r.endpoint.port ? ":" + esc(r.endpoint.port) : ""}${r.endpoint && r.endpoint.transport === "udp" ? " (UDP)" : ""}</span></span>`;
    if (r.source_ip) html += `<span class="muted"><span>Eigene Absender-IP</span>: <span class="notr">${esc(r.source_ip)}</span></span>`;
    html += `</div><ol class="dsteps">`;
    for (const s of r.steps) {
      html += `<li class="ds-${s.status}"><span class="dicon">${ICON[s.status] || "?"}</span><div><b>${esc(s.title)}</b>` +
        (s.ms != null ? ` <span class="muted notr">${num(s.ms, 1)} ms</span>` : "") +
        (s.detail ? `<div class="ddetail">${esc(s.detail)}</div>` : "") +
        (s.hint ? `<div class="dhint">${esc(s.hint)}</div>` : "") +
        (s.hint2 ? `<div class="dhint">${esc(s.hint2)}</div>` : "") + `</div></li>`;
    }
    html += `</ol>`;
    const info = Object.entries(r.info || {});
    if (info.length) html += `<div class="help notr">${info.map(([k, v]) => `${esc(k)}: ${esc(v)}`).join(" · ")}</div>`;
    const vals = (variables || []).filter(v => v.enabled && r.values && r.values[v.id]);
    if (vals.length) {
      html += `<table class="dvals"><tr><th>Variable</th><th>Wert</th></tr>` + vals.map(v => {
        const x = r.values[v.id];
        return `<tr><td translate="no">${esc(v.name)}</td><td>${x.error ? `<span class="verr">${esc(x.error)}</span>` : `<span class="notr">${esc(JSON.stringify(x.value))}${typeof x.value === "number" && v.unit ? " " + esc(v.unit) : ""}</span>`}</td></tr>`;
      }).join("") + `</table>`;
    }
    return html + `</div>`;
  }

  // Test starten und das Ergebnis in „out“ anzeigen.
  async function run(url, body, out, variables) {
    out.innerHTML = `<p class="muted">Teste Verbindung …</p>`;
    let r;
    try { r = await api(url, {method: "POST", body}); } catch (e) { r = {error: e.message}; }
    out.innerHTML = render(r, variables);
    return r;
  }

  // ---------- Diagnose-Seite ----------
  let timer = null, busy = false;
  const visible = () => !$("#view-diag").classList.contains("hidden") && !document.hidden;

  function stateCell(c) {
    if (!c.running) return `<span class="badge">gestoppt</span>`;
    if (c.state === "fehler") return `<span class="badge err">Fehler</span>`;
    if (c.state === "verbunden" && !c.error) return `<span class="badge ok">verbunden</span>`;
    if (c.state === "verbunden") return `<span class="badge warn">Warnung</span>`;
    return `<span class="badge warn">${esc(c.state)}</span>`;
  }

  // Tabelle der Verbindungen. Gelb, wenn das Lesen über 80 % des Abfrageintervalls braucht.
  // Zugeklappte Ordner der Tabelle, im Browser gemerkt, unabhängig von der Liste unter Verbindungen.
  let closed;
  try { closed = new Set(JSON.parse(localStorage.getItem("dc.diagClosed") || "[]")); } catch (e) { closed = new Set(); }
  function connRows(list) {
    const row = (c, depth) => {
      const slow = c.running && c.read_ms_avg != null && c.interval_s && c.read_ms_avg > c.interval_s * 800;
      return `<tr data-cid="${c.id}"><td translate="no"${pad(depth)}>${esc(c.name)}</td><td>${stateCell(c)}</td>` +
        `<td class="num${slow ? " dwarn" : ""}"${slow ? ` title="${esc("Lesedauer nahe am Abfrageintervall: Intervall erhöhen oder weniger Variablen lesen")}"` : ""}>` +
        `<span class="notr">${num(c.read_ms, 1)} / ${num(c.read_ms_avg, 1)} / ${num(c.read_ms_max, 1)}</span></td>` +
        `<td class="num notr">${num(c.interval_s, 1)} s</td><td class="num notr">${num(c.cycles)}</td>` +
        `<td class="notr">${time(c.last_read)}</td><td class="notr">${c.connected_since ? dur(Date.now() / 1000 - c.connected_since) : "–"}</td>` +
        `<td class="num notr">${num(c.reconnects)}</td>` +
        `<td class="num${c.vars_err ? " derr" : ""}"><span class="notr">${num(c.vars_err)} / ${num(c.vars)}</span></td>` +
        `<td><button class="dTest" data-cid="${c.id}">Verbindung testen</button></td></tr>` +
        (c.running && c.error ? `<tr class="dsub"><td></td><td colspan="9" class="${c.state === "fehler" ? "verr" : "dwarn"}">${esc(c.error)}</td></tr>` : "");
    };
    const pad = d => d ? ` style="padding-left:${8 + d * 16}px"` : "";
    // Fehler und Warnungen auch am Ordner, damit sie zugeklappt sichtbar bleiben
    const dir = (n, depth) => {
      const key = JSON.stringify(n.path), open = !closed.has(key), cnt = k => n.all.filter(c => stateCell(c).includes(`badge ${k}"`)).length;
      const err = cnt("err"), warn = cnt("warn");
      return `<tr class="dfold"><td colspan="10"${pad(depth)}><button type="button" data-folder="${esc(key)}" aria-expanded="${open}"><span class="arrow">${open ? "▾" : "▸"}</span> <span translate="no">${esc(n.path.at(-1))}</span> <small class="muted">${n.all.length}</small></button>`
        + `${err ? ` <span class="badge err" title="Fehler">${err}</span>` : ""}${warn ? ` <span class="badge warn" title="Warnung">${warn}</span>` : ""}</td></tr>` + (open ? level(n, depth + 1) : "");
    };
    const level = (n, depth) => n.dirs.map(d => dir(d, depth)).join("") + n.items.map(c => row(c, depth)).join("");
    return level(folderTree(list), 0) || `<tr><td colspan="10" class="muted">Noch keine Verbindungen</td></tr>`;
  }

  // ---------- Auslastung einer Datenbank (auch im Reiter Datenbanken) ----------
  const LIMIT = {max_size: "Eingestellte Höchstgröße. Wird sie erreicht, löscht der Collector die ältesten Werte.",
    disk: "Grenze ist der freie Speicher auf dem Datenträger abzüglich Reserve. Wird sie erreicht, löscht der Collector die ältesten Werte.",
    edition: "Grenze der SQL Server Express Edition je Datenbank. Ist sie erreicht, nimmt der Server keine Werte mehr an.",
    files: "In SQL Server eingestellte Höchstgröße der Datenbankdateien. Ist sie erreicht, nimmt der Server keine Werte mehr an."};
  // Größe in MB, ab 1000 MB in GB.
  function size(b) {
    const a = Math.abs(b);
    return a >= 1e3 * 1048576 ? `${num(b / 1073741824, 1)} GB` : `${num(b / 1048576, a < 10485760 ? 1 : 0)} MB`;
  }
  function span(d) {
    return d < 1 ? "Voll in weniger als 1 Tag" : d < 90 ? `Voll in ca. ${num(d)} Tagen` : d < 730 ? `Voll in ca. ${num(d / 30.4)} Monaten` : `Voll in ca. ${num(d / 365)} Jahren`;
  }
  // Belegter Speicher einer Datenbank mit Wachstum und geschätzter Restzeit; auch vom Reiter „Datenbanken“
  // genutzt.
  function usageCell(u) {
    if (!u) return "–";
    if (u.size_bytes == null) return `<span class="help">${esc(u.error || "Noch nicht gemessen")}</span>`;
    const p = u.size_pct;
    let h = p == null ? "" : `<div class="pbar${p >= 90 ? " full" : ""}" title="${esc(LIMIT[u.limit_kind] || "")}"><i style="width:${p}%"></i></div>`;
    h += `<span class="help"><span class="notr">${size(u.size_bytes)}${u.limit_bytes ? ` / ${size(u.limit_bytes)} · ${num(p, 1)} %` : ""}</span>`;
    if (u.growth_bytes_day != null) h += `<br><span>${esc(`${u.growth_bytes_day > 0 ? "+" : ""}${size(u.growth_bytes_day)} pro Tag`)}</span>`;
    if (u.full_in_days != null) h += `<br><span${u.full_in_days < 14 ? ' class="dwarn"' : ""}>${esc(span(u.full_in_days))}</span>`;
    if (u.error) h += `<br><span title="${esc(u.error)}">${esc(`Stand ${dateTime(u.measured_at)}`)}</span>`;
    return h + `</span>`;
  }

  // Tabelle der Datenbanken. Gelb, wenn weniger geschrieben wird als ankommt und der Puffer deshalb wächst.
  function targetRows(list) {
    return list.map(t => {
      const st = !t.enabled ? ["", "inaktiv"] : t.ok === true ? ["ok", "OK"] : t.ok === false ? ["err", "Fehler"] : ["warn", "wartet"];
      const pct = Math.min(100, t.buffer_pct || 0);
      const growing = t.enabled && t.rate_in_min > 0 && t.rate_out_min < t.rate_in_min * 0.9 && t.buffered > 0;
      return `<tr><td translate="no">${esc(t.name)}</td><td><span class="badge ${st[0]}">${st[1]}</span></td><td>${usageCell(t.usage)}</td>` +
        `<td class="num notr${t.busy_pct >= 80 ? " dwarn" : ""}">${num(t.busy_pct, 1)} %</td>` +
        `<td class="num notr">${num(t.write_ms, 1)} / ${num(t.write_ms_avg, 1)} / ${num(t.write_ms_max, 1)}</td>` +
        `<td class="num notr">${num(t.rate_out_min, 1)}</td><td class="num notr${growing ? " dwarn" : ""}">${num(t.rate_in_min, 1)}</td>` +
        `<td class="num notr">${num(t.buffered)}</td>` +
        `<td><div class="pbar${pct >= 80 ? " full" : ""}"><i style="width:${pct}%"></i></div><span class="help notr">${num(t.buffer_mb, 1)} / ${num(t.buffer_max_mb)} MB · ${num(pct, 1)} %</span></td>` +
        `<td class="num notr">${num(t.dropped)}</td><td class="notr">${time(t.last_write)}</td></tr>` +
        (t.last_error ? `<tr class="dsub"><td></td><td colspan="10" class="verr">${esc(t.last_error)}</td></tr>` : "");
    }).join("") || `<tr><td colspan="11" class="muted">Noch keine Datenbank</td></tr>`;
  }

  // ---------- Log der Fehler und Warnungen ----------
  const LEVEL = {error: ["Fehler", "derr"], warn: ["Warnung", "dwarn"], info: ["Info", ""]};
  const LOG_STEP = 100, LOG_MAX = 1000;
  let logLimit = LOG_STEP, logSeq = 0, srcKey = "";

  function logRows(items) {
    return items.map(e => {
      const [lvl, cls] = LEVEL[e.level] || [e.level, ""];
      const prog = e.kind === "programm";
      const end = e.ended == null ? `<span class="badge ${e.level === "error" ? "err" : "warn"}">besteht</span>` : `<span class="notr">${dateTime(e.ended)}</span>`;
      return `<tr><td class="notr">${dateTime(e.ts)}</td><td>${end}</td><td class="${cls}">${esc(lvl)}</td>` +
        `<td>${prog ? `<span title="${esc(e.source)}">Programm</span>` : `<span translate="no">${esc(e.source)}</span>`}</td>` +
        `<td translate="no">${esc(e.variable)}</td><td class="num notr">${num(e.count)}</td>` +
        `<td class="${prog ? "notr" : ""}">${esc(e.msg)}</td></tr>`;
    }).join("") || `<tr><td colspan="7" class="muted">Keine Einträge</td></tr>`;
  }

  // Auswahl der Quelle füllen, nur wenn sich die Namen geändert haben (sonst klappt die offene Liste zu).
  function logSources(d) {
    const key = JSON.stringify([d.connections, d.targets].map(l => l.map(x => [x.id, x.name, x.folder])));
    if (key === srcKey) return;
    srcKey = key;
    const sel = $("#dLogForm").elements.src, old = sel.value;
    const group = (label, kind, list) => list.length ? `<optgroup label="${label}">` +
      list.map(x => `<option value="${kind}:${x.id}" translate="no">${esc(x.name)}</option>`).join("") + `</optgroup>` : "";
    // Eine Auswahlliste kann nicht verschachteln: je Ordner eine Gruppe mit dem ganzen Pfad, in Baumreihenfolge
    const dirGroups = list => {
      const by = new Map();
      for (const c of treeOrder(folderTree(list))) { const k = (c.folder || []).join(" › "); by.set(k, [...(by.get(k) || []), c]); }
      return [...by].map(([k, l]) => group(k ? esc(k) : "Verbindungen", "verbindung", l)).join("");
    };
    sel.innerHTML = `<option value="">Alle Quellen</option><option value="programm">Programm</option>` +
      dirGroups(d.connections) + group("Datenbanken", "datenbank", d.targets);
    sel.value = old;
    if (sel.selectedIndex < 0) sel.value = "";
  }

  // Gewählter Filter als Abfrage, für die Tabelle und den Export gleich.
  function logFilter() {
    const f = $("#dLogForm").elements, [kind, id] = f.src.value.split(":");
    const p = new URLSearchParams({kind, level: f.level.value, q: f.q.value.trim(), active: f.active.checked});
    if (id) p.set("source_id", id);
    return p;
  }

  async function loadLog() {
    const seq = ++logSeq, p = logFilter();
    p.set("limit", logLimit);
    const r = await api("/api/log?" + p);
    if (seq !== logSeq) return;   // inzwischen wurde der Filter geändert
    $("#dLog").innerHTML = logRows(r.entries);
    $("#dLogCount").textContent = `${num(r.entries.length)} / ${num(r.total)}`;
    $("#dLogMore").classList.toggle("hidden", r.entries.length >= r.total || logLimit >= LOG_MAX);
  }

  const logForm = $("#dLogForm");
  if (logForm) {
    let wait = null;
    const changed = delay => { clearTimeout(wait); wait = setTimeout(() => { logLimit = LOG_STEP; loadLog().catch(() => {}); }, delay); };
    logForm.onsubmit = e => { e.preventDefault(); changed(0); };
    logForm.onchange = () => changed(0);
    logForm.elements.q.oninput = () => changed(300);
    exportLink($("#dLogXml"), "/api/log/export", "xml", logFilter);
    exportLink($("#dLogTxt"), "/api/log/export", "txt", logFilter);
    $("#dLogMore").onclick = () => { logLimit = Math.min(LOG_MAX, logLimit + LOG_STEP); loadLog().catch(() => {}); };
  }

  // Aufbewahrung beider Logs, nur Admin.
  async function loadLogKeep() {
    const f = $("#logKeepForm"), admin = typeof ME !== "undefined" && ME && ME.role === "admin";
    $("#logKeepCard").classList.toggle("hidden", !admin);
    if (!admin) return;
    let cur = await api("/api/log/settings");
    const show = () => { for (const k of Object.keys(cur)) f.elements[k].value = cur[k]; };
    show();
    f.onsubmit = async e => {
      e.preventDefault();
      const body = {};
      for (const k of Object.keys(cur)) body[k] = Number(f.elements[k].value);
      const days = x => x || Infinity;   // 0 = unbegrenzt
      const less = body.max_entries < cur.max_entries || body.audit_max < cur.audit_max ||
        days(body.days) < days(cur.days) || days(body.audit_days) < days(cur.audit_days);
      if (less && !confirm(DCI18N.t("Kürzere Aufbewahrung: Ältere Einträge werden sofort endgültig gelöscht. Fortfahren?"))) return;
      try {
        cur = await api("/api/log/settings", {method: "PUT", body});
        show();
        $(".result", f).textContent = "Gespeichert.";
        loadLog().catch(() => {});
      } catch (err) { $(".result", f).textContent = "Fehler: " + err.message; }
    };
  }

  async function refresh() {
    if (busy) return;
    busy = true;
    try {
      const d = await api("/api/diagnostics");
      const s = d.system;
      $("#dSys").innerHTML = [["Version", s.version], ["Laufzeit", dur(s.uptime_s)], ["Umgebung", s.runtime], ["System", s.platform],
        ["Python", s.python], ["Threads", s.threads],
        ["Freier Speicher (Datenordner)", s.disk_free_mb != null ? `${num(s.disk_free_mb / 1024, 1)} / ${num(s.disk_total_mb / 1024, 1)} GB` : "–"]]
        .map(([k, v]) => `<div><span class="lbl">${esc(k)}</span><b class="notr">${esc(v)}</b></div>`).join("");
      const drawConns = () => { $("#dConns").innerHTML = connRows(d.connections); };
      drawConns();
      $("#dTargets").innerHTML = targetRows(d.targets);
      logSources(d);
      await loadLog();
      $("#dUpdated").textContent = time(Date.now() / 1000);
      $("#dConns").onclick = async e => {
        const fold = e.target.closest("button[data-folder]"), b = e.target.closest(".dTest");
        if (fold) {
          const k = fold.dataset.folder;
          closed.has(k) ? closed.delete(k) : closed.add(k);
          try { localStorage.setItem("dc.diagClosed", JSON.stringify([...closed])); } catch (x) { /* kein Speicher */ }
          drawConns();
          $$("#dConns button[data-folder]").find(x => x.dataset.folder === k)?.focus();
        }
        if (!b) return;
        const cid = +b.dataset.cid, c = (typeof CONNS !== "undefined" ? CONNS : []).find(x => x.id === cid) || d.connections.find(x => x.id === cid);
        $("#dTestTitle").textContent = c ? c.name : "";
        $("#dTestCard").classList.remove("hidden");
        b.disabled = true;
        await run(`/api/connections/${cid}/diagnose`, undefined, $("#dTestOut"), c && c.variables);
        b.disabled = false;
        $("#dTestCard").scrollIntoView({behavior: "smooth", block: "nearest"});
      };
    } catch (e) {
      $("#dUpdated").textContent = e.message;
    } finally { busy = false; }
  }

  // Alle 5 s auffrischen, aber nur solange der Reiter sichtbar ist.
  function loadDiag() {
    refresh();
    loadLogKeep().catch(() => {});
    if (!timer) timer = setInterval(() => { if (visible()) refresh(); }, 5000);
  }

  window.DCDiag = {render, run, usageCell};
  window.loadDiag = loadDiag;
  const r = $("#dReload"); if (r) r.onclick = refresh;
})();

// ---------- Überwachung (Health-Check / Prometheus), nur Admin ----------
(function () {
  const card = $("#monCard");
  if (!card) return;
  function show(m) {
    const f = $("#monForm");
    f.elements.access.value = m.access;
    $("#monTokState").textContent = m.token_set ? `${DCI18N.t("gesetzt")} (…${m.token_hint})` : DCI18N.t("kein Token");
    if (m.env_token) $("#monTokState").textContent += " · MONITORING_TOKEN";
    $("#monDel").disabled = !m.token_set;
    const o = location.origin;
    $("#monUrls").textContent =
      `${o}/health\n${o}/health?details=1\n${o}/metrics\n\n` +
      `# Prometheus\n- job_name: datacollector\n  metrics_path: /metrics\n  scheme: ${location.protocol.replace(":", "")}\n` +
      `  authorization:\n    credentials: <Token>\n  static_configs:\n    - targets: ["${location.host}"]\n\n` +
      `# Uptime Kuma: HTTP(s), URL ${o}/health, Header {"Authorization": "Bearer <Token>"}`;
  }
  async function load() {
    if (typeof ME === "undefined" || !ME || ME.role !== "admin") { card.classList.add("hidden"); return; }
    card.classList.remove("hidden");
    show(await api("/api/monitoring"));
  }
  $("#monForm").onsubmit = async e => {
    e.preventDefault();
    show(await api("/api/monitoring", {method: "PUT", body: {access: e.target.elements.access.value}}));
  };
  $("#monNew").onclick = async () => {
    if ($("#monDel").disabled === false && !confirm("Neues Token erzeugen? Das bisherige gilt dann nicht mehr.")) return;
    const r = await api("/api/monitoring/token", {method: "POST"});
    show(r);
    $("#monToken").value = r.token;
    $("#monOut").classList.remove("hidden");
    $("#monToken").select();
  };
  $("#monDel").onclick = async () => {
    if (!confirm("Token löschen? Prometheus und Uptime Kuma erhalten dann keine Details mehr.")) return;
    show(await api("/api/monitoring/token", {method: "DELETE"}));
    $("#monOut").classList.add("hidden");
  };
  const prev = window.loadDiag;
  window.loadDiag = () => { prev(); load().catch(() => {}); };
})();
