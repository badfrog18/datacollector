"use strict";
// Dashboard: frei anordenbare Kacheln (Wert, Anzeige, Verlaufslinie, Statuslampe, Füllstand, Verbrauchsbalken,
// Heatmap, mehrere Kurven, Zustands-Zeitleiste, Energiefluss, Anlagenbild, offene Alarme). Betrachter sehen
// freigegebene Dashboards, Admin und Bearbeiter können sie anlegen und ändern.
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
const T = s => window.DCI18N ? DCI18N.t(s) : s;
const LIVE_MS = 5000, SPARK_MS = 60000;

// Wie in app.js: X-DC ist der CSRF-Schutz, 401 führt zur Anmeldung.
async function api(path, opts = {}) {
  const r = await fetch(path, {headers: {"Content-Type": "application/json", "X-DC": "1"}, ...opts,
    body: opts.body !== undefined ? JSON.stringify(opts.body) : undefined});
  if (r.status === 401) { location.href = "/login?next=" + encodeURIComponent(location.pathname + location.hash); throw new Error("Bitte anmelden"); }
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(typeof data.detail === "string" ? data.detail : r.statusText);
  return data;
}

let ME = null, CFG = {items: [], can_edit: false, targets: [], ranges: []}, CUR = null, EDIT = false;
let LIVE = {}, SPARK = {}, EXTRA = {}, SPARK_INFO = "", VARS = null, LT = null, ST = null, DRAG = null;

const KINDS = [["value", "Wert"], ["gauge", "Anzeige (Gauge)"], ["spark", "Verlaufslinie"], ["lamp", "Statuslampe"],
  ["level", "Füllstand"], ["bars", "Verbrauchsbalken"], ["heatmap", "Heatmap (Wochentag × Stunde)"], ["multi", "Mehrere Kurven"],
  ["timeline", "Zustands-Zeitleiste"], ["flow", "Energiefluss"], ["image", "Anlagenbild mit Werten"], ["alarms", "Offene Alarme"]];
const KIND_LBL = Object.fromEntries(KINDS);
const SINGLE = ["value", "gauge", "spark", "lamp", "level", "bars", "heatmap"];
const KIND_SIZE = {bars: [2, 2], heatmap: [3, 2], multi: [3, 2], timeline: [3, 2], flow: [2, 3], image: [3, 3], alarms: [2, 2]};
const MULTI = ["multi", "timeline", "flow", "image"], DBK = ["spark", "multi", "bars", "heatmap", "timeline"];
const RANGE_LBL = {900: "15 min", 3600: "1 h", 21600: "6 h", 43200: "12 h", 86400: "24 h", 172800: "2 Tage", 259200: "3 Tage",
  604800: "7 Tage", 2592000: "30 Tage"};
const PERIODS = [["stunde", "Stunde"], ["tag", "Tag"], ["woche", "Woche"], ["monat", "Monat"], ["jahr", "Jahr"]];
const BAR_DEFAULT = {stunde: 24, tag: 14, woche: 12, monat: 12, jahr: 5};
const ROLES = [["pv", "PV-Erzeugung"], ["grid", "Netz (+ Bezug, − Einspeisung)"], ["bat", "Batterie (+ Entladen, − Laden)"],
  ["home", "Hausverbrauch"], ["ev", "Wallbox / Auto"], ["soc", "Batterie-Ladestand (%)"]];
const ROLE_SHORT = {pv: "PV", grid: "Netz", bat: "Batterie", home: "Haus", ev: "Auto"};
const STATE_LBL = {error: "Fehler", stale: "veraltet", stopped: "Verbindung gestoppt", wait: "warte auf Wert",
  missing: "Variable nicht gefunden", disabled: "Variable deaktiviert"};

// ---------- Start ----------
async function init() {
  ME = await api("/api/me");
  $("#who").textContent = ME.auth_active ? (ME.user.display || ME.user.username) + " · " + T(ME.role_label) : "";
  DCI18N.ready.then(() => DCI18N.fromAccount(ME.lang));
  $("#toAdmin").classList.toggle("hidden", ME.role === "betrachter");
  $("#logoutBtn").classList.toggle("hidden", !ME.auth_active || ME.user.source === "fenster" || ME.app);
  await load();
  const want = location.hash.slice(1) || localStorage.getItem("dc.dash");
  select(CFG.items.find(d => d.id === want) || CFG.items[0] || null);
  if ("serviceWorker" in navigator && window.isSecureContext) navigator.serviceWorker.register("/sw.js").catch(() => {});
}

async function load() {
  CFG = await api("/api/dashboards");
  $("#dNew").classList.toggle("hidden", !CFG.can_edit);
  $("#dEdit").classList.toggle("hidden", !CFG.can_edit || !CFG.items.length);
}

function renderSelect() {
  $("#dSel").innerHTML = CFG.items.map(d => `<option value="${esc(d.id)}"${CUR && CUR.id === d.id ? " selected" : ""}>${esc(d.name)}${d.shared ? "" : " 🔒"}</option>`).join("");
  $("#dSel").classList.toggle("hidden", !CFG.items.length);
}
$("#dSel").onchange = e => select(CFG.items.find(d => d.id === e.target.value));

// Dashboard wechseln: alte Werte verwerfen, damit nichts vom vorherigen stehen bleibt.
function select(d) {
  CUR = d;
  LIVE = {}; SPARK = {}; EXTRA = {}; SPARK_INFO = "";
  renderSelect();
  $("#dEdit").classList.toggle("hidden", !CFG.can_edit || !d);
  if (!d) {
    setEdit(false);
    $("#dGrid").innerHTML = "";
    $("#dInfo").textContent = CFG.can_edit ? "Noch kein Dashboard angelegt. Mit „+ Dashboard“ beginnen."
      : "Für dich ist noch kein Dashboard freigegeben. Bitte beim Admin melden.";
    return;
  }
  history.replaceState(null, "", "#" + d.id);
  localStorage.setItem("dc.dash", d.id);
  document.title = d.name + " – Datencollector";
  render();
  pollLive(); pollSpark();
}

// ---------- Aktualisieren ----------
async function pollLive() {
  clearTimeout(LT);
  if (CUR && !document.hidden) {
    const id = CUR.id;
    try {
      const r = await api(`/api/dashboards/${id}/live`);
      if (CUR && CUR.id === id) { LIVE = r.tiles || {}; updateBodies(); setInfo(""); }
    } catch (e) { setInfo("Fehler: " + e.message); }
  }
  LT = setTimeout(pollLive, LIVE_MS);
}

// Verlaufsdaten aus der Datenbank, seltener als die Live-Werte. Nur abfragen, wenn die Seite sichtbar ist und eine
// Kachel sie braucht. CUR.id wird danach geprüft: Das Dashboard kann inzwischen gewechselt haben.
async function pollSpark() {
  clearTimeout(ST);
  if (CUR && !document.hidden && CUR.tiles.some(t => DBK.includes(t.kind))) {
    const id = CUR.id;
    try {
      const r = await api(`/api/dashboards/${id}/spark`, {method: "POST", body: {}});
      if (CUR && CUR.id === id) { SPARK = r.series || {}; EXTRA = r.extra || {}; SPARK_INFO = r.info || r.error || ""; updateBodies(); }
    } catch (e) { SPARK_INFO = e.message; }
  }
  ST = setTimeout(pollSpark, SPARK_MS);
}

document.addEventListener("visibilitychange", () => { if (!document.hidden) { pollLive(); pollSpark(); } });
function setInfo(msg) {
  const parts = [msg, EDIT ? "Kacheln mit der Maus verschieben oder mit ◀ ▶ umsortieren." : "", SPARK_INFO].filter(Boolean);
  $("#dInfo").innerHTML = parts.map(x => `<span>${esc(x)}</span>`).join(" · ");
}

