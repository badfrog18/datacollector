"use strict";
// Dashboard: frei anordenbare Kacheln (Wert, Anzeige, Verlaufslinie). Betrachter sehen freigegebene
// Dashboards, Admin und Bearbeiter können sie anlegen und ändern.
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
const T = s => window.DCI18N ? DCI18N.t(s) : s;
const LIVE_MS = 5000, SPARK_MS = 60000;

async function api(path, opts = {}) {
  const r = await fetch(path, {headers: {"Content-Type": "application/json", "X-DC": "1"}, ...opts,
    body: opts.body !== undefined ? JSON.stringify(opts.body) : undefined});
  if (r.status === 401) { location.href = "/login?next=" + encodeURIComponent(location.pathname + location.hash); throw new Error("Bitte anmelden"); }
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(typeof data.detail === "string" ? data.detail : r.statusText);
  return data;
}

let ME = null, CFG = {items: [], can_edit: false, targets: [], ranges: []}, CUR = null, EDIT = false;
let LIVE = {}, SPARK = {}, SPARK_INFO = "", VARS = null, LT = null, ST = null, DRAG = null;

const KINDS = [["value", "Wert"], ["gauge", "Anzeige (Gauge)"], ["spark", "Verlaufslinie"]];
const RANGE_LBL = {900: "15 min", 3600: "1 h", 21600: "6 h", 86400: "24 h", 604800: "7 Tage"};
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

