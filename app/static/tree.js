"use strict";
// Gerätebaum für alle Seiten: Ordner aus den Pfaden der Verbindungen aufbauen und Variablen darin auswählen. Nutzt
// `esc` und `$` der jeweiligen Seite (app.js bzw. dashboard.js), aber erst beim Aufruf.
const byName = new Intl.Collator(undefined, {numeric: true, sensitivity: "base"}).compare;   // Halle 2 vor Halle 10

// Liefert {path, dirs: [Ordner …], items, all}; all enthält auch alles aus den Unterordnern.
function folderTree(items) {
  const node = path => ({path, dirs: new Map(), items: [], all: []});
  const root = node([]);
  for (const it of items) {
    let n = root;
    n.all.push(it);
    for (const name of it.folder || []) {
      if (!n.dirs.has(name)) n.dirs.set(name, node([...n.path, name]));
      n = n.dirs.get(name);
      n.all.push(it);
    }
    n.items.push(it);
  }
  const sort = n => { n.dirs = [...n.dirs.values()].sort((x, y) => byName(x.path.at(-1), y.path.at(-1))); n.dirs.forEach(sort); return n; };
  return sort(root);
}
const inFolder = (path, dir) => dir.every((n, i) => (path || [])[i] === n);

// Alle Verbindungen in Baumreihenfolge, für Listen, die nicht verschachtelt sein können.
const treeOrder = n => [...n.dirs.flatMap(treeOrder), ...n.items];

// Auswahllisten (<select class="treeSel">, je Gerät eine <optgroup data-folder>) auf ein Fenster mit Baum und Suche
// umstellen, sobald es Ordner oder mehr als 10 Geräte gibt. Das <select> bleibt versteckt bestehen und behält den Wert,
// die Formulare lesen es deshalb wie bisher.
function treeSelects(root) {
  for (const sel of root.querySelectorAll("select.treeSel")) {
    const groups = [...sel.querySelectorAll("optgroup")];
    if (groups.length <= 10 && !groups.some(g => g.dataset.folder !== "[]")) continue;
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "treeBtn";
    btn.setAttribute("translate", "no");
    const show = () => {
      const o = sel.selectedOptions[0], g = o?.closest("optgroup");
      btn.textContent = !o ? "–" : g ? `${g.label} · ${o.textContent}` : o.textContent;
      btn.title = g ? [...JSON.parse(g.dataset.folder), g.label, o.textContent].join(" › ") : "";
    };
    btn.onclick = () => treePick(sel, () => { show(); sel.dispatchEvent(new Event("change", {bubbles: true})); btn.focus(); });
    sel.classList.add("hidden");
    sel.before(btn);   // vor dem <select>, damit ein Klick auf die Beschriftung den Knopf trifft
    show();
  }
}

const PICK_MAX = 300;   // so viele Treffer zeigt die Suche höchstens, mehr macht das Tippen zäh
function treePick(sel, done) {
  const devs = [...sel.querySelectorAll("optgroup")].map(g => ({folder: JSON.parse(g.dataset.folder), name: g.label, opts: [...g.children]}));
  const free = [...sel.children].filter(o => o.tagName === "OPTION"), cur = sel.selectedOptions[0];
  const dlg = document.createElement("dialog");   // eigenes Fenster, liegt damit über dem Formular
  dlg.className = "pickDlg";
  dlg.innerHTML = `<div class="row space"><h2>Variable wählen</h2><button type="button" class="pickX">Abbrechen</button></div>
    <input type="search" placeholder="Variable, Gerät oder Ordner suchen …" autocomplete="off"><div class="pickList"></div>`;
  const q = dlg.querySelector("input"), box = dlg.querySelector(".pickList");
  const fkey = path => JSON.stringify(path), dkey = d => "d" + devs.indexOf(d);
  // Zu Beginn ist nur der Weg zur gewählten Variable offen
  const open = new Set(), at = devs.find(d => d.opts.includes(cur));
  if (at) { at.folder.forEach((_, i) => open.add(fkey(at.folder.slice(0, i + 1)))); open.add(dkey(at)); }
  const pad = d => `style="padding-left:${6 + d * 16}px"`;
  const draw = () => {
    const words = q.value.trim().toLowerCase().split(/\s+/).filter(Boolean);
    let left = PICK_MAX, hits = 0;
    const list = !words.length ? devs.map(d => ({...d, key: dkey(d)})) : devs.map(d => {
      const where = [...d.folder, d.name].join(" ").toLowerCase() + " ";
      const opts = d.opts.filter(o => { const t = where + o.textContent.toLowerCase(); return words.every(w => t.includes(w)); });
      hits += opts.length;
      const part = opts.slice(0, left);
      left -= part.length;
      return {...d, key: dkey(d), opts: part};
    }).filter(d => d.opts.length);
    const head = (key, name, n, depth, cls) => { const on = words.length || open.has(key);
      return `<button type="button" class="pickHead ${cls}" data-k="${esc(key)}" aria-expanded="${!!on}" ${pad(depth)}><span class="arrow">${on ? "▾" : "▸"}</span> <span translate="no">${esc(name)}</span> <small>${n}</small></button>`; };
    const opt = (o, depth) => `<button type="button" class="pickOpt${o === cur ? " sel" : ""}" data-i="${o.index}" translate="no" ${pad(depth)}>${esc(o.textContent)}</button>`;
    const shown = key => words.length || open.has(key);
    const level = (n, d) => n.dirs.map(x => head(fkey(x.path), x.path.at(-1), x.all.length, d, "dir") + (shown(fkey(x.path)) ? level(x, d + 1) : "")).join("")
      + n.items.map(c => head(c.key, c.name, c.opts.length, d, "dev") + (shown(c.key) ? c.opts.map(o => opt(o, d + 1)).join("") : "")).join("");
    box.innerHTML = (words.length ? "" : free.map(o => opt(o, 0)).join("")) + (level(folderTree(list), 0) || `<p class="muted">Keine Treffer</p>`)
      + (hits > PICK_MAX ? `<p class="muted">${`Nur die ersten ${PICK_MAX} Treffer, bitte genauer suchen.`}</p>` : "");
  };
  q.oninput = draw;
  box.onclick = e => {
    const b = e.target.closest("button");
    if (!b) return;
    if (b.dataset.i != null) { sel.selectedIndex = +b.dataset.i; dlg.close(); return done(); }
    if (q.value.trim()) return;   // beim Suchen ist alles offen
    const k = b.dataset.k;
    open.has(k) ? open.delete(k) : open.add(k);
    draw();
    [...box.querySelectorAll(".pickHead")].find(x => x.dataset.k === k)?.focus();
  };
  dlg.querySelector(".pickX").onclick = () => dlg.close();
  dlg.onclose = () => dlg.remove();
  document.body.append(dlg);
  draw();
  dlg.showModal();
  box.querySelector(".pickOpt.sel")?.scrollIntoView({block: "center"});
}