// ---------- Darstellung ----------
// Spaltenzahl aus der Breite, mindestens 2 (Handy), höchstens 8.
function cols() {
  const w = $("#dGrid").clientWidth || window.innerWidth;
  return Math.max(2, Math.min(8, Math.floor(w / 170)));
}

// Kachelrahmen neu aufbauen; den Inhalt füllt danach updateBodies.
function render() {
  const g = $("#dGrid"), n = cols();
  g.style.setProperty("--cols", n);
  g.classList.toggle("editing", EDIT);
  if (!CUR.tiles.length) {
    g.innerHTML = `<p class="muted">${CFG.can_edit ? "Noch keine Kacheln. „Bearbeiten“ → „+ Kachel“." : "Dieses Dashboard ist noch leer."}</p>`;
    setInfo("");
    return;
  }
  g.innerHTML = CUR.tiles.map((t, i) => `<div class="tile k-${t.kind}" data-id="${esc(t.id)}" draggable="${EDIT}"
      style="grid-column:span ${Math.min(t.w, n)};grid-row:span ${t.h}">
    <div class="ttitle"${t.title || t.f ? ' translate="no"' : ""} title="${esc(tileVars(t))}">${esc(t.title || t.f || T(KIND_LBL[t.kind] || ""))}</div>
    <div class="tbody"></div>
    ${EDIT ? `<div class="tedit"><button type="button" data-a="left" title="Nach vorne"${i ? "" : " disabled"}>◀</button><button type="button" data-a="right" title="Nach hinten"${i < CUR.tiles.length - 1 ? "" : " disabled"}>▶</button><button type="button" data-a="edit" title="Kachel bearbeiten">✎</button><button type="button" data-a="del" title="Kachel entfernen">✕</button></div>` : ""}
  </div>`).join("");
  updateBodies();
  setInfo("");
}

// Nur die Inhalte der Kacheln erneuern, der Rahmen bleibt stehen.
function updateBodies() {
  if (!CUR) return;
  for (const t of CUR.tiles) {
    const el = $(`.tile[data-id="${t.id}"]`);
    if (!el) continue;
    const L = LIVE[t.id] || {};
    const warn = isWarn(t, L.value);
    el.classList.toggle("warn", warn);
    el.classList.toggle("bad", ["error", "missing"].includes(L.state));
    el.classList.toggle("dim", ["stale", "stopped", "disabled"].includes(L.state));
    const body = $(".tbody", el);
    const sz = {w: Math.max(40, body.clientWidth), h: Math.max(30, body.clientHeight)};
    let html;
    try { html = (RENDER[t.kind] || ((t, L) => big(t, L) + sub(L)))(t, L, warn, sz); }
    catch (e) { html = `<div class="tsub st-error">${esc(e.message)}</div>`; }
    if (body.dataset.h !== html) { body.innerHTML = html; body.dataset.h = html; }
  }
}

const num = v => typeof v === "number" && isFinite(v);
// Wert außerhalb der Warngrenzen der Kachel?
function isWarn(t, v) { return num(v) && ((t.lo != null && v < t.lo) || (t.hi != null && v > t.hi)); }

// Zahl für die Anzeige. Ohne feste Nachkommastellen (dec = -1) richten sie sich nach der Größe des Werts.
function fmt(t, v) {
  if (v == null) return "–";
  if (typeof v === "boolean") return T(v ? "Ein" : "Aus");
  if (!num(v)) return String(v);
  const a = Math.abs(v);
  const d = t.dec >= 0 ? t.dec : Number.isInteger(v) ? 0 : a >= 1000 ? 0 : a >= 100 ? 1 : a >= 1 ? 2 : 3;
  return v.toLocaleString(DCI18N.locale(), {minimumFractionDigits: t.dec >= 0 ? d : 0, maximumFractionDigits: d});
}

// Bausteine, die mehrere Kacheln verwenden: großer Wert (big), Zeile darunter mit Zeit oder Zustand (sub).
function big(t, L) {
  return `<div class="tval notr"><span class="num">${esc(fmt(t, L.value))}</span>${L.unit && L.value != null ? ` <span class="unit">${esc(L.unit)}</span>` : ""}</div>`;
}

function sub(L) {
  if (L.state && L.state !== "ok") return `<div class="tsub st-${esc(L.state)}">${esc(T(STATE_LBL[L.state] || L.state))}</div>`;
  if (!L.ts) return `<div class="tsub"></div>`;
  return `<div class="tsub notr">${esc(new Date(L.ts * 1000).toLocaleTimeString(DCI18N.locale()))}</div>`;
}

// Halbkreis-Anzeige: Der Anteil zwischen Min und Max wird zum Winkel von 180° bis 0°.
function gauge(t, L, warn) {
  const lo = t.min ?? 0, hi = t.max ?? 100, v = L.value;
  const p = num(v) ? Math.max(0, Math.min(1, (v - lo) / (hi - lo))) : 0;
  const R = 48, cx = 60, cy = 58, ang = Math.PI * (1 - p);
  const x = (cx + R * Math.cos(ang)).toFixed(2), y = (cy - R * Math.sin(ang)).toFixed(2);
  const mark = m => { if (m == null || m <= lo || m >= hi) return ""; const a = Math.PI * (1 - (m - lo) / (hi - lo));
    return `<line class="gmark" x1="${(cx + 40 * Math.cos(a)).toFixed(2)}" y1="${(cy - 40 * Math.sin(a)).toFixed(2)}" x2="${(cx + 56 * Math.cos(a)).toFixed(2)}" y2="${(cy - 56 * Math.sin(a)).toFixed(2)}"/>`; };
  return `<svg class="gauge${warn ? " gwarn" : ""}" viewBox="0 0 120 72" preserveAspectRatio="xMidYMid meet" aria-hidden="true">
      <path class="gbg" d="M${cx - R},${cy} A${R},${R} 0 0 1 ${cx + R},${cy}"/>
      ${num(v) && p > 0 ? `<path class="gval" d="M${cx - R},${cy} A${R},${R} 0 0 1 ${x},${y}"/>` : ""}
      ${mark(t.lo)}${mark(t.hi)}
      <text class="glbl" x="${cx - R}" y="70" text-anchor="middle">${esc(fmt({dec: -1}, lo))}</text>
      <text class="glbl" x="${cx + R}" y="70" text-anchor="middle">${esc(fmt({dec: -1}, hi))}</text>
    </svg>${big(t, L)}${sub(L)}`;
}

// Verlaufslinie. Fehlende Werte unterbrechen die Linie, damit ein Ausfall sichtbar bleibt.
function spark(t, L) {
  const pts = (SPARK[t.id] || []).filter(p => p[1] == null || num(p[1]));
  const end = Date.now(), start = end - t.range_s * 1000;
  const vals = pts.map(p => p[1]).filter(num);
  if (num(L.value)) vals.push(L.value);
  let lo = t.min ?? Math.min(...vals), hi = t.max ?? Math.max(...vals);
  if (!vals.length) { lo = 0; hi = 1; }
  if (hi === lo) { hi += 1; lo -= 1; }
  const X = ms => ((ms - start) / (end - start) * 200).toFixed(1), Y = v => (46 - (Math.max(lo, Math.min(hi, v)) - lo) / (hi - lo) * 42).toFixed(1);
  let d = "", pen = false;
  for (const [ms, v] of pts) {
    if (!num(v) || ms < start) { pen = false; continue; }
    d += (pen ? "L" : "M") + X(ms) + "," + Y(v);
    pen = true;
  }
  const zones = (t.hi != null ? `<rect class="szone" x="0" y="0" width="200" height="${Y(t.hi)}"/>` : "") +
    (t.lo != null ? `<rect class="szone" x="0" y="${Y(t.lo)}" width="200" height="${(48 - Y(t.lo)).toFixed(1)}"/>` : "");
  return `${big(t, L)}
    <svg class="spark" viewBox="0 0 200 48" preserveAspectRatio="none" aria-hidden="true">${zones}<path d="${d}"/></svg>
    <div class="tsub notr"><span>${esc(RANGE_LBL[t.range_s] || "")}</span>${vals.length ? `<span>${esc(fmt(t, Math.min(...vals)))} – ${esc(fmt(t, Math.max(...vals)))}</span>` : ""}</div>`;
}

