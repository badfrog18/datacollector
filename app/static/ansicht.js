"use strict";
// Betrachter-Seite: voreingestellte Ansichten, nur Zeitraum frei wählbar
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));

// Wie in app.js: X-DC ist der CSRF-Schutz, 401 führt zur Anmeldung.
async function api(path, opts = {}) {
  const r = await fetch(path, {headers: {"Content-Type": "application/json", "X-DC": "1"}, ...opts,
    body: opts.body !== undefined ? JSON.stringify(opts.body) : undefined});
  if (r.status === 401) { location.href = "/login?next=" + encodeURIComponent(location.pathname + location.hash); throw new Error("Bitte anmelden"); }
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(typeof data.detail === "string" ? data.detail : r.statusText);
  return data;
}

let VIEWS = [], CUR = null, RANGE = 86400, ZOOM = null, LAST = null, PLOTS = [], TIMER = null;

// Zeitstempel für datetime-local: Das Feld erwartet Ortszeit, toISOString liefert UTC.
const toLocalInput = t => { const d = new Date(t * 1000); d.setMinutes(d.getMinutes() - d.getTimezoneOffset()); return d.toISOString().slice(0, 16); };

// Nummer im Adress-Anker (#5) öffnet direkt diese Ansicht, lässt sich also als Lesezeichen ablegen.
async function init() {
  const me = await api("/api/me");
  $("#who").textContent = (me.user.display || me.user.username) + " · " + DCI18N.t(me.role_label);
  DCI18N.ready.then(() => DCI18N.fromAccount(me.lang));
  $("#toAdmin").classList.toggle("hidden", me.role === "betrachter");
  $("#pwBtn").classList.toggle("hidden", !me.can_change_password);
  $("#logoutBtn").classList.toggle("hidden", !me.auth_active || me.user.source === "fenster" || me.app);
  VIEWS = await api("/api/views");
  const want = +location.hash.slice(1);
  renderList();
  if (!VIEWS.length) {
    $("#hInfo").textContent = me.role === "betrachter" ? "Für dich ist noch keine Ansicht freigegeben. Bitte beim Admin melden."
      : "Noch keine Ansicht angelegt. Im Reiter Verlauf Variablen wählen und „Als Ansicht speichern“.";
    return;
  }
  select(VIEWS.find(v => v.id === want) || VIEWS[0]);
}

function renderList() {
  $("#viewList").innerHTML = VIEWS.map(v => `<li data-id="${v.id}" class="${CUR && CUR.id === v.id ? "sel" : ""}"><span><span translate="no">${esc(v.name)}</span><br><small>${v.items.length} Variable(n)</small>${v.period ? `<br><small>${esc((DCChart.MODES.find(m => m[0] === v.period) || [, ""])[1])}</small>` : ""}</span></li>`).join("");
  $$("#viewList li").forEach(li => li.onclick = () => select(VIEWS.find(v => v.id === +li.dataset.id)));
}

// Ansicht wechseln und auf ihren voreingestellten Zeitraum zurückgehen.
function select(v) {
  CUR = v; ZOOM = null; RANGE = v.range_s;
  history.replaceState(null, "", "#" + v.id);
  document.title = v.name + " – Datencollector";
  markRange();
  $("#hGap").classList.toggle("hidden", !!v.period);
  renderList();
  refresh();
}

function markRange() { $$("#hRanges button").forEach(x => x.classList.toggle("sel", !ZOOM && +x.dataset.r === RANGE)); }

$$("#hRanges button").forEach(b => b.onclick = () => { RANGE = +b.dataset.r; ZOOM = null; markRange(); refresh(); });
$("#applyRange").onclick = () => {
  const a = new Date($("#from").value).getTime() / 1000, b = new Date($("#to").value).getTime() / 1000;
  if (!(a < b)) { $("#hInfo").textContent = "„Von“ muss vor „bis“ liegen."; return; }
  ZOOM = [a, b]; markRange(); refresh();
};
$("#hAuto").onchange = e => {
  clearInterval(TIMER);
  if (e.target.checked) TIMER = setInterval(() => !ZOOM && refresh(), 15000);
};

const items = () => CUR.items.map((it, i) => ({k: String(i), label: it.f, color: DCChart.pal()[i % 8], c: it.c}));

