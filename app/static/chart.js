"use strict";
// Gemeinsame Diagramm-Bausteine für Verlauf (Hauptseite) und Betrachter-Seite (/ansicht)
window.DCChart = (() => {
  // Kurvenfarben für helle und dunkle Darstellung, feste Reihenfolge.
  const PAL_LIGHT = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"];
  const PAL_DARK = ["#338ced", "#e76624", "#00a888", "#d28e05", "#e24d8b", "#0aac23", "#9887ef", "#eb6263"];
  const dark = () => matchMedia("(prefers-color-scheme: dark)").matches;
  const pal = () => dark() ? PAL_DARK : PAL_LIGHT;
  const css = v => getComputedStyle(document.documentElement).getPropertyValue(v).trim();
  const escH = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
  const fmtDur = s => s < 60 ? `${s} s` : s < 3600 ? `${Math.round(s / 60)} min` : s < 86400 ? `${(s / 3600).toFixed(1)} h` : `${(s / 86400).toFixed(1)} Tage`;
  const fmtNum = v => v == null ? "–" : Math.abs(v) >= 1000 ? v.toLocaleString(DCI18N.locale(), {maximumFractionDigits: 1}) : v.toLocaleString(DCI18N.locale(), {maximumFractionDigits: 3});

  // Lücken: -1 = automatisch nach dem Takt der Variable (Vorgabe), 0 = alle Werte verbinden, sonst Abstand in Sekunden,
  // ab dem die Linie unterbrochen wird (Ausfall)
  const GAP_KEY = "dc_gap";
  const gapS = () => +(localStorage.getItem(GAP_KEY) ?? -1);
  // Auswahlfeld für die Lückenanzeige; die Wahl merkt sich der Browser.
  function gapSelect(sel, onChange) {
    if (!sel) return;
    sel.innerHTML = [[-1, "Lücken automatisch zeigen"], [0, "Werte immer verbinden"], [60, "Lücke ab 1 min zeigen"], [900, "Lücke ab 15 min zeigen"], [3600, "Lücke ab 1 h zeigen"], [21600, "Lücke ab 6 h zeigen"]]
      .map(([v, t]) => `<option value="${v}">${t}</option>`).join("");
    sel.value = String(gapS());
    sel.onchange = () => { localStorage.setItem(GAP_KEY, sel.value); onChange && onChange(); };
  }

  // Wirksame Lücke einer Kurve ab dem Zeitpunkt t (ms). Eine Variable, die nur alle 10 min einen Wert bekommt, hat nach
  // 1 min noch keine Lücke: o.gaps nennt je Variable den Abstand (s), ab dem ein Wert fehlt. Ohne festen Takt (null oder
  // unbekannt) zeigt „automatisch“ keine Lücke, sonst bleibt es bei mindestens 15 min. Raster der Abfrage und Verdichtung alter Werte (o.steps: [Alter, Abstand]
  // in s) zählen auch nicht als Lücke.
  function gapAt(k, t, gap, o) {
    let g = Math.max(gap, o.gaps?.[k] ?? (gap < 0 ? Infinity : 900), 2 * (o.bucket || 0));
    for (const [age, step] of o.steps || []) if (Date.now() - t > age * 1000) g = Math.max(g, 2 * step);
    return g * 1000;
  }

  // gemeinsame Zeitachse aus allen Serien.
  // Fehlende Werte = undefined (uPlot verbindet darüber), echte Lücken = null (Linie unterbrochen).
  function align(keys, series, gap = gapS(), o = {}) {
    const extra = [];
    if (gap) keys.forEach(k => { const a = series[k] || [];
      for (let i = 1; i < a.length; i++) if (a[i][0] - a[i - 1][0] > gapAt(k, a[i - 1][0], gap, o)) extra.push([k, a[i - 1][0] + 1]); });
    const ts = [...new Set([...keys.flatMap(k => (series[k] || []).map(p => p[0])), ...extra.map(e => e[1])])].sort((a, b) => a - b);
    const idx = new Map(ts.map((t, i) => [t, i]));
    const cols = keys.map(k => { const a = new Array(ts.length).fill(undefined); (series[k] || []).forEach(([t, v]) => a[idx.get(t)] = v); return a; });
    // gesamte Strecke der Lücke auf null setzen, sonst verbindet uPlot über die Zeitpunkte anderer Kurven hinweg
    extra.forEach(([k, t]) => { const col = cols[keys.indexOf(k)];
      for (let i = idx.get(t); i < col.length && col[i] === undefined; i++) col[i] = null; });
    return [ts.map(t => t / 1000), ...cols];
  }

  // einzelne Werte zwischen zwei Lücken als Punkt zeichnen (sonst unsichtbar)
  function isolated(u, si) {
    const col = u.data[si], out = [];
    const nb = (i, d) => { for (let j = i + d; j >= 0 && j < col.length; j += d) if (col[j] !== undefined) return col[j]; return null; };
    for (let i = 0; i < col.length; i++) if (col[i] != null && nb(i, -1) === null && nb(i, 1) === null) out.push(i);
    return out;
  }

  // zuletzt gültiger Wert an Position i (bis zu einer echten Lücke)
  function lastVal(col, i) {
    for (let j = i; j >= 0; j--) { const v = col[j]; if (v === null) return null; if (v !== undefined) return v; }
    return null;
  }

  // Feld neben dem Mauszeiger mit Zeit und Wert je Kurve
  function tooltip(items) {
    let tt;
    return {hooks: {
      init: u => {
        tt = document.createElement("div");
        tt.className = "h-tt";
        tt.style.display = "none";
        u.over.append(tt);
        u.over.addEventListener("mouseleave", () => tt.style.display = "none");
      },
      setCursor: u => {
        const i = u.cursor.idx, l = u.cursor.left;
        if (i == null || l == null || l < 0) { tt.style.display = "none"; return; }
        let rows = "";
        items.forEach((s, j) => {
          if (!u.series[j + 1].show) return;
          const val = lastVal(u.data[j + 1], i);
          rows += `<div class="r"><span class="sw" style="background:${s.color}"></span><span class="n">${escH(s.label)}</span><b>${fmtNum(val)}${val != null && s.unit ? " " + escH(s.unit) : ""}</b></div>`;
        });
        tt.innerHTML = `<div class="t">${new Date(u.data[0][i] * 1000).toLocaleString(DCI18N.locale())}</div>` + rows;
        tt.style.display = "";
        const w = tt.offsetWidth, h = tt.offsetHeight, W = u.over.clientWidth;
        const x = l + 14 + w > W ? l - w - 14 : l + 14;
        const y = Math.max(0, Math.min(u.cursor.top - h / 2, u.over.clientHeight - h));
        tt.style.transform = `translate(${x}px,${y}px)`;
      },
    }};
  }

  // Breite der Y-Achse nach dem längsten Beschriftungstext (mit Einheit), damit nichts abgeschnitten wird
  function yAxisSize(u, values, ai, cycle) {
    const ax = u.axes[ai];
    if (cycle > 1) return ax._size;
    let size = (ax.ticks.size || 0) + (ax.gap || 0) + 8;
    const longest = (values || []).reduce((a, v) => String(v).length > a.length ? String(v) : a, "");
    if (longest) { u.ctx.font = ax.font[0]; size += u.ctx.measureText(longest).width / devicePixelRatio; }
    return Math.max(40, Math.ceil(size));
  }

  /* render(box, {groups, series, start, end, bucket, gaps, steps, onZoom, onReset, tall})
     groups: [{title, items: [{k, label, color}]}] – eine Karte pro Gruppe
     Rückgabe: Liste der uPlot-Objekte */
  // Linien-Diagramme zeichnen, je Gruppe eine Karte. Gibt die uPlot-Objekte zurück: Der Aufrufer muss sie vor dem
  // nächsten Zeichnen mit destroy() freigeben.
  function render(box, o) {
    box.innerHTML = "";
    const plots = [];
    const width = Math.max(300, box.clientWidth - 30);
    const ink = css("--muted") || "#666", grid = css("--line") || "#e3e6ea";
    o.groups.forEach(g => {
      const card = document.createElement("div");
      card.className = "card chart-card";
      if (g.title) card.innerHTML = `<h3>${escH(g.title)}</h3>`;
      box.append(card);
      const data = align(g.items.map(s => s.k), o.series, gapS(), o);
      if (!data[0].length) { card.insertAdjacentHTML("beforeend", `<p class="muted">Keine Daten im gewählten Zeitraum.</p>`); return; }
      // gemeinsame Einheit aller Kurven der Karte -> an der Y-Achse anzeigen
      const units = [...new Set(g.items.map(s => s.unit || ""))], yUnit = units.length === 1 ? units[0] : "";
      const withUnit = (v, s) => v == null || v === "–" || !s.unit ? v : v + " " + s.unit;
      const opts = {
        width, height: o.groups.length > 1 ? 220 : 380,
        cursor: {drag: {x: true, y: false}, points: {size: 8}},
        legend: {show: true, live: true},
        scales: {x: {time: true, min: o.start, max: o.end}},
        axes: [
          {stroke: ink, grid: {stroke: grid, width: 1}, ticks: {stroke: grid}, space: 80, size: 54,
           // Datum und Uhrzeit zweizeilig, damit lange Formate (z. B. englisch mit AM/PM) nicht überlappen
           values: (u, vals) => { const span = (u.scales.x.max - u.scales.x.min), L = DCI18N.locale();
             return vals.map(v => { const dt = new Date(v * 1000);
               const tm = dt.toLocaleTimeString(L, {hour: "2-digit", minute: "2-digit"});
               if (span <= 2 * 86400) return tm;
               const dd = dt.toLocaleDateString(L, {day: "2-digit", month: "2-digit"});
               return span < 10 * 86400 ? dd + "\n" + tm : dd; }); }},
          {stroke: ink, grid: {stroke: grid, width: 1}, ticks: {stroke: grid}, size: yAxisSize,
           values: (u, vals) => vals.map(v => yUnit ? fmtNum(v) + " " + yUnit : fmtNum(v))},
        ],
        series: [
          {label: "Zeit", value: (u, v) => v == null ? "–" : new Date(v * 1000).toLocaleString(DCI18N.locale())},
          ...g.items.map(s => ({label: s.label, stroke: s.color, width: 2, spanGaps: false, points: {show: true, size: 6, filter: isolated},
                                value: (u, v, si, i) => withUnit(fmtNum(i == null ? v : lastVal(u.data[si], i)), s)})),
        ],
        plugins: [tooltip(g.items)],
        hooks: {setSelect: [u => {
          if (u.select.width > 5 && o.onZoom) {
            const a = u.posToVal(u.select.left, "x"), b = u.posToVal(u.select.left + u.select.width, "x");
            u.setSelect({width: 0, height: 0}, false);
            o.onZoom(a, b);
          }
        }]},
      };
      const p = new uPlot(opts, data, card);
      if (o.onReset) p.over.ondblclick = o.onReset;
      plots.push(p);
    });
    return plots;
  }

  // Name als CSV-Zelle: Trennzeichen in Anführungszeichen, und ein Hochkomma vor allem, was das Tabellenprogramm sonst
  // als Formel ausführt.
  function csvCell(s) {
    s = String(s);
    if (/^[=+\-@\t\r]/.test(s)) s = "'" + s;
    return /[;"\r\n]/.test(s) ? '"' + s.replaceAll('"', '""') + '"' : s;
  }

  // Angezeigte Werte als CSV: Semikolon und BOM, damit Excel Spalten und Umlaute richtig erkennt.
  function csv(filename, head, keys, series) {
    const data = align(keys, series, 0);
    const rows = data[0].map((t, i) => [new Date(t * 1000).toISOString(), ...keys.map((_, j) => data[j + 1][i] ?? "")].join(";"));
    const blob = new Blob(["﻿" + head.map(csvCell).join(";") + "\n" + rows.join("\n")], {type: "text/csv"});
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob); a.download = filename; a.click();
  }


  // ---------- Verbrauch je Zeitraum (Zähler) als Balken ----------
  // bars: {k: [[von_s, bis_s, verbrauch, stand_von, stand_bis], ...]}
  function periodLabel(a, period, long) {
    const d = new Date(a * 1000), L = DCI18N.locale();
    if (period === "stunde") return (long ? d.toLocaleDateString(L, {day: "2-digit", month: "2-digit"}) + " " : "") + d.toLocaleTimeString(L, {hour: "2-digit", minute: "2-digit"});
    if (period === "tag") return d.toLocaleDateString(L, long ? {weekday: "short", day: "2-digit", month: "2-digit", year: "numeric"} : {day: "2-digit", month: "2-digit"});
    if (period === "woche") return d.toLocaleDateString(L, {day: "2-digit", month: "2-digit", ...(long ? {year: "numeric"} : {})});
    if (period === "monat") return d.toLocaleDateString(L, {month: long ? "long" : "short", year: "numeric"});
    return d.getMonth() === 0 && d.getDate() === 1 ? String(d.getFullYear())
      : d.toLocaleDateString(L, {day: "2-digit", month: "2-digit", year: "numeric"});
  }

  // Verbrauch als Balken, Aufbau und Rückgabe wie render.
  function renderBars(box, o) {
    box.innerHTML = "";
    const plots = [];
    const width = Math.max(300, box.clientWidth - 30);
    const ink = css("--muted") || "#666", grid = css("--line") || "#e3e6ea";
    o.groups.forEach(g => {
      const card = document.createElement("div");
      card.className = "card chart-card";
      if (g.title) card.innerHTML = `<h3>${escH(g.title)}</h3>`;
      box.append(card);
      const first = o.bars[g.items[0].k] || [];
      if (!first.length || g.items.every(s => (o.bars[s.k] || []).every(b => b[2] == null))) {
        card.insertAdjacentHTML("beforeend", `<p class="muted">Keine Daten im gewählten Zeitraum.</p>`); return;
      }
      const xs = first.map(b => (b[0] + b[1]) / 2);
      const cols = g.items.map(s => { const m = new Map((o.bars[s.k] || []).map(b => [b[0], b[2]])); return first.map(b => m.get(b[0]) ?? null); });
      const n = g.items.length, two = n === 2;
      const unit = s => s.unit ? " " + s.unit : "";
      const minGap = 70;
      const opts = {
        width, height: o.groups.length > 1 ? 240 : 380,
        cursor: {drag: {x: false, y: false}, points: {show: false}},
        legend: {show: n > 1, live: false},
        scales: {x: {time: true, range: () => [first[0][0], first[first.length - 1][1]]}, y: {range: (u, mn, mx) => [0, mx > 0 ? mx * 1.08 : 1]}},
        axes: [
          {stroke: ink, grid: {show: false}, ticks: {stroke: grid}, size: 48,
           splits: u => { const px = u.bbox.width / devicePixelRatio / xs.length, step = Math.max(1, Math.ceil(minGap / Math.max(px, 1)));
             return xs.filter((_, i) => i % step === 0); },
           values: (u, vals) => vals.map(v => { const i = xs.indexOf(v); return i < 0 ? "" : periodLabel(first[i][0], o.period, false); })},
          {stroke: ink, grid: {stroke: grid, width: 1}, ticks: {stroke: grid}, size: 64, values: (u, vals) => vals.map(fmtNum)},
        ],
        series: [{}, ...g.items.map((s, j) => ({label: s.label, fill: s.color, stroke: s.color, width: 0,
          paths: uPlot.paths.bars({size: [two ? 0.42 : 0.84 / n, 80], align: two ? (j === 0 ? -1 : 1) : 0, gap: 1}),
          points: {show: false}, value: (u, v) => v == null ? "–" : fmtNum(v) + unit(s)}))],
        plugins: [{hooks: {
          init: u => { const tt = u._tt = document.createElement("div"); tt.className = "h-tt"; tt.style.display = "none"; u.over.append(tt);
            u.over.addEventListener("mouseleave", () => tt.style.display = "none"); },
          setCursor: u => {
            const tt = u._tt, l = u.cursor.left;
            if (l == null || l < 0) { tt.style.display = "none"; return; }
            const x = u.posToVal(l, "x"), i = first.findIndex(b => x >= b[0] && x < b[1]);
            if (i < 0) { tt.style.display = "none"; return; }
            let rows = "";
            g.items.forEach((s, j) => { const b = (o.bars[s.k] || [])[i];
              rows += `<div class="r"><span class="sw" style="background:${s.color}"></span><span class="n">${escH(s.label)}</span><b>${cols[j][i] == null ? "–" : fmtNum(cols[j][i]) + escH(unit(s))}</b></div>`
                + (b && b[3] != null && b[4] != null ? `<div class="r muted"><span class="n">${fmtNum(b[3])} → ${fmtNum(b[4])}</span></div>` : ""); });
            tt.innerHTML = `<div class="t">${escH(periodLabel(first[i][0], o.period, true))}</div>` + rows;
            tt.style.display = "";
            const w = tt.offsetWidth, W = u.over.clientWidth;
            tt.style.transform = `translate(${l + 14 + w > W ? l - w - 14 : l + 14}px,${Math.max(0, u.cursor.top - tt.offsetHeight / 2)}px)`;
          }}}],
      };
      plots.push(new uPlot(opts, [xs, ...cols], card));
      // Tabelle: Verbrauch und Zählerstand am Beginn/Ende jedes Zeitraums (Ablesung zum Stichtag)
      const rowsHtml = first.map((b, i) => `<tr><td>${escH(periodLabel(b[0], o.period, true))}</td>${g.items.map((s, j) => { const x = (o.bars[s.k] || [])[i] || [];
        return `<td><b>${x[2] == null ? "–" : fmtNum(x[2])}</b></td><td class="muted">${x[3] == null ? "–" : fmtNum(x[3])}</td><td class="muted">${x[4] == null ? "–" : fmtNum(x[4])}</td>`; }).join("")}</tr>`).reverse().join("");
      const sums = cols.map(c => c.reduce((a, v) => a + (v || 0), 0));
      card.insertAdjacentHTML("beforeend", `<details><summary class="help">Tabelle: Verbrauch und Zählerstände</summary><div class="tablewrap"><table class="bar-tab">
        <thead><tr><th>Zeitraum</th>${g.items.map(s => `<th>${escH(s.label)}${escH(unit(s))}</th><th>Stand Beginn</th><th>Stand Ende</th>`).join("")}</tr></thead>
        <tbody><tr><td><b>Summe</b></td>${sums.map(x => `<td><b>${fmtNum(x)}</b></td><td></td><td></td>`).join("")}</tr>${rowsHtml}</tbody></table></div></details>`);
    });
    return plots;
  }

  // Balken als CSV, zusätzlich mit den Zählerständen am Anfang und Ende jedes Zeitraums.
  function csvBars(filename, items, bars, period) {
    const head = ["von", "bis", ...items.flatMap(s => [`${s.name} verbrauch`, `${s.name} stand_von`, `${s.name} stand_bis`])];
    const first = bars[items[0].k] || [];
    const rows = first.map((b, i) => [new Date(b[0] * 1000).toISOString(), new Date(b[1] * 1000).toISOString(),
      ...items.flatMap(s => { const x = (bars[s.k] || [])[i] || []; return [x[2] ?? "", x[3] ?? "", x[4] ?? ""]; })].join(";"));
    const blob = new Blob(["\ufeff" + head.map(csvCell).join(";") + "\n" + rows.join("\n")], {type: "text/csv"});
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob); a.download = filename; a.click();
  }

  // Auswahl Verlauf/Verbrauch: value "" = Kurve, sonst Zeitraum je Balken
  const MODES = [["", "Verlauf (Kurve)"], ["stunde", "Verbrauch je Stunde"], ["tag", "Verbrauch je Tag"], ["woche", "Verbrauch je Woche"],
                 ["monat", "Verbrauch je Monat"], ["jahr", "Verbrauch je Jahr"]];
  const MODE_RANGE = {stunde: 86400, tag: 2592000, woche: 31536000, monat: 31536000, jahr: 157680000};

  return {PAL_LIGHT, PAL_DARK, dark, pal, fmtDur, fmtNum, align, render, renderBars, csv, csvBars, gapSelect, MODES, MODE_RANGE};
})();