const tileVars = t => (t.items || []).length ? t.items.map(x => x.c + " · " + x.f).join("\n") : t.c ? t.c + " · " + t.f : "";
const itemLbl = x => x.label || x.f;
const unitTxt = u => u ? " " + u : "";
const loading = E => E && E.error ? `<div class="tsub st-error">${esc(E.error)}</div>`
  : `<div class="tsub">${CUR && CUR.target ? "Lade Daten …" : "Keine Datenbank gewählt"}</div>`;
const clock = ms => new Date(ms).toLocaleTimeString(DCI18N.locale(), {hour: "2-digit", minute: "2-digit"});
function axisTime(ms, span) {   // kurze Zeitbeschriftung passend zum Zeitraum
  const d = new Date(ms);
  if (span <= 86400e3 * 1.01) return clock(ms);
  return d.toLocaleDateString(DCI18N.locale(), {day: "2-digit", month: "2-digit"}) + (span <= 3 * 86400e3 ? " " + clock(ms) : "");
}
// Dauer kurz, z. B. „2 d 3 h“ oder „1 h 05 min“.
function dur(s) {
  const h = Math.floor(s / 3600), m = Math.round(s % 3600 / 60);
  if (h >= 48) return Math.floor(h / 24) + " d " + h % 24 + " h";
  return h ? h + " h " + String(m).padStart(2, "0") + " min" : s < 60 && s > 0 ? Math.round(s) + " s" : m + " min";
}

// ---------- Statuslampe ----------
function isOn(t, v) {
  let on;
  if (typeof v === "boolean") on = v;
  else if (num(v)) on = v > (t.thr ?? 0.5);
  else if (typeof v === "string") on = ["1", "true", "on", "ein", "an", "ja"].includes(v.trim().toLowerCase());
  else return null;
  return t.inv ? !on : on;
}
// Statuslampe; ohne Wert neutral statt „aus“.
function lamp(t, L) {
  const on = isOn(t, L.value);
  const cls = on == null ? "none" : on ? t.mode : "off";
  const txt = on == null ? "–" : on ? t.on_lbl || T(t.mode === "fault" ? "Störung" : "Ein") : t.off_lbl || T(t.mode === "fault" ? "OK" : "Aus");
  return `<div class="lamp l-${cls}"><i></i><span class="notr">${esc(txt)}</span></div>${sub(L)}`;
}

// ---------- Füllstand ----------
function level(t, L, warn) {
  const lo = t.min ?? 0, hi = t.max ?? 100, v = L.value;
  const p = num(v) ? Math.max(0, Math.min(1, (v - lo) / (hi - lo))) : 0;
  const mark = m => m == null || m <= lo || m >= hi ? "" : `<line class="lmark" x1="2" x2="38" y1="${(96 - (m - lo) / (hi - lo) * 92).toFixed(1)}" y2="${(96 - (m - lo) / (hi - lo) * 92).toFixed(1)}"/>`;
  return `<div class="lvl${warn ? " lwarn" : ""}"><svg viewBox="0 0 40 100" preserveAspectRatio="xMidYMid meet" aria-hidden="true">
      <rect class="lbg" x="2" y="4" width="36" height="92" rx="6"/>
      <rect class="lfill" x="2" y="${(96 - p * 92).toFixed(1)}" width="36" height="${(p * 92).toFixed(1)}" rx="${p > 0.06 ? 6 : 0}"/>${mark(t.lo)}${mark(t.hi)}
    </svg><div>${big(t, L)}<div class="tsub notr"><span>${num(v) && !(lo === 0 && hi === 100 && L.unit === "%") ? Math.round(p * 100) + " %" : ""}</span></div>${sub(L)}</div></div>`;
}

// ---------- Verbrauchsbalken ----------
function barLbl(s, per) {
  const d = new Date(s * 1000), l = DCI18N.locale();
  if (per === "stunde") return String(d.getHours());
  if (per === "tag") return d.toLocaleDateString(l, {day: "numeric", month: "numeric"});
  if (per === "monat") return d.toLocaleDateString(l, {month: "short"});
  if (per === "jahr") return String(d.getFullYear());
  const x = new Date(d.getFullYear(), d.getMonth(), d.getDate() + 3), y = new Date(x.getFullYear(), 0, 4);   // ISO-Woche
  return T("KW") + " " + (1 + Math.round(((x - y) / 86400000 - 3 + (y.getDay() + 6) % 7) / 7));
}
function niceMax(v) {   // glatte Skala, damit die Achse nicht 7,38 zeigt
  if (!(v > 0)) return 1;
  const e = Math.pow(10, Math.floor(Math.log10(v))), m = v / e;
  return (m <= 1 ? 1 : m <= 1.5 ? 1.5 : m <= 2 ? 2 : m <= 3 ? 3 : m <= 4 ? 4 : m <= 5 ? 5 : m <= 6 ? 6 : m <= 8 ? 8 : 10) * e;
}
// Verbrauch je Zeitraum, auf Wunsch mit dem vorherigen Zeitraum dahinter.
function bars(t, L, warn, sz) {
  const E = EXTRA[t.id];
  if (!E || E.error || !E.bars) return loading(E);
  const cur = E.bars, prev = E.prev || [], all = [...cur, ...prev].map(b => b[2]).filter(num);
  const lo = t.min ?? Math.min(0, ...all), hi = t.max ?? (all.length ? Math.max(lo + 1e-9, niceMax(Math.max(...all))) : 1);
  const H = Math.max(36, sz.h - 40), W = sz.w, pl = W > 160 ? 36 : 0, pb = H > 60 ? 13 : 0, pw = W - pl, ph = H - pb - 4;
  const n = cur.length || 1, step = pw / n, bw = Math.max(1, step * (prev.length ? 0.55 : 0.72));
  const Y = v => 4 + ph - (Math.max(lo, Math.min(hi, v)) - lo) / (hi - lo || 1) * ph, y0 = Y(Math.max(lo, 0));
  const rect = (v, x, w, cls) => num(v) ? `<rect class="${cls}" x="${x.toFixed(1)}" y="${Math.min(Y(v), y0).toFixed(1)}" width="${w.toFixed(1)}" height="${Math.max(v ? 1 : 0, Math.abs(Y(v) - y0)).toFixed(1)}"/>` : "";
  const f1 = v => fmt(t, v) + unitTxt(E.unit);
  const every = Math.max(1, Math.ceil((t.period === "stunde" ? 20 : 36) / step));
  let g = "";
  cur.forEach((b, i) => {
    const x = pl + i * step, pv = prev[i];
    const tip = `${barLbl(b[0], t.period)}: ${num(b[2]) ? f1(b[2]) : "–"}` + (pv ? `\n${T("davor")}: ${num(pv[2]) ? f1(pv[2]) : "–"}` : "");
    g += `<g><title>${esc(tip)}</title><rect class="bhit" x="${x.toFixed(1)}" y="0" width="${step.toFixed(1)}" height="${H}"/>` +
      (pv ? rect(pv[2], x + step * 0.32, bw, "bprev") : "") + rect(b[2], x + step * (prev.length ? 0.1 : 0.14), bw, "bcur" + (t.hi != null && b[2] > t.hi ? " bwarn" : "")) +
      (pb && (cur.length - 1 - i) % every === 0 ? `<text class="axl" x="${(x + step / 2).toFixed(1)}" y="${H - 2}" text-anchor="middle">${esc(barLbl(b[0], t.period))}</text>` : "") + "</g>";
  });
  const grid = [hi, (hi + lo) / 2].map(v => `<line class="axg" x1="${pl}" x2="${W}" y1="${Y(v).toFixed(1)}" y2="${Y(v).toFixed(1)}"/>` +
    (pl ? `<text class="axl" x="${pl - 4}" y="${(Y(v) + 3).toFixed(1)}" text-anchor="end">${esc(fmt({dec: -1}, v))}</text>` : "")).join("");
  const vals = cur.map(b => b[2]).filter(num), last = cur.length ? cur[cur.length - 1][2] : null;
  const agg = E.mode === "meter" ? vals.reduce((a, b) => a + b, 0) : vals.length ? vals.reduce((a, b) => a + b, 0) / vals.length : null;
  return `<div class="tval tsmall notr"><span class="num">${esc(fmt(t, last))}</span> <span class="unit">${esc(E.unit || "")}</span></div>
    <svg class="chart" width="${W}" height="${H}" viewBox="0 0 ${W} ${H}" aria-hidden="true">${grid}${g}</svg>
    <div class="tsub notr"><span>${E.mode === "meter" ? "Σ" : "Ø"} ${esc(num(agg) ? f1(agg) : "–")}</span>${prev.length ? `<span class="prevkey">${esc(T("davor"))}</span>` : ""}</div>`;
}