// Der Browser schickt nur Ansicht und Zeitraum. Welche Variablen gelesen werden, bestimmt der Server aus der
// Ansicht, damit Betrachter nichts anderes abfragen können.
async function refresh() {
  if (!CUR) return;
  const end = ZOOM ? ZOOM[1] : Date.now() / 1000, start = ZOOM ? ZOOM[0] : end - RANGE;
  $("#from").value = toLocalInput(start); $("#to").value = toLocalInput(end);
  const width = Math.max(300, $("#hCharts").clientWidth || 900);
  $("#hInfo").textContent = "Lade …";
  let r;
  try {
    r = await api(`/api/views/${CUR.id}/history`, {method: "POST", body: {start, end, points: Math.min(2000, Math.round(width / 1.5))}});
  } catch (e) { $("#hInfo").textContent = "Fehler: " + e.message; return; }
  if (r.bars) {
    LAST = {bars: r.bars, meters: r.meters || {}, start, end, mode: CUR.period};
    draw();
    $("#hInfo").textContent = "Verbrauch = Differenz der Zählerstände am Beginn und Ende jedes Zeitraums (Ortszeit). Mit der Maus über einen Balken fahren für Details.";
    return;
  }
  LAST = {series: r.series, units: r.units || {}, gaps: r.gaps, steps: r.steps, bucket: r.bucket_s, start, end};
  draw();
  const n = Object.values(r.series).reduce((a, p) => a + p.length, 0);
  $("#hInfo").textContent = `${n} Punkte · Mittelwert je ${DCChart.fmtDur(r.bucket_s)} · Bereich mit der Maus aufziehen = Zoom, Doppelklick = zurück`;
}

// Geladene Daten zeichnen, ohne neue Abfrage.
function draw() {
  PLOTS.forEach(p => p.destroy());
  const its = items();
  const multiConn = new Set(its.map(x => x.c)).size > 1;
  const groups = CUR.split ? its.map(s => ({title: s.c + " · " + s.label, items: [s]}))
                           : [{title: CUR.name, items: its.map(s => ({...s, label: s.label + (multiConn ? ` (${s.c})` : "")}))}];
  if (LAST.mode) {
    groups.forEach(g => g.items.forEach(it => it.unit = (LAST.meters[it.k] || {}).unit || ""));
    PLOTS = DCChart.renderBars($("#hCharts"), {groups, bars: LAST.bars, period: LAST.mode});
    return;
  }
  groups.forEach(g => g.items.forEach(it => it.unit = LAST.units[it.k] || ""));
  PLOTS = DCChart.render($("#hCharts"), {groups, series: LAST.series, start: LAST.start, end: LAST.end, bucket: LAST.bucket, gaps: LAST.gaps, steps: LAST.steps,
    onZoom: (a, b) => { ZOOM = [a, b]; markRange(); refresh(); }, onReset: () => { ZOOM = null; markRange(); refresh(); }});
}

DCChart.gapSelect($("#hGap"), () => LAST && draw());
$("#hCsv").onclick = () => {
  if (!LAST) return;
  const its = items();
  if (LAST.mode) return DCChart.csvBars((CUR.name || "verbrauch").replace(/[^\w\-äöüÄÖÜß ]/g, "_") + ".csv", its.map(s => ({k: s.k, name: `${s.c}.${s.label}`})), LAST.bars, LAST.mode);
  DCChart.csv((CUR.name || "verlauf").replace(/[^\w\-äöüÄÖÜß ]/g, "_") + ".csv", ["zeit", ...its.map(s => `${s.c}.${s.label}`)], its.map(s => s.k), LAST.series);
};

$("#logoutBtn").onclick = async () => { await api("/api/logout", {method: "POST"}).catch(() => {}); location.href = "/login"; };
$("#pwBtn").onclick = () => pwDialog();

function pwDialog() {
  const dlg = $("#dlg"), f = $("#dlgForm");
  f.innerHTML = `<h2 class="full">Passwort ändern</h2>
    <label class="full">Bisheriges Passwort<input name="old" type="password" autocomplete="current-password" required></label>
    <label>Neues Passwort<input name="new" type="password" autocomplete="new-password" minlength="8" required></label>
    <label>Wiederholen<input name="new2" type="password" autocomplete="new-password" required></label>
    <p class="error full" id="pwErr"></p>
    <div class="full row"><button class="primary" value="ok">Ändern</button><button value="cancel" formnovalidate>Abbrechen</button></div>`;
  f.onsubmit = async e => {
    if (e.submitter?.value !== "ok") return;
    e.preventDefault();
    if (f.new.value !== f.new2.value) { $("#pwErr").textContent = "Die neuen Passwörter stimmen nicht überein."; return; }
    try { await api("/api/me/password", {method: "PUT", body: {old: f.old.value, new: f.new.value}}); dlg.close(); }
    catch (err) { $("#pwErr").textContent = err.message; }
  };
  dlg.showModal();
}

window.addEventListener("resize", () => LAST && draw());
init().catch(e => { $("#hInfo").textContent = "Fehler: " + e.message; });
