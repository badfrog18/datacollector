"use strict";
// Verlauf / Datenbank-Viewer (uPlot)
(() => {
  // validierte Kategorienpalette, feste Reihenfolge (hell / dunkel)
  const MAX_SERIES = 8;

  let MODE = "", METER = {}, UNIT = {}, GAP = {};
  let META = null, RANGE = 86400, SELECTED = [], COLOR = {}, PLOTS = [], LAST = null, TIMER = null, ZOOM = null;
  const key = (c, f) => `${c}\u0000${f}`;

  // Beim Öffnen des Reiters: Datenbanken und Variablen laden, bisherige Auswahl behalten.
  window.loadHistory = async function () {
    META = await api("/api/history/series");
    const sel = $("#hTarget");
    const prev = sel.value;
    sel.innerHTML = META.targets.map(t => `<option value="${t.id}">${esc(t.name)}</option>`).join("")
      || `<option value="">– keine Datenbank angelegt –</option>`;
    if (prev && META.targets.some(t => String(t.id) === prev)) sel.value = prev;
    METER = {};
    UNIT = {};
    GAP = {};
    META.connections.forEach(c => c.variables.forEach(v => { if (v.meter) METER[key(c.connection, v.name)] = v.meter;
                                                          if (v.unit) UNIT[key(c.connection, v.name)] = v.unit;
                                                          GAP[key(c.connection, v.name)] = v.gap_s; }));
    renderVars();
    loadViews();
    if (SELECTED.length) refresh();
  };

  // eingeklappte Gruppen (Verbindung bzw. Verbindung + Präfix), im Browser gemerkt
  let CLOSED, GIDS = [];
  try { CLOSED = new Set(JSON.parse(localStorage.getItem("dc.historyClosed") || "[]")); } catch (e) { CLOSED = new Set(); }
  const saveClosed = () => { try { localStorage.setItem("dc.historyClosed", JSON.stringify([...CLOSED])); } catch (e) { /* kein Speicher */ } };

  // Variablenliste zum Anhaken, nach Verbindung gruppiert.
  function renderVars() {
    const q = $("#hFilter").value.toLowerCase();
    GIDS = [];
    // beim Filtern alles aufgeklappt zeigen, sonst gemerkten Zustand
    const grp = (id, cls, head, n, sel, body) => `<details class="${cls}" data-g="${GIDS.push(id) - 1}"${q || !CLOSED.has(id) ? " open" : ""}>
      <summary><span translate="no">${esc(head)}</span> <span class="cnt">${n}</span>${sel.map(k => `<span class="sw" style="background:${COLOR[k]}"></span>`).join("")}</summary>${body}</details>`;
    const selIn = (c, vs) => vs.map(v => key(c, v.name)).filter(k => SELECTED.some(s => s.k === k));
    const match = (c, v) => !q || ((c.folder || []).join(" ") + " " + c.connection + " " + v.name).toLowerCase().includes(q);
    const conn = c => {
      const vars = c.shown;
      const item = (v, short) => {
        const k = key(c.connection, v.name), on = SELECTED.some(s => s.k === k);
        const col = on ? COLOR[k] : "transparent";
        return `<label title="${esc(v.name)}"><input type="checkbox" data-c="${esc(c.connection)}" data-m="${esc(v.measurement)}" data-f="${esc(v.name)}"${on ? " checked" : ""}>
          <span class="sw" style="background:${col}"></span><span class="vn" translate="no">${esc(short).replace(/[_.]/g, "$&<wbr>")}</span>${v.unit ? ` <span class="muted" translate="no">${esc(v.unit)}</span>` : ""}</label>`;
      };
      // gemeinsames Präfix (Teil vor dem letzten Punkt, z. B. DB-Name) als Zwischenüberschrift, Rest eingerückt
      const groups = new Map();
      vars.forEach(v => { const i = v.name.lastIndexOf("."), p = i > 0 ? v.name.slice(0, i) : ""; if (!groups.has(p)) groups.set(p, []); groups.get(p).push(v); });
      return grp(c.connection, "conn", c.connection, vars.length, selIn(c.connection, vars), [...groups].map(([p, vs]) => p && vs.length > 1
        ? grp(c.connection + "\u0000" + p, "pre", p, vs.length, selIn(c.connection, vs), `<div class="sub">${vs.map(v => item(v, v.name.slice(p.length + 1))).join("")}</div>`)
        : vs.map(v => item(v, v.name)).join("")).join(""));
    };
    // Gerätebaum wie unter Verbindungen (folderTree in tree.js); Kennung mit \u0001, damit sie nie ein Verbindungsname ist
    const level = n => n.dirs.map(d => grp("\u0001" + JSON.stringify(d.path), "dir", d.path.at(-1), d.all.reduce((a, c) => a + c.shown.length, 0),
      d.all.flatMap(c => selIn(c.connection, c.shown)), `<div class="sub">${level(d)}</div>`)).join("") + n.items.map(conn).join("");
    $("#hVars").innerHTML = level(folderTree(META.connections.map(c => ({...c, shown: c.variables.filter(v => match(c, v))})).filter(c => c.shown.length))) || `<p class="muted">Keine Variablen angelegt.</p>`;
    $$("#hVars details").forEach(d => d.ontoggle = () => {
      if ($("#hFilter").value) return;
      const id = GIDS[+d.dataset.g];
      if (d.open) CLOSED.delete(id); else CLOSED.add(id);
      saveClosed();
    });
    $$("#hVars input").forEach(i => i.onchange = () => {
      const k = key(i.dataset.c, i.dataset.f);
      if (i.checked) {
        if (SELECTED.length >= MAX_SERIES) { i.checked = false; $("#hInfo").textContent = `Maximal ${MAX_SERIES} Variablen gleichzeitig.`; return; }
        // Farbe hängt an der Variable, nicht an der Position: erste freie Farbe vergeben
        const used = new Set(SELECTED.map(s => COLOR[s.k]));
        const pal = DCChart.pal();
        if (!COLOR[k] || used.has(COLOR[k])) COLOR[k] = pal.find(c => !used.has(c));
        SELECTED.push({k, c: i.dataset.c, m: i.dataset.m, f: i.dataset.f});
      } else {
        SELECTED = SELECTED.filter(s => s.k !== k);
      }
      renderVars();
      refresh();
    });
  }

  // Seitenleiste in der Breite verstellbar (CSS resize), Breite wird gemerkt
  const side = $("#view-history aside");
  try { const w = +localStorage.getItem("dc.historySide"); if (w >= 200) side.style.width = w + "px"; } catch (e) { /* kein Speicher */ }
  if (window.ResizeObserver) new ResizeObserver(() => {
    if (side.offsetWidth) try { localStorage.setItem("dc.historySide", side.offsetWidth); } catch (e) { /* kein Speicher */ }
  }).observe(side);

  $("#hMode").innerHTML = DCChart.MODES.map(([v, t]) => `<option value="${v}">${t}</option>`).join("");
  const markRange = () => $$("#hRanges button").forEach(x => x.classList.toggle("sel", +x.dataset.r === RANGE));
  // Linie oder Verbrauch je Stunde/Tag/Monat/Jahr; der Zeitraum springt auf einen passenden Wert.
  function setMode(m, keepRange) {
    MODE = m; $("#hMode").value = m; ZOOM = null;
    if (m && !keepRange) RANGE = DCChart.MODE_RANGE[m];
    $("#hGap").classList.toggle("hidden", !!m);
    markRange();
  }
  $("#hMode").onchange = () => { setMode($("#hMode").value); refresh(); };
  $("#hFilter").oninput = () => META && renderVars();
  const foldAll = open => {
    if (open) CLOSED.clear(); else GIDS.forEach(id => CLOSED.add(id));
    saveClosed();
    if (META) renderVars();
  };
  $("#hOpenAll").onclick = () => foldAll(true);
  $("#hCloseAll").onclick = () => foldAll(false);
  $("#hTarget").onchange = () => refresh();
  $("#hSplit").onchange = () => LAST && draw(LAST);
  DCChart.gapSelect($("#hGap"), () => LAST && draw(LAST));
  $$("#hRanges button").forEach(b => b.onclick = () => {
    $$("#hRanges button").forEach(x => x.classList.toggle("sel", x === b));
    RANGE = +b.dataset.r; ZOOM = null; refresh();
  });
  $("#hAuto").onchange = e => {
    clearInterval(TIMER);
    if (e.target.checked) TIMER = setInterval(() => !$("#view-history").classList.contains("hidden") && !ZOOM && refresh(), 15000);
  };

  // Daten holen. Beim Zoomen wird neu abgefragt, damit die Auflösung zum Ausschnitt passt.
  async function refresh() {
    const target = +$("#hTarget").value;
    if (!target || !SELECTED.length) { PLOTS.forEach(p => p.destroy()); PLOTS = []; $("#hCharts").innerHTML = ""; LAST = null; return; }
    const end = ZOOM ? ZOOM[1] : Date.now() / 1000, start = ZOOM ? ZOOM[0] : end - RANGE;
    const width = Math.max(300, $("#hCharts").clientWidth || 900);
    $("#hInfo").textContent = "Lade …";
    if (MODE) return refreshBars(target, start, end);
    // pro Verbindung eine Abfrage
    const groups = {};
    SELECTED.forEach(s => (groups[s.c + "\u0000" + s.m] ||= {c: s.c, m: s.m, f: []}).f.push(s.f));
    const series = {};
    let bucket = 0;
    try {
      await Promise.all(Object.values(groups).map(async g => {
        const r = await api("/api/history", {method: "POST", body: {target, connection: g.c, measurement: g.m, fields: g.f, start, end, points: Math.min(2000, Math.round(width / 1.5))}});
        bucket = r.bucket_s;
        for (const [f, pts] of Object.entries(r.series)) series[key(g.c, f)] = pts;
      }));
    } catch (e) { $("#hInfo").textContent = "Fehler: " + e.message; return; }
    LAST = {series, start, end, bucket};
    draw(LAST);
    const n = Object.values(series).reduce((a, p) => a + p.length, 0);
    $("#hInfo").textContent = `${n} Punkte · Mittelwert je ${fmtDur(bucket)} · Bereich mit der Maus aufziehen = Zoom, Doppelklick = zurück`;
  }

  // Verbrauch je Zeitraum rechnet der Server aus den Zählerständen.
  async function refreshBars(target, start, end) {
    const groups = {};
    SELECTED.forEach(s => (groups[s.c + "\u0000" + s.m] ||= {c: s.c, m: s.m, f: []}).f.push(s.f));
    const bars = {};
    try {
      await Promise.all(Object.values(groups).map(async g => {
        const r = await api("/api/history/consumption", {method: "POST", body: {target, connection: g.c, measurement: g.m, fields: g.f, start, end, period: MODE}});
        for (const [f, b] of Object.entries(r.bars)) bars[key(g.c, f)] = b;
      }));
    } catch (e) { $("#hInfo").textContent = "Fehler: " + e.message; return; }
    LAST = {bars, start, end, mode: MODE};
    draw(LAST);
    const plain = SELECTED.filter(s => !METER[s.k]).length;
    $("#hInfo").textContent = plain ? "Verbrauch = Differenz der Zählerstände. Tipp: Variable als Zähler kennzeichnen (Bearbeiten → Zähler), dann werden Überlauf und Zählertausch ausgeglichen."
                                    : "Verbrauch = Differenz der Zählerstände am Beginn und Ende jedes Zeitraums (Ortszeit). Mit der Maus über einen Balken fahren für Details.";
  }

  const {fmtDur} = DCChart;

  // Geladene Daten zeichnen, ohne neue Abfrage (auch beim Umschalten „getrennt“).
  function draw(d) {
    PLOTS.forEach(p => p.destroy());
    const split = $("#hSplit").checked;
    const multiConn = new Set(SELECTED.map(x => x.c)).size > 1;
    const item = s => ({k: s.k, color: COLOR[s.k], unit: UNIT[s.k] || "", label: s.f + (!split && multiConn ? ` (${s.c})` : "")});
    const groups = split ? SELECTED.map(s => ({title: s.c + " · " + s.f, items: [item(s)]}))
                         : [{title: SELECTED.length === 1 ? SELECTED[0].c + " · " + SELECTED[0].f : "", items: SELECTED.map(item)}];
    if (d.mode) {
      PLOTS = DCChart.renderBars($("#hCharts"), {groups, bars: d.bars, period: d.mode});
      return;
    }
    PLOTS = DCChart.render($("#hCharts"), {groups, series: d.series, start: d.start, end: d.end,
      bucket: d.bucket, gaps: GAP, steps: META.targets.find(t => t.id === +$("#hTarget").value)?.steps,
      onZoom: (a, b) => { ZOOM = [a, b]; refresh(); }, onReset: () => { ZOOM = null; refresh(); }});
  }

  // ---------- Voreingestellte Ansichten ----------
  let VIEWS = [];
  // Gespeicherte Ansichten; freigegebene sehen auch Betrachter unter /ansicht.
  async function loadViews() {
    try { VIEWS = await api("/api/views"); } catch { VIEWS = []; }
    const sel = $("#hView"), prev = sel.value;
    sel.innerHTML = `<option value="">– Ansicht laden –</option>` + VIEWS.map(v => `<option value="${v.id}">${esc(v.name)}${v.shared ? "" : " (nur ausgewählte Benutzer)"}</option>`).join("");
    if (VIEWS.some(v => String(v.id) === prev)) sel.value = prev;
    $("#hViewDel").disabled = !sel.value;
  }
  $("#hView").onchange = () => {
    const v = VIEWS.find(x => String(x.id) === $("#hView").value);
    $("#hViewDel").disabled = !v;
    if (!v) return;
    $("#hTarget").value = v.target;
    const pal = DCChart.pal();
    SELECTED = v.items.map((it, i) => { const k = key(it.c, it.f); COLOR[k] = pal[i % pal.length]; return {k, c: it.c, m: it.m, f: it.f}; });
    $("#hSplit").checked = v.split;
    RANGE = v.range_s; setMode(v.period || "", true);
    renderVars(); refresh();
  };
  $("#hViewSave").onclick = async () => {
    if (!SELECTED.length) { $("#hInfo").textContent = "Zuerst links Variablen anhaken."; return; }
    const cur = VIEWS.find(x => String(x.id) === $("#hView").value);
    let users = [];
    try { users = (await api("/api/users")).users.filter(u => u.role === "betrachter"); } catch { users = null; }
    const rangeOpts = [[3600, "1 h"], [21600, "6 h"], [86400, "24 h"], [604800, "7 Tage"], [2592000, "30 Tage"], [31536000, "1 Jahr"], [157680000, "5 Jahre"]];
    const dlg = $("#dlg"), f = $("#dlgForm");
    f.innerHTML = `<h2 class="full">Als Ansicht speichern</h2>
      <p class="help full">Betrachter sehen genau diese ${SELECTED.length} Variable(n) aus „${esc($("#hTarget").selectedOptions[0]?.text || "")}“ und können nur den Zeitraum ändern und zoomen.</p>
      <label class="full">Name<input name="name" required value="${esc(cur ? cur.name : "")}"></label>
      <label>Standard-Zeitraum<select name="range_s">${rangeOpts.map(([r, t]) => `<option value="${r}"${r === RANGE ? " selected" : ""}>${t}</option>`).join("")}</select></label>
      <label>Darstellung<select name="period">${DCChart.MODES.map(([m, t]) => `<option value="${m}"${m === MODE ? " selected" : ""}>${t}</option>`).join("")}</select></label>
      <label class="inline"><input type="checkbox" name="split"${$("#hSplit").checked ? " checked" : ""}> Jede Variable eigenes Diagramm</label>
      <label class="inline full"><input type="checkbox" name="shared"${!cur || cur.shared ? " checked" : ""}> Für alle Betrachter freigeben</label>
      ${users && users.length ? `<div class="full sharedUsers"><span class="lbl">Sonst nur für diese Betrachter:</span><div class="row">${users.map(u =>
        `<label class="inline"><input type="checkbox" name="u" value="${u.id}"${cur && u.views.includes(cur.id) ? " checked" : ""}> ${esc(u.display || u.username)}</label>`).join("")}</div></div>` : ""}
      ${cur ? `<label class="inline full"><input type="checkbox" name="asnew"> Als neue Ansicht speichern (statt „${esc(cur.name)}“ zu überschreiben)</label>` : ""}
      <p class="error full" id="vErr"></p>
      <div class="full row"><button class="primary" value="ok">Speichern</button><button value="cancel" formnovalidate>Abbrechen</button></div>`;
    const upd = () => { const su = f.querySelector(".sharedUsers"); if (su) su.classList.toggle("hidden", f.shared.checked); };
    f.shared.onchange = upd; upd();
    f.onsubmit = async e => {
      if (e.submitter?.value !== "ok") return;
      e.preventDefault();
      const body = {name: f.name.value, target: +$("#hTarget").value, items: SELECTED.map(s => ({c: s.c, m: s.m, f: s.f})),
                    range_s: +f.range_s.value, split: f.split.checked, shared: f.shared.checked, period: f.period.value};
      try {
        let id;
        if (cur && !(f.asnew && f.asnew.checked)) { await api(`/api/views/${cur.id}`, {method: "PUT", body}); id = cur.id; }
        else id = (await api("/api/views", {method: "POST", body})).id;
        if (users && users.length) {
          const chosen = new Set($$("input[name=u]:checked", f).map(x => +x.value));
          for (const u of users) {
            const has = u.views.includes(id), want = !body.shared && chosen.has(u.id);
            if (has !== want) await api(`/api/users/${u.id}`, {method: "PUT", body: {display: u.display, role: u.role, enabled: u.enabled,
              views: want ? [...u.views, id] : u.views.filter(x => x !== id)}});
          }
        }
        dlg.close();
        await loadViews(); $("#hView").value = id; $("#hViewDel").disabled = false;
        $("#hInfo").textContent = `Ansicht „${body.name}“ gespeichert. Betrachter finden sie unter /ansicht.`;
      } catch (err) { $("#vErr").textContent = err.message; }
    };
    dlg.showModal();
  };
  $("#hViewDel").onclick = async () => {
    const v = VIEWS.find(x => String(x.id) === $("#hView").value);
    if (!v || !confirm(`Ansicht „${v.name}“ löschen?`)) return;
    await api(`/api/views/${v.id}`, {method: "DELETE"});
    $("#hView").value = ""; await loadViews();
  };

  $("#hCsv").onclick = () => {
    if (!LAST) return;
    if (LAST.mode) return DCChart.csvBars("verbrauch.csv", SELECTED.map(s => ({k: s.k, name: `${s.c}.${s.f}`})), LAST.bars, LAST.mode);
    DCChart.csv("verlauf.csv", ["zeit", ...SELECTED.map(s => `${s.c}.${s.f}`)], SELECTED.map(s => s.k), LAST.series);
  };

  window.addEventListener("resize", () => { if (LAST && !$("#view-history").classList.contains("hidden")) draw(LAST); });
})();