// ---------- Heatmap ----------
function heatmap(t, L, warn, sz) {
  const E = EXTRA[t.id];
  if (!E || E.error || !E.m) return loading(E);
  const vals = E.m.flat().filter(num);
  const lo = t.min ?? Math.min(...vals, vals.length ? Infinity : 0), hi = t.max ?? Math.max(...vals, vals.length ? -Infinity : 1);
  const W = sz.w, H = Math.max(60, sz.h - 16), pl = 22, pb = 12, cw = (W - pl) / 24, ch = (H - pb) / 7;
  const day = d => new Date(2024, 0, 1 + d).toLocaleDateString(DCI18N.locale(), {weekday: "short"}).slice(0, 2);
  let g = "";
  E.m.forEach((row, d) => {
    g += `<text class="axl" x="0" y="${(d * ch + ch / 2 + 3).toFixed(1)}">${esc(day(d))}</text>`;
    row.forEach((v, h) => {
      const p = num(v) ? (hi > lo ? Math.max(0, Math.min(1, (v - lo) / (hi - lo))) : 0.5) : 0;
      g += `<rect class="${num(v) ? "hc" : "hn"}" x="${(pl + h * cw + .5).toFixed(1)}" y="${(d * ch + .5).toFixed(1)}" width="${Math.max(1, cw - 1).toFixed(1)}" height="${Math.max(1, ch - 1).toFixed(1)}" rx="1.5"${num(v) ? ` style="fill-opacity:${(0.07 + 0.93 * p).toFixed(3)}"` : ""}><title>${esc(day(d) + " " + h + "–" + (h + 1) + " " + T("Uhr") + ": " + (num(v) ? fmt(t, v) + unitTxt(E.unit) : "–"))}</title></rect>`;
    });
  });
  for (const h of [0, 6, 12, 18]) g += `<text class="axl" x="${(pl + h * cw).toFixed(1)}" y="${H - 1}">${h}</text>`;
  return `<svg class="chart" width="${W}" height="${H}" viewBox="0 0 ${W} ${H}" aria-hidden="true">${g}</svg>
    <div class="tsub notr"><span>${esc(T(E.mode === "meter" ? "Ø Verbrauch je Stunde" : "Ø Wert je Stunde"))}</span><span>${vals.length ? esc(fmt(t, lo) + " – " + fmt(t, hi) + unitTxt(E.unit)) : ""}</span></div>`;
}

// ---------- Mehrere Kurven ----------
function multi(t, L, warn, sz) {
  const live = L.items || [], end = Date.now(), span = t.range_s * 1000, start = end - span;
  const ser = t.items.map((x, i) => (SPARK[t.id + ":" + i] || []).filter(p => p[0] >= start));
  const vals = ser.flat().map(p => p[1]).filter(num);
  let lo = t.min ?? (vals.length ? Math.min(...vals) : 0), hi = t.max ?? (vals.length ? Math.max(...vals) : 1);
  if (hi <= lo) { hi = lo + 1; }
  if (t.min == null && t.max == null) { const m = (hi - lo) * 0.05; lo -= m; hi += m; }
  const rows = Math.ceil(t.items.length / Math.max(1, Math.floor(sz.w / 130)));
  const W = sz.w, H = Math.max(40, sz.h - 4 - rows * 17), pl = W > 160 ? 36 : 0, pb = H > 60 ? 13 : 0, ph = H - pb - 4;
  const X = ms => pl + (ms - start) / span * (W - pl), Y = v => 4 + ph - (Math.max(lo, Math.min(hi, v)) - lo) / (hi - lo) * ph;
  const paths = ser.map((s, i) => {
    let d = "", pen = false, last = null;
    for (const [ms, v] of s) {
      if (!num(v)) { pen = false; continue; }
      d += (pen ? "L" : "M") + X(ms).toFixed(1) + "," + Y(v).toFixed(1);
      pen = true; last = ms;
    }
    const lv = (live[i] || {}).value;
    if (pen && num(lv) && end - last < Math.max(180e3, span / 60)) d += "L" + X(end).toFixed(1) + "," + Y(lv).toFixed(1);   // bis jetzt
    return `<path class="s${i}" d="${d}"/>`;
  }).join("");
  const grid = [hi, (hi + lo) / 2, lo].map(v => `<line class="axg" x1="${pl}" x2="${W}" y1="${Y(v).toFixed(1)}" y2="${Y(v).toFixed(1)}"/>` +
    (pl ? `<text class="axl" x="${pl - 4}" y="${(Y(v) + 3).toFixed(1)}" text-anchor="end">${esc(fmt({dec: -1}, +v.toPrecision(3)))}</text>` : "")).join("");
  const nT = Math.max(2, Math.floor((W - pl) / 90)), ticks = pb ? Array.from({length: nT}, (_, k) => {
    const ms = start + span * k / (nT - 1);
    return `<text class="axl" x="${X(ms).toFixed(1)}" y="${H - 2}" text-anchor="${k === 0 ? "start" : k === nT - 1 ? "end" : "middle"}">${esc(axisTime(ms, span))}</text>`;
  }).join("") : "";
  return `<svg class="chart multi" width="${W}" height="${H}" viewBox="0 0 ${W} ${H}" aria-hidden="true">${grid}${ticks}${paths}</svg>
    <div class="legend notr">${t.items.map((x, i) => { const l = live[i] || {};
      return `<span class="${l.state && l.state !== "ok" ? "dimmed" : ""}" title="${esc(l.state && l.state !== "ok" ? T(STATE_LBL[l.state] || l.state) : x.c + " · " + x.f)}"><i class="s${i}"></i>${esc(itemLbl(x))} <b>${esc(fmt(t, l.value))}${l.value != null ? esc(unitTxt(l.unit)) : ""}</b></span>`; }).join("")}</div>`;
}

