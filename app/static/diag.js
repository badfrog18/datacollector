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

  function connRows(list) {
    return list.map(c => {
      const slow = c.running && c.read_ms_avg != null && c.interval_s && c.read_ms_avg > c.interval_s * 800;
      return `<tr data-cid="${c.id}"><td translate="no">${esc(c.name)}</td><td>${stateCell(c)}</td>` +
        `<td class="num${slow ? " dwarn" : ""}"${slow ? ` title="${esc("Lesedauer nahe am Abfrageintervall: Intervall erhöhen oder weniger Variablen lesen")}"` : ""}>` +
        `<span class="notr">${num(c.read_ms, 1)} / ${num(c.read_ms_avg, 1)} / ${num(c.read_ms_max, 1)}</span></td>` +
        `<td class="num notr">${num(c.interval_s, 1)} s</td><td class="num notr">${num(c.cycles)}</td>` +
        `<td class="notr">${time(c.last_read)}</td><td class="notr">${c.connected_since ? dur(Date.now() / 1000 - c.connected_since) : "–"}</td>` +
        `<td class="num notr">${num(c.reconnects)}</td>` +
        `<td class="num${c.vars_err ? " derr" : ""}"><span class="notr">${num(c.vars_err)} / ${num(c.vars)}</span></td>` +
        `<td><button class="dTest" data-cid="${c.id}">Verbindung testen</button></td></tr>` +
        (c.running && c.error ? `<tr class="dsub"><td></td><td colspan="9" class="${c.state === "fehler" ? "verr" : "dwarn"}">${esc(c.error)}</td></tr>` : "");
    }).join("") || `<tr><td colspan="10" class="muted">Noch keine Verbindungen</td></tr>`;
  }

  function targetRows(list) {
    return list.map(t => {
      const st = !t.enabled ? ["", "inaktiv"] : t.ok === true ? ["ok", "OK"] : t.ok === false ? ["err", "Fehler"] : ["warn", "wartet"];
      const pct = Math.min(100, t.buffer_pct || 0);
      const growing = t.enabled && t.rate_in_min > 0 && t.rate_out_min < t.rate_in_min * 0.9 && t.buffered > 0;
      return `<tr><td translate="no">${esc(t.name)}</td><td><span class="badge ${st[0]}">${st[1]}</span></td>` +
        `<td class="num notr">${num(t.rate_out_min, 1)}</td><td class="num notr${growing ? " dwarn" : ""}">${num(t.rate_in_min, 1)}</td>` +
        `<td class="num notr">${num(t.buffered)}</td>` +
        `<td><div class="pbar${pct >= 80 ? " full" : ""}"><i style="width:${pct}%"></i></div><span class="help notr">${num(t.buffer_mb, 1)} / ${num(t.buffer_max_mb)} MB · ${num(pct, 1)} %</span></td>` +
        `<td class="num notr">${num(t.dropped)}</td><td class="notr">${time(t.last_write)}</td></tr>` +
        (t.last_error ? `<tr class="dsub"><td></td><td colspan="7" class="verr">${esc(t.last_error)}</td></tr>` : "");
    }).join("") || `<tr><td colspan="8" class="muted">Noch keine Datenbank</td></tr>`;
  }

  function errorRows(d) {
    const all = [];
    d.connections.forEach(c => c.errors.forEach(e => all.push({...e, src: c.name, kind: "Verbindung"})));
    d.targets.forEach(t => (t.errors || []).forEach(e => all.push({...e, src: t.name, kind: "Datenbank"})));
    all.sort((a, b) => b.last - a.last);
    return all.slice(0, 50).map(e => `<tr><td class="notr">${dateTime(e.last)}</td><td><span>${esc(e.kind)}</span> <span translate="no">${esc(e.src)}</span></td>` +
      `<td class="num notr">${e.count > 1 ? e.count + "×" : ""}</td><td class="${e.level === "warn" ? "dwarn" : "verr"}">${esc(e.msg)}</td></tr>`).join("")
      || `<tr><td colspan="4" class="muted">Keine Fehler seit dem Start</td></tr>`;
  }

  function logRows(items) {
    return items.slice().reverse().map(l => `<tr><td class="notr">${dateTime(l.ts)}</td><td class="notr ${l.level === "WARNING" ? "dwarn" : "verr"}">${esc(l.level)}</td>` +
      `<td class="notr">${esc(l.name)}</td><td class="notr">${esc(l.msg)}</td></tr>`).join("")
      || `<tr><td colspan="4" class="muted">Keine Warnungen seit dem Start</td></tr>`;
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
      $("#dConns").innerHTML = connRows(d.connections);
      $("#dTargets").innerHTML = targetRows(d.targets);
      $("#dErrors").innerHTML = errorRows(d);
      $("#dLog").innerHTML = logRows(d.log);
      $("#dUpdated").textContent = time(Date.now() / 1000);
      $$("#dConns .dTest").forEach(b => b.onclick = async () => {
        const cid = +b.dataset.cid, c = (typeof CONNS !== "undefined" ? CONNS : []).find(x => x.id === cid) || d.connections.find(x => x.id === cid);
        $("#dTestTitle").textContent = c ? c.name : "";
        $("#dTestCard").classList.remove("hidden");
        b.disabled = true;
        await run(`/api/connections/${cid}/diagnose`, undefined, $("#dTestOut"), c && c.variables);
        b.disabled = false;
        $("#dTestCard").scrollIntoView({behavior: "smooth", block: "nearest"});
      });
    } catch (e) {
      $("#dUpdated").textContent = e.message;
    } finally { busy = false; }
  }

  function loadDiag() {
    refresh();
    if (!timer) timer = setInterval(() => { if (visible()) refresh(); }, 5000);
  }

  window.DCDiag = {render, run};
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