function select(d) {
  CUR = d;
  LIVE = {}; SPARK = {}; SPARK_INFO = "";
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

async function pollSpark() {
  clearTimeout(ST);
  if (CUR && !document.hidden && CUR.tiles.some(t => t.kind === "spark")) {
    const id = CUR.id;
    try {
      const r = await api(`/api/dashboards/${id}/spark`, {method: "POST", body: {}});
      if (CUR && CUR.id === id) { SPARK = r.series || {}; SPARK_INFO = r.info || r.error || ""; updateBodies(); }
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
function cols() {
  const w = $("#dGrid").clientWidth || window.innerWidth;
  return Math.max(2, Math.min(8, Math.floor(w / 170)));
}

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
    <div class="ttitle" translate="no" title="${esc(t.c + " · " + t.f)}">${esc(t.title || t.f)}</div>
    <div class="tbody"></div>
    ${EDIT ? `<div class="tedit"><button type="button" data-a="left" title="Nach vorne"${i ? "" : " disabled"}>◀</button><button type="button" data-a="right" title="Nach hinten"${i < CUR.tiles.length - 1 ? "" : " disabled"}>▶</button><button type="button" data-a="edit" title="Kachel bearbeiten">✎</button><button type="button" data-a="del" title="Kachel entfernen">✕</button></div>` : ""}
  </div>`).join("");
  updateBodies();
  setInfo("");
}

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
    const html = t.kind === "gauge" ? gauge(t, L, warn) : t.kind === "spark" ? spark(t, L) : big(t, L) + sub(L);
    if (body.dataset.h !== html) { body.innerHTML = html; body.dataset.h = html; }
  }
}

const num = v => typeof v === "number" && isFinite(v);
function isWarn(t, v) { return num(v) && ((t.lo != null && v < t.lo) || (t.hi != null && v > t.hi)); }

function fmt(t, v) {
  if (v == null) return "–";
  if (typeof v === "boolean") return T(v ? "Ein" : "Aus");
  if (!num(v)) return String(v);
  const a = Math.abs(v);
  const d = t.dec >= 0 ? t.dec : Number.isInteger(v) ? 0 : a >= 1000 ? 0 : a >= 100 ? 1 : a >= 1 ? 2 : 3;
  return v.toLocaleString(DCI18N.locale(), {minimumFractionDigits: t.dec >= 0 ? d : 0, maximumFractionDigits: d});
}

function big(t, L) {
  return `<div class="tval notr"><span class="num">${esc(fmt(t, L.value))}</span>${L.unit && L.value != null ? ` <span class="unit">${esc(L.unit)}</span>` : ""}</div>`;
}

function sub(L) {
  if (L.state && L.state !== "ok") return `<div class="tsub st-${esc(L.state)}">${esc(T(STATE_LBL[L.state] || L.state))}</div>`;
  if (!L.ts) return `<div class="tsub"></div>`;
  return `<div class="tsub notr">${esc(new Date(L.ts * 1000).toLocaleTimeString(DCI18N.locale()))}</div>`;
}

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

window.addEventListener("resize", () => { if (CUR && +$("#dGrid").style.getPropertyValue("--cols") !== cols()) render(); });

// ---------- Bearbeiten ----------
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

async function loadVars() {
  if (VARS) return;
  const r = await api("/api/history/series");
  VARS = r.connections || [];
}

async function save(d) {
  const saved = await api("/api/dashboards", {method: "POST", body: d});
  const i = CFG.items.findIndex(x => x.id === saved.id);
  if (i >= 0) CFG.items[i] = saved; else CFG.items.push(saved);
  CUR = saved;
  renderSelect();
  return saved;
}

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

function dashDialog(d) {
  const isNew = !d;
  d = d || {name: "", shared: true, target: (CFG.targets[0] || {}).id ?? null, tiles: []};
  openDialog(`<h2 class="full">${isNew ? "Neues Dashboard" : "Dashboard-Eigenschaften"}</h2>
    <label class="full">Name<input name="name" maxlength="100" required value="${esc(d.name)}" translate="no"></label>
    <label class="full">Datenbank für Verlaufslinien<select name="target"><option value="">– keine –</option>
      ${CFG.targets.map(t => `<option value="${t.id}"${t.id === d.target ? " selected" : ""} translate="no">${esc(t.name)}</option>`).join("")}</select></label>
    <label class="inline full"><input type="checkbox" name="shared"${d.shared ? " checked" : ""}> Für Betrachter sichtbar</label>
    <p class="help full">Aktuelle Werte kommen direkt von den Verbindungen. Nur die Verlaufslinien lesen aus der Datenbank.</p>`,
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

function tileDialog(t) {
  const isNew = !t;
  t = t || {kind: "value", c: "", f: "", title: "", w: 1, h: 1, min: null, max: null, lo: null, hi: null, dec: -1, range_s: 3600};
  const flat = [];
  const opts = VARS.map(c => `<optgroup label="${esc(c.connection)}">${c.variables.map(v => {
    flat.push([c.connection, v.name]);
    return `<option value="${flat.length - 1}"${c.connection === t.c && v.name === t.f ? " selected" : ""}>${esc(v.name)}${v.unit ? " [" + esc(v.unit) + "]" : ""}</option>`;
  }).join("")}</optgroup>`).join("");
  const missing = t.c && !flat.some(([c, f]) => c === t.c && f === t.f);
  const nv = v => v == null ? "" : String(v);
  const sel = (name, list, cur) => `<select name="${name}">${list.map(([v, l]) => `<option value="${v}"${String(v) === String(cur) ? " selected" : ""}>${esc(l)}</option>`).join("")}</select>`;
  const f = openDialog(`<h2 class="full">${isNew ? "Neue Kachel" : "Kachel bearbeiten"}</h2>
    <label class="full">Variable<select name="v" required translate="no">${missing ? `<option value="old" selected>${esc(t.c + " · " + t.f)} (?)</option>` : '<option value="">–</option>'}${opts}</select></label>
    <label>Darstellung${sel("kind", KINDS, t.kind)}</label>
    <label>Titel<input name="title" maxlength="80" value="${esc(t.title)}" placeholder="${esc(T("leer = Variablenname"))}" translate="no"></label>
    <label>Breite${sel("w", [[1, "1"], [2, "2"], [3, "3"], [4, "4"]], t.w)}</label>
    <label>Höhe${sel("h", [[1, "1"], [2, "2"], [3, "3"]], t.h)}</label>
    <label>Nachkommastellen${sel("dec", [[-1, "automatisch"], [0, "0"], [1, "1"], [2, "2"], [3, "3"], [4, "4"], [5, "5"], [6, "6"]], t.dec)}</label>
    <label class="kOnly k-spark">Zeitraum${sel("range_s", CFG.ranges.map(r => [r, RANGE_LBL[r] || r + " s"]), t.range_s)}</label>
    <label class="kOnly k-gauge k-spark">Min<input name="min" inputmode="decimal" value="${nv(t.min)}"></label>
    <label class="kOnly k-gauge k-spark">Max<input name="max" inputmode="decimal" value="${nv(t.max)}"></label>
    <label>Warnen unter<input name="lo" inputmode="decimal" value="${nv(t.lo)}"></label>
    <label>Warnen über<input name="hi" inputmode="decimal" value="${nv(t.hi)}"></label>
    <p class="help full kOnly k-gauge">Anzeige: Skala von Min bis Max (Standard 0 bis 100).</p>
    <p class="help full kOnly k-spark">Verlaufslinie: Werte aus der Datenbank des Dashboards; Min/Max leer = automatische Skala.</p>
    <p class="help full">Liegt der Wert außerhalb der Warngrenzen, wird die Kachel farbig markiert.</p>`,
  async f => {
    let c = t.c, fld = t.f;
    if (f.v.value !== "old") {
      if (f.v.value === "") throw new Error(T("Variable wählen"));
      [c, fld] = flat[+f.v.value];
    }
    const n = x => x.trim() === "" ? null : x.trim();
    const tile = {...t, kind: f.kind.value, c, f: fld, title: f.title.value, w: +f.w.value, h: +f.h.value, dec: +f.dec.value,
      range_s: +f.range_s.value, min: n(f.min.value), max: n(f.max.value), lo: n(f.lo.value), hi: n(f.hi.value)};
    const tiles = [...CUR.tiles];
    const i = tiles.findIndex(x => x.id === t.id);
    if (isNew || i < 0) tiles.push(tile); else tiles[i] = tile;
    await save({...CUR, tiles});
    render(); pollLive(); pollSpark();
  });
  const showKind = () => $$(".kOnly", f).forEach(el => el.classList.toggle("hidden", !el.classList.contains("k-" + f.kind.value)));
  f.kind.onchange = showKind;
  showKind();
}

$("#logoutBtn").onclick = async () => { await api("/api/logout", {method: "POST"}).catch(() => {}); location.href = "/login"; };
init().catch(e => { $("#dInfo").textContent = "Fehler: " + e.message; });