// ---------- Zustands-Zeitleiste ----------
function timeline(t, L, warn, sz) {
  const E = EXTRA[t.id];
  if (!E || E.error || !E.rows) return loading(E);
  const span = E.end - E.start, live = L.items || [], n = t.items.length;
  const wide = sz.w > 260, rh = Math.max(14, Math.min(64, Math.floor((sz.h - 16) / n)));
  const pct = ms => ((ms - E.start) / span * 100).toFixed(2);
  const rows = t.items.map((x, i) => {
    const r = E.rows[i] || {}, l = live[i] || {};
    const on = isOn({thr: t.thr}, l.value);
    const seg = (r.seg || []).filter(s => s[2] === 1 || s[2] === 2).map(s =>
      `<i class="${s[2] === 1 ? "on" : "mix"}" style="left:${pct(s[0])}%;width:max(1px,${((s[1] - s[0]) / span * 100).toFixed(2)}%)${s[2] === 2 ? `;opacity:${Math.max(0.35, s[3]).toFixed(2)}` : ""}" title="${esc(axisTime(s[0], span) + " – " + axisTime(s[1], span))}"></i>`).join("");
    const gap = (r.seg || []).filter(s => s[2] == null).map(s => `<i class="nodata" style="left:${pct(s[0])}%;width:${((s[1] - s[0]) / span * 100).toFixed(2)}%"></i>`).join("");
    const stat = r.error ? T(r.error) : r.seg && r.seg.length ? (r.approx ? "≈ " : "") + dur(r.on_s) + " · " + (r.approx ? "≥ " : "") + r.starts + "×" : "–";
    return `<div class="tlrow" style="height:${rh}px"><span class="tllbl" title="${esc(x.c + " · " + x.f)}"><em class="dot ${on == null ? "" : on ? "on" : "off"}"></em>${esc(itemLbl(x))}</span>
      <span class="tlbar">${gap}${seg}</span>${wide ? `<span class="tlstat" title="${esc(T("Laufzeit und Starts im Zeitraum"))}">${esc(stat)}</span>` : ""}</div>`;
  }).join("");
  const nT = Math.max(2, Math.min(7, Math.floor(sz.w * (wide ? 0.5 : 0.65) / 70)));
  const axis = Array.from({length: nT}, (_, k) => `<span>${esc(axisTime(E.start + span * k / (nT - 1), span))}</span>`).join("");
  return `<div class="tl notr${wide ? " wide" : ""}">${rows}<div class="tlrow tlaxis"><span class="tllbl"></span><span class="tlax">${axis}</span>${wide ? '<span class="tlstat"></span>' : ""}</div></div>`;
}

// ---------- Energiefluss ----------
const FLOW_POS = {pv: [100, 20], grid: [28, 72], home: [172, 72], bat: [62, 126], ev: [138, 126]};
// Energiefluss. Vorzeichen: Netz + = Bezug, Batterie + = Entladen; „inv“ dreht es für Geräte, die anders zählen.
// Die Linienbreite wächst mit der Wurzel der Leistung, damit kleine Flüsse sichtbar bleiben.
function flow(t, L) {
  const items = L.items || [], by = {};
  t.items.forEach((x, i) => { const l = items[i] || {}; by[x.role] = {...l, value: num(l.value) ? (x.inv ? -l.value : l.value) : null, label: x.label}; });
  const unit = (Object.entries(by).find(([r, v]) => r !== "soc" && v.unit) || [, {}])[1].unit || "";
  const v = r => by[r] && by[r].value;
  if (!by.home) {   // Hausverbrauch aus der Bilanz
    const src = ["pv", "grid", "bat"].filter(r => by[r]);
    if (src.length && src.every(r => v(r) != null) && (by.pv || by.grid)) by.home = {value: src.reduce((a, r) => a + v(r), 0) - (v("ev") || 0), calc: true, state: "ok"};
  }
  const nodes = Object.keys(FLOW_POS).filter(r => by[r]);
  const mx = Math.max(1e-9, ...nodes.map(r => Math.abs(v(r) || 0))), hub = [100, 72];
  let lines = "", circ = "";
  for (const r of nodes) {
    const p = FLOW_POS[r], x = v(r), act = num(x) && Math.abs(x) > mx * 0.01 && Math.abs(x) > 1e-6;
    // Richtung: Erzeugung/Bezug/Entladen fließt zur Mitte, Verbrauch/Einspeisung/Laden von der Mitte weg
    const toHub = r === "pv" || r === "grid" || r === "bat" ? x > 0 : x < 0;
    const [a, b] = toHub ? [p, hub] : [hub, p];
    const w = act ? (1.5 + 3 * Math.sqrt(Math.abs(x) / mx)).toFixed(1) : 1.5;
    // Pfeilspitze auf halber Strecke, damit die Richtung auch ohne Animation erkennbar ist
    const deg = (Math.atan2(b[1] - a[1], b[0] - a[0]) * 180 / Math.PI).toFixed(1), q = toHub ? 0.62 : 0.5;
    const arrow = act ? `<path class="fa f-${r}" d="M-5,-5.5L6,0L-5,5.5Z" transform="translate(${(a[0] + (b[0] - a[0]) * q).toFixed(1)},${(a[1] + (b[1] - a[1]) * q).toFixed(1)}) rotate(${deg})"/>` : "";
    lines += `<path class="fl f-${r}${act ? " act" : ""}" d="M${a[0]},${a[1]}L${b[0]},${b[1]}" style="stroke-width:${w}"/>${arrow}`;
    const st = by[r].state && by[r].state !== "ok" ? T(STATE_LBL[by[r].state] || "") : "";
    const soc = r === "bat" && by.soc && num(by.soc.value) ? ` ${fmt({dec: 0}, by.soc.value)} %` : "";
    circ += `<g class="fn f-${r}${st ? " st" : ""}"><title>${esc((by[r].label || T(ROLE_SHORT[r])) + (by[r].calc ? " (" + T("berechnet") + ")" : "") + (st ? ": " + st : ""))}</title>
      <circle cx="${p[0]}" cy="${p[1]}" r="17"/><text class="flbl" x="${p[0]}" y="${p[1] - 3}">${esc((by[r].label || T(ROLE_SHORT[r])).slice(0, 9))}</text>
      <text class="fval" x="${p[0]}" y="${p[1] + 8}">${esc(num(x) ? fmt(t, Math.abs(x)) : "–")}</text>${soc ? `<text class="fsoc" x="${p[0]}" y="${p[1] + 26}">${esc(soc.trim())}</text>` : ""}</g>`;
  }
  return `<svg class="flow" viewBox="0 0 200 152" preserveAspectRatio="xMidYMid meet" role="img">${lines}<circle class="fhub" cx="${hub[0]}" cy="${hub[1]}" r="4"/>${circ}
    <text class="funit" x="198" y="10" text-anchor="end">${esc(unit)}</text></svg>`;
}

// ---------- Anlagenbild ----------
// Werte liegen als Text im Bild. Die Position ist in Prozent gespeichert, passt also bei jeder Größe.
function picture(t, L) {
  const m = (CFG.images || {})[t.img];
  if (!m) return `<div class="tsub st-error">Bild nicht gefunden</div>`;
  const fs = Math.max(m.w, m.h) / 34;
  const txt = (t.items || []).map((x, i) => {
    const l = (L.items || [])[i] || {}, bad = l.state && l.state !== "ok";
    const val = fmt({dec: x.dec}, l.value) + (l.value != null ? unitTxt(l.unit) : "");
    return `<text class="${bad ? "bad" : ""}" x="${(x.x / 100 * m.w).toFixed(1)}" y="${(x.y / 100 * m.h).toFixed(1)}" font-size="${fs.toFixed(1)}" stroke-width="${(fs / 4).toFixed(1)}"><title>${esc(x.c + " · " + x.f + (bad ? ": " + T(STATE_LBL[l.state] || l.state) : ""))}</title>${x.label ? `<tspan class="plbl">${esc(x.label)} </tspan>` : ""}${esc(val)}</text>`;
  }).join("");
  return `<svg class="pic notr" viewBox="0 0 ${m.w} ${m.h}" preserveAspectRatio="xMidYMid meet"><rect class="pbg" width="${m.w}" height="${m.h}"/><image href="/api/dashboards/images/${encodeURIComponent(t.img)}" width="${m.w}" height="${m.h}"/>${txt}</svg>`;
}

// ---------- Offene Alarme ----------
const AL_KIND = {limit: "Grenzwert", anomaly: "Anomalie", fault: "Störung"};
// Offene Alarme und Störungen als Liste.
function alarmList(t, L) {
  if (!L.alarms) return `<div class="tsub">Lade Daten …</div>`;
  if (!L.alarms.length) return `<div class="lamp l-ok"><i></i><span>Keine offenen Alarme</span></div>`;
  return `<ul class="alist">${L.alarms.map(a => `<li class="a-${esc(a.kind)}" title="${esc(a.detail || "")}"><b class="notr">${esc(a.name)}</b>
    <span><em>${esc(T(AL_KIND[a.kind] || a.kind))}</em>${a.value != null ? ` <span class="notr">${esc(fmt({dec: -1}, a.value) + unitTxt(a.unit))}</span>` : ""}${a.since ? ` <time class="notr">${esc(axisTime(a.since * 1000, Date.now() - a.since * 1000 < 864e5 ? 0 : 2 * 864e5))}</time>` : ""}</span></li>`).join("")}</ul>`;
}

// Kacheltyp → Zeichenfunktion.
const RENDER = {gauge, spark, lamp, level, bars, heatmap, multi, timeline, flow, image: picture, alarms: alarmList};

let RT = null;
window.addEventListener("resize", () => {
  if (!CUR) return;
  if (+$("#dGrid").style.getPropertyValue("--cols") !== cols()) return render();
  clearTimeout(RT); RT = setTimeout(updateBodies, 150);   // Diagramme an neue Kachelgröße anpassen
});

// ---------- Bearbeiten ----------
// Bearbeiten ein-/ausschalten; solange lässt sich das Dashboard nicht wechseln.
function setEdit(on) {
  EDIT = on && !!CUR;
  $("#dEditBar").classList.toggle("hidden", !EDIT);
  $("#dEdit").classList.toggle("hidden", EDIT || !CFG.can_edit || !CUR);
  $("#dNew").classList.toggle("hidden", EDIT || !CFG.can_edit);
  $("#dSel").disabled = EDIT;
  if (CUR) render();
}
$("#dEdit").onclick = async () => { await loadVars(); setEdit(true); };
$("#dDone").onclick = () => setEdit(false);

// Variablenliste erst beim Bearbeiten laden, Betrachter brauchen sie nicht.
async function loadVars() {
  if (VARS) return;
  const r = await api("/api/history/series");
  VARS = r.connections || [];
}

// Dashboard speichern und den vom Server geprüften Stand übernehmen.
async function save(d) {
  const saved = await api("/api/dashboards", {method: "POST", body: d});
  const i = CFG.items.findIndex(x => x.id === saved.id);
  if (i >= 0) CFG.items[i] = saved; else CFG.items.push(saved);
  CUR = saved;
  renderSelect();
  return saved;
}

// Kacheln sofort speichern (kein eigener Speichern-Knopf beim Verschieben und Löschen).
async function saveTiles(tiles) {
  try { await save({...CUR, tiles}); render(); pollLive(); pollSpark(); }
  catch (e) { setInfo("Fehler: " + e.message); }
}

$("#dGrid").addEventListener("click", e => {
  const b = e.target.closest(".tedit button");
  if (!b || !EDIT) return;
  const id = b.closest(".tile").dataset.id, i = CUR.tiles.findIndex(t => t.id === id), tiles = [...CUR.tiles];
  if (b.dataset.a === "edit") return tileDialog(CUR.tiles[i]);
  if (b.dataset.a === "del") { tiles.splice(i, 1); return saveTiles(tiles); }
  const j = b.dataset.a === "left" ? i - 1 : i + 1;
  if (j < 0 || j >= tiles.length) return;
  [tiles[i], tiles[j]] = [tiles[j], tiles[i]];
  saveTiles(tiles);
});

// Ziehen und Ablegen (Maus); am Handy ◀ ▶
$("#dGrid").addEventListener("dragstart", e => {
  const el = e.target.closest(".tile");
  if (!EDIT || !el) return;
  DRAG = el.dataset.id;
  e.dataTransfer.effectAllowed = "move";
  e.dataTransfer.setData("text/plain", DRAG);
  el.classList.add("dragging");
});
$("#dGrid").addEventListener("dragend", () => { DRAG = null; $$(".tile.dragging, .tile.dropto").forEach(x => x.classList.remove("dragging", "dropto")); });
$("#dGrid").addEventListener("dragover", e => {
  const el = e.target.closest(".tile");
  if (!DRAG || !el) return;
  e.preventDefault();
  $$(".tile.dropto").forEach(x => x !== el && x.classList.remove("dropto"));
  if (el.dataset.id !== DRAG) el.classList.add("dropto");
});
$("#dGrid").addEventListener("drop", e => {
  const el = e.target.closest(".tile");
  if (!DRAG || !el) return;
  e.preventDefault();
  const tiles = [...CUR.tiles], from = tiles.findIndex(t => t.id === DRAG), to = tiles.findIndex(t => t.id === el.dataset.id);
  DRAG = null;
  if (from < 0 || to < 0 || from === to) return render();
  const [t] = tiles.splice(from, 1);
  tiles.splice(to, 0, t);
  saveTiles(tiles);
});

// Gemeinsamer Dialog; wirft onOk einen Error, erscheint der Text im Dialog und dieser bleibt offen.
function openDialog(html, onOk) {
  const dlg = $("#dlg"), f = $("#dlgForm");
  f.innerHTML = html + `<p class="error full" id="dlgErr"></p>
    <div class="full row"><button class="primary" value="ok">Speichern</button><button value="cancel" formnovalidate>Abbrechen</button></div>`;
  f.onsubmit = async e => {
    if (e.submitter?.value !== "ok") return;
    e.preventDefault();
    try { await onOk(f); dlg.close(); } catch (err) { $("#dlgErr").textContent = err.message; }
  };
  dlg.showModal();
  return f;
}

// Dashboard anlegen (ohne d) oder Eigenschaften ändern.
function dashDialog(d) {
  const isNew = !d;
  d = d || {name: "", shared: true, target: (CFG.targets[0] || {}).id ?? null, tiles: []};
  openDialog(`<h2 class="full">${isNew ? "Neues Dashboard" : "Dashboard-Eigenschaften"}</h2>
    <label class="full">Name<input name="name" maxlength="100" required value="${esc(d.name)}" translate="no"></label>
    <label class="full">Datenbank für Verlauf und Auswertungen<select name="target"><option value="">– keine –</option>
      ${CFG.targets.map(t => `<option value="${t.id}"${t.id === d.target ? " selected" : ""} translate="no">${esc(t.name)}</option>`).join("")}</select></label>
    <label class="inline full"><input type="checkbox" name="shared"${d.shared ? " checked" : ""}> Für Betrachter sichtbar</label>
    <p class="help full">Aktuelle Werte kommen direkt von den Verbindungen. Verlaufslinien, Kurven, Balken, Heatmap und Zeitleiste lesen aus der Datenbank.</p>`,
  async f => {
    const saved = await save({...d, name: f.name.value, target: f.target.value ? +f.target.value : null, shared: f.shared.checked});
    select(saved);
    if (isNew) { await loadVars(); setEdit(true); }
  });
}
$("#dNew").onclick = () => dashDialog(null);
$("#dProps").onclick = () => dashDialog(CUR);
$("#dDel").onclick = async () => {
  if (!confirm(T("Dashboard wirklich löschen?"))) return;
  try {
    await api(`/api/dashboards/${CUR.id}`, {method: "DELETE"});
    CFG.items = CFG.items.filter(x => x.id !== CUR.id);
    setEdit(false);
    select(CFG.items[0] || null);
  } catch (e) { setInfo("Fehler: " + e.message); }
};
$("#dAdd").onclick = () => tileDialog(null);

// Kachel anlegen (ohne t) oder bearbeiten. Ein Formular für alle Typen: Felder mit Klasse „k-<typ>“ sind nur bei
// diesem Typ sichtbar.
function tileDialog(t) {
  const isNew = !t;
  t = t || {kind: "value", c: "", f: "", title: "", w: 1, h: 1, min: null, max: null, lo: null, hi: null, dec: -1, range_s: 3600};
  const flat = VARS.flatMap(c => c.variables.map(v => [c.connection, v.name]));
  // Auswahlliste einer Variable; eine gelöschte/umbenannte bleibt als "old" stehen
  const varOpts = (c0, f0) => {
    let n = 0;
    const o = VARS.map(c => `<optgroup label="${esc(c.connection)}" data-folder="${esc(JSON.stringify(c.folder || []))}">${c.variables.map(v =>
      `<option value="${n++}"${c.connection === c0 && v.name === f0 ? " selected" : ""}>${esc(v.name)}${v.unit ? " [" + esc(v.unit) + "]" : ""}</option>`).join("")}</optgroup>`).join("");
    const missing = c0 && !flat.some(([c, f]) => c === c0 && f === f0);
    return (missing ? `<option value="old" selected>${esc(c0 + " · " + f0)} (?)</option>` : '<option value="">–</option>') + o;
  };
  const nv = v => v == null ? "" : String(v);
  const optList = (list, cur) => list.map(([v, l]) => `<option value="${v}"${String(v) === String(cur) ? " selected" : ""}>${esc(l)}</option>`).join("");
  const sel = (name, list, cur) => `<select name="${name}">${optList(list, cur)}</select>`;
  const only = (...k) => `class="kOnly ${k.map(x => "k-" + x).join(" ")}"`;
  const onlyF = (...k) => `class="full kOnly ${k.map(x => "k-" + x).join(" ")}"`;
  const DECS = [[-1, "automatisch"], [0, "0"], [1, "1"], [2, "2"], [3, "3"], [4, "4"], [5, "5"], [6, "6"]];
  const f = openDialog(`<h2 class="full">${isNew ? "Neue Kachel" : "Kachel bearbeiten"}</h2>
    <label>Darstellung${sel("kind", KINDS, t.kind)}</label>
    <label>Titel<input name="title" maxlength="80" value="${esc(t.title)}" placeholder="${esc(T("leer = automatisch"))}" translate="no"></label>
    <label ${onlyF(...SINGLE)}>Variable<select name="v" class="treeSel" translate="no">${varOpts(t.c, t.f)}</select></label>
    <div ${onlyF(...MULTI)}><span class="lbl">Variablen</span><div id="tItems"></div><button type="button" id="tAddItem">+ Variable</button></div>
    <div ${onlyF("image")}>
      <label>Bild (PNG, JPEG, WebP, GIF oder SVG, höchstens 2 MB)<input type="file" id="tFile" accept="image/png,image/jpeg,image/webp,image/gif,image/svg+xml"></label>
      <div id="tPic" class="tpic"></div>
      <p class="help">Bei einer Variable auf 📍 und dann ins Bild tippen, um den Wert dort anzuzeigen.</p></div>
    <label>Breite${sel("w", [[1, "1"], [2, "2"], [3, "3"], [4, "4"]], t.w)}</label>
    <label>Höhe${sel("h", [[1, "1"], [2, "2"], [3, "3"]], t.h)}</label>
    <label ${only("spark", "multi", "timeline")}>Zeitraum${sel("range_s", CFG.ranges.map(r => [r, RANGE_LBL[r] || r + " s"]), t.range_s)}</label>
    <label ${only("bars")}>Raster (ein Balken je)${sel("period", PERIODS, t.period || "tag")}</label>
    <label ${only("bars")}>Anzahl Balken<input name="count" type="number" min="1" max="60" value="${t.count || BAR_DEFAULT[t.period || "tag"]}"></label>
    <label class="inline full kOnly k-bars"><input type="checkbox" name="compare"${t.compare ? " checked" : ""}> Mit gleich langem Zeitraum davor vergleichen</label>
    <label ${only("heatmap")}>Zeitraum${sel("weeks", [[1, "1 Woche"], [2, "2 Wochen"], [4, "4 Wochen"], [8, "8 Wochen"], [12, "12 Wochen"]], t.weeks || 4)}</label>
    <label ${only("lamp")}>Farbe bei Ein${sel("mode", [["ok", "Grün (Betrieb)"], ["fault", "Rot (Störung)"], ["warn", "Gelb (Hinweis)"]], t.mode || "ok")}</label>
    <label ${only("lamp")}>Text bei Ein<input name="on_lbl" maxlength="30" value="${esc(t.on_lbl)}" translate="no"></label>
    <label ${only("lamp")}>Text bei Aus<input name="off_lbl" maxlength="30" value="${esc(t.off_lbl)}" translate="no"></label>
    <label ${only("lamp", "timeline")}>Ein, wenn Wert größer als<input name="thr" inputmode="decimal" value="${nv(t.thr ?? 0.5)}"></label>
    <label class="inline kOnly k-lamp"><input type="checkbox" name="inv"${t.inv ? " checked" : ""}> Umkehren (Ein = Aus)</label>
    <label ${only("alarms")}>Umfang${sel("scope", [["dash", "Nur Variablen dieses Dashboards"], ["all", "Alle Alarme und Störungen"]], t.scope || "dash")}</label>
    <label ${only("value", "gauge", "spark", "level", "bars", "heatmap", "multi", "flow")}>Nachkommastellen${sel("dec", DECS, t.dec)}</label>
    <label ${only("gauge", "spark", "level", "bars", "heatmap", "multi")}>Min<input name="min" inputmode="decimal" value="${nv(t.min)}"></label>
    <label ${only("gauge", "spark", "level", "bars", "heatmap", "multi")}>Max<input name="max" inputmode="decimal" value="${nv(t.max)}"></label>
    <label ${only("value", "gauge", "spark", "level")}>Warnen unter<input name="lo" inputmode="decimal" value="${nv(t.lo)}"></label>
    <label ${only("value", "gauge", "spark", "level", "bars")}>Warnen über<input name="hi" inputmode="decimal" value="${nv(t.hi)}"></label>
    <p ${onlyF("gauge", "level").replace('"full', '"help full')}>Skala von Min bis Max (Standard 0 bis 100).</p>
    <p ${onlyF("spark", "multi", "bars", "heatmap").replace('"full', '"help full')}>Werte aus der Datenbank des Dashboards; Min/Max leer = automatische Skala.</p>
    <p ${onlyF("bars", "heatmap").replace('"full', '"help full')}>Bei Zählern der Verbrauch je Zeitraum, bei anderen Variablen der Mittelwert.</p>
    <p ${onlyF("timeline").replace('"full', '"help full')}>Zeigt aus der Datenbank, wann etwas eingeschaltet war, mit Laufzeit und Anzahl der Starts (≈, ≥ = geschätzt, weil kurz hintereinander geschaltet wurde).</p>
    <p ${onlyF("flow").replace('"full', '"help full')}>Vorzeichen: Netz + = Bezug, Batterie + = Entladen. Passt es nicht, „±“ ankreuzen. Ohne Hausverbrauch wird er aus der Bilanz berechnet. Alle Leistungen in derselben Einheit wählen.</p>
    <p ${onlyF("value", "gauge", "spark", "level").replace('"full', '"help full')}>Liegt der Wert außerhalb der Warngrenzen, wird die Kachel farbig markiert.</p>`,
  async f => {
    const n = x => x.trim() === "" ? null : x.trim(), kind = f.kind.value;
    const tile = {id: t.id, kind, c: "", f: "", title: f.title.value, w: +f.w.value, h: +f.h.value, dec: +f.dec.value, range_s: +f.range_s.value,
      min: n(f.min.value), max: n(f.max.value), lo: n(f.lo.value), hi: n(f.hi.value)};
    // ausgeblendete Felder nicht mitspeichern (z. B. Warngrenzen eines vorherigen Kacheltyps)
    for (const k of ["min", "max", "lo", "hi"]) if (f[k].closest("label").classList.contains("hidden")) tile[k] = null;
    if (SINGLE.includes(kind)) {
      if (f.v.value === "") throw new Error(T("Variable wählen"));
      [tile.c, tile.f] = f.v.value === "old" ? [t.c, t.f] : flat[+f.v.value];
    }
    if (MULTI.includes(kind)) {
      readItems();
      tile.items = items.filter(x => x.c);
    }
    if (kind === "lamp") Object.assign(tile, {mode: f.mode.value, inv: f.inv.checked, on_lbl: f.on_lbl.value, off_lbl: f.off_lbl.value});
    if (kind === "lamp" || kind === "timeline") tile.thr = n(f.thr.value);
    if (kind === "bars") Object.assign(tile, {period: f.period.value, count: +f.count.value || null, compare: f.compare.checked});
    if (kind === "heatmap") tile.weeks = +f.weeks.value;
    if (kind === "image") tile.img = img;
    if (kind === "alarms") tile.scope = f.scope.value;
    const tiles = [...CUR.tiles];
    const i = tiles.findIndex(x => x.id === t.id);
    if (isNew || i < 0) tiles.push(tile); else tiles[i] = tile;
    await save({...CUR, tiles});
    render(); pollLive(); pollSpark();
  });

  treeSelects(f);

  // ----- Variablenliste der Mehrfach-Kacheln -----
  let items = (t.items || []).map(x => ({...x})), img = t.img || "", place = -1;
  const box = $("#tItems", f), pic = $("#tPic", f);
  // Eingaben der Liste nach items übernehmen, immer bevor sie neu gezeichnet wird (sonst gingen sie verloren).
  function readItems() {
    $$(".titem", box).forEach((r, i) => {
      const x = items[i], q = s => $(s, r);
      const v = q(".iv").value;
      if (v === "") { x.c = ""; x.f = ""; } else if (v !== "old") [x.c, x.f] = flat[+v];
      x.label = q(".il").value;
      if (q(".ir")) { x.role = q(".ir").value; x.inv = q(".ii").checked; }
      if (q(".id")) x.dec = +q(".id").value;
    });
  }
  // Liste neu zeichnen; Rolle und Vorzeichen nur beim Energiefluss, Position nur beim Anlagenbild.
  function drawItems() {
    const kind = f.kind.value;
    box.innerHTML = items.map((x, i) => `<div class="titem" data-i="${i}">
      ${kind === "flow" ? `<select class="ir" aria-label="${esc(T("Rolle"))}">${optList(ROLES, x.role)}</select>` : ""}
      <select class="iv treeSel" translate="no" aria-label="${esc(T("Variable"))}">${varOpts(x.c, x.f)}</select>
      <input class="il" maxlength="40" value="${esc(x.label)}" placeholder="${esc(T("Beschriftung"))}" translate="no">
      ${kind === "flow" ? `<label class="inline" title="${esc(T("Vorzeichen umkehren"))}"><input type="checkbox" class="ii"${x.inv ? " checked" : ""}>±</label>` : ""}
      ${kind === "image" ? `<select class="id" title="${esc(T("Nachkommastellen"))}">${optList([[-1, "auto"], ...DECS.slice(1)], x.dec ?? -1)}</select>
        <button type="button" data-a="place" class="${place === i ? "primary" : ""}" title="${esc(T("Position im Bild wählen"))}">📍</button>` : ""}
      <button type="button" data-a="rm" title="${esc(T("Entfernen"))}">✕</button></div>`).join("");
    treeSelects(box);
    drawPic();
  }
  // Bild mit nummerierten Marken; ein Klick ins Bild setzt die gewählte Marke.
  function drawPic() {
    const m = (CFG.images || {})[img];
    pic.classList.toggle("placing", place >= 0);
    pic.innerHTML = m ? `<img src="/api/dashboards/images/${encodeURIComponent(img)}" alt="">` + items.map((x, i) =>
      `<span class="pin${place === i ? " sel" : ""}" style="left:${x.x ?? 50}%;top:${x.y ?? 50}%">${i + 1}</span>`).join("") : "";
  }
  box.onclick = e => {
    const b = e.target.closest("button[data-a]");
    if (!b) return;
    readItems();
    const i = +b.closest(".titem").dataset.i;
    if (b.dataset.a === "rm") { items.splice(i, 1); place = -1; } else place = place === i ? -1 : i;
    drawItems();
  };
  pic.onclick = e => {
    const im = $("img", pic);
    if (place < 0 || !im || !items[place]) return;
    const r = im.getBoundingClientRect(), p = (a, b) => Math.round(Math.max(0, Math.min(1, a / b)) * 1000) / 10;
    items[place].x = p(e.clientX - r.left, r.width);
    items[place].y = p(e.clientY - r.top, r.height);
    drawPic();
  };
  $("#tAddItem", f).onclick = () => {
    readItems();
    const free = ROLES.map(r => r[0]).find(r => !items.some(x => x.role === r));
    items.push({c: "", f: "", label: "", role: free || "pv", x: 50, y: 50, dec: -1});
    if (f.kind.value === "image") place = items.length - 1;
    drawItems();
  };
  $("#tFile", f).onchange = async e => {
    const file = e.target.files[0], err = $("#dlgErr");
    if (!file) return;
    err.textContent = "";
    try {
      if (file.size > 2 * 1024 * 1024) throw new Error("Bild zu groß (höchstens 2 MB)");
      const r = await fetch("/api/dashboards/images?filename=" + encodeURIComponent(file.name), {method: "POST", body: file,
        headers: {"Content-Type": "application/octet-stream", "X-DC": "1"}});
      const d = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(typeof d.detail === "string" ? d.detail : r.statusText);
      CFG.images = {...CFG.images, [d.id]: d};
      img = d.id;
      readItems(); drawItems();
    } catch (x) { err.textContent = x.message; e.target.value = ""; }
  };

  let lastKind = null;
  // Typ gewechselt: passende Felder zeigen und, wo nötig, Startwerte setzen.
  const showKind = () => {
    const kind = f.kind.value;
    if (lastKind !== null && MULTI.includes(lastKind)) readItems();
    $$(".kOnly", f).forEach(el => el.classList.toggle("hidden", !el.classList.contains("k-" + kind)));
    if (MULTI.includes(kind) && !items.length)
      items = (kind === "flow" ? ["pv", "grid", "bat", "ev"] : kind === "image" ? [] : [null, null]).map(r => ({c: "", f: "", label: "", role: r || "pv", x: 50, y: 50, dec: -1}));
    if (kind === "flow") {   // jede Rolle nur einmal, wenn vorher eine andere Mehrfach-Kachel gewählt war
      const seen = new Set(), all = ROLES.map(r => r[0]);
      items = items.slice(0, all.length);
      items.forEach(x => { if (!x.role || seen.has(x.role)) x.role = all.find(r => !seen.has(r) && !items.some(y => y.role === r)) || all.find(r => !seen.has(r)); seen.add(x.role); });
    }
    if (isNew && lastKind !== null) {   // sinnvolle Startgröße
      const [w, h] = KIND_SIZE[kind] || [1, 1];
      f.w.value = w; f.h.value = h;
      if (kind === "timeline") f.range_s.value = 86400;
    }
    if (lastKind !== null && ["bars", "heatmap", "multi"].includes(kind) && !["bars", "heatmap", "multi", "spark"].includes(lastKind)) f.min.value = f.max.value = "";
    lastKind = kind;
    place = -1;
    if (MULTI.includes(kind)) drawItems();
  };
  f.kind.onchange = showKind;
  f.period.onchange = () => { f.count.value = BAR_DEFAULT[f.period.value]; };
  showKind();
}

$("#logoutBtn").onclick = async () => { await api("/api/logout", {method: "POST"}).catch(() => {}); location.href = "/login"; };
init().catch(e => { $("#dInfo").textContent = "Fehler: " + e.message; });
