"use strict";
// Hauptseite der Oberfläche: Verbindungen, Datenbanken, Benachrichtigung, Sicherungen und Updates. Die Helfer hier
// oben (`$`, `esc`, `api`, `openDialog` …) nutzen auch alarms.js, history.js, users.js usw. mit. Deutsche Texte
// sind zugleich die Schlüssel für die Übersetzung in lang/*.json: Ändert sich ein Text, muss er dort mitgeändert
// werden.
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
// Alles, was aus Eingaben oder vom Gerät kommt, muss vor innerHTML hier durch (Schutz vor eingeschleustem HTML).
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));

// Alle Aufrufe ans Backend. Den Kopf X-DC verlangt der Server als CSRF-Schutz. Abgelaufene Sitzung (401) führt zur
// Anmeldung, Fehlertexte vom Server kommen als Error zurück.
async function api(path, opts = {}) {
  const r = await fetch(path, {headers: {"Content-Type": "application/json", "X-DC": "1"}, ...opts,
    body: opts.body !== undefined ? JSON.stringify(opts.body) : undefined});
  if (r.status === 401 && !path.startsWith("/api/auth/")) { location.href = "/login?next=" + encodeURIComponent(location.pathname); throw new Error("Bitte anmelden"); }
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.detail ? (typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail)) : r.statusText);
  return data;
}

// Link zum Herunterladen als XML/TXT (auch fürs Änderungsprotokoll). Die Adresse entsteht erst beim Klick, damit sie
// zum aktuellen Filter und zur Sprache passt.
function exportLink(a, url, format, filter) {
  a.href = `${url}?format=${format}`;
  a.onclick = () => {
    const p = filter ? filter() : new URLSearchParams();
    p.set("format", format);
    p.set("lang", window.DCI18N ? DCI18N.lang() : "de");
    try { p.set("tz", Intl.DateTimeFormat().resolvedOptions().timeZone || ""); } catch (e) { /* dann Ortszeit des Servers */ }
    a.href = `${url}?${p}`;
  };
}

// Gemeinsamer Zustand der Seite: geladene Stammdaten (PLUGINS, CONNS, TTYPES, TARGETS, DTPL), laufender Status
// (STATUS, TSTATUS) und die Auswahl in den Listen (SEL, TSEL).
let PLUGINS = {}, CONNS = [], STATUS = {}, SEL = null, TTYPES = {}, TARGETS = [], TSTATUS = {}, TSEL = null, DTPL = {items: [], builtin: []};

// ---------- Tabs ----------
$$(".tab[data-view]").forEach(b => b.onclick = () => {
  $$(".tab[data-view]").forEach(x => x.classList.toggle("active", x === b));
  $$(".view").forEach(v => v.classList.toggle("hidden", v.id !== "view-" + b.dataset.view));
  if (b.dataset.view === "targets") loadTargets();
  if (b.dataset.view === "notify") loadNotify();
  if (b.dataset.view === "history" && window.loadHistory) loadHistory();
  if (b.dataset.view === "users" && window.loadUsers) loadUsers();
  if (b.dataset.view === "backup") { loadBackups(); loadRemoteBackup(); }
  if (b.dataset.view === "diag" && window.loadDiag) loadDiag();
  if (b.dataset.view === "reports" && window.loadReports) loadReports();
});

// ---------- Formularfelder aus Plugin-Schema ----------
// Baut ein Eingabefeld aus der Beschreibung des Plugins (base.Field). Neue Verbindungstypen brauchen dadurch keine
// eigene Oberfläche.
function fieldHtml(f, value) {
  const v = value ?? f.default ?? "";
  const help = f.help ? `<span class="help">${esc(f.help)}</span>` : "";
  const req = f.required ? " required" : "";
  let input;
  if (f.type === "select") {
    input = `<select name="${f.key}">${f.options.map(o => `<option${o == v ? " selected" : ""}>${esc(o)}</option>`).join("")}</select>`;
  } else if (f.type === "textarea") {
    input = `<textarea name="${f.key}" rows="4"${req} spellcheck="false">${esc(v)}</textarea>`;
  } else if (f.type === "bool") {
    input = `<input type="checkbox" name="${f.key}"${v ? " checked" : ""}>`;
  } else {
    const t = f.type === "number" ? "number\" step=\"any" : f.type === "password" ? "password" : "text";
    input = `<input type="${t}" name="${f.key}" value="${esc(v)}"${req} autocomplete="${f.type === "password" ? "new-password" : "off"}" data-lpignore="true">`;
  }
  return `<label>${esc(f.label)}${f.required ? " *" : ""}${input}${help}</label>`;
}

// Gegenstück zu fieldHtml: Formularwerte passend zum Feldtyp einlesen; leere Zahl wird null.
function readFields(form, fields) {
  const out = {};
  for (const f of fields) {
    const el = form.elements[f.key];
    if (!el) continue;
    if (f.type === "bool") out[f.key] = el.checked;
    else if (f.type === "number") out[f.key] = el.value === "" ? null : Number(el.value);
    else out[f.key] = el.value;
  }
  return out;
}

// Tags stehen im Formular als Text „schlüssel=wert, …“, gespeichert werden sie als Objekt.
const tagsToStr = t => Object.entries(t || {}).map(([k, v]) => `${k}=${v}`).join(", ");
const strToTags = s => Object.fromEntries(s.split(",").map(x => x.trim()).filter(Boolean).map(x => x.split("=").map(y => y.trim())).filter(p => p.length === 2 && p[0]));

// Felder, die jede Verbindung hat, unabhängig vom Plugin. Namen mit „_“, damit sie nie mit Plugin-Feldern
// kollidieren.
function commonConnFields(c) {
  return `
  <label>Name *<input name="_name" value="${esc(c.name)}" required></label>
  <div class="full"><span class="lbl">Ordner</span>${folderFields(c.folder)}
    <span class="help">Sortiert die Verbindungen als Baum, von oben nach unten bis zu vier Ebenen. Leer = ohne Ordner. Messwerte und Tabellen bleiben, wie sie sind.</span></div>
  <label>Abfrageintervall (s)<input name="_interval" type="number" step="0.1" min="0.1" value="${esc(c.interval_s ?? 5)}"></label>
  <label>Measurement / Tabelle<input name="_measurement" value="${esc(c.measurement)}" placeholder="Standard: Verbindungsname"><span class="help">InfluxDB-Measurement. Bei SQL mit „Eigene Tabelle je Measurement“ der Tabellenname (fehlt sie, wird sie angelegt).</span></label>
  <label>Tags<input name="_tags" value="${esc(tagsToStr(c.tags))}" placeholder="standort=keller, anlage=pv"></label>
  <div class="full"><span class="lbl">Schreiben nach</span><div class="row">${TARGETS.map(t =>
    `<label class="inline"><input type="checkbox" name="_target" value="${t.id}"${(c.targets || []).includes(t.id) ? " checked" : ""}> ${esc(t.name)}${t.enabled ? "" : " (inaktiv)"}</label>`).join("")
    || `<span class="muted">Noch keine Datenbank angelegt (Reiter „Datenbanken“).</span>`}</div>
    <span class="help">Nichts angehakt = in alle aktiven Datenbanken schreiben.</span></div>
  <div class="full"><label class="inline"><input type="checkbox" name="_status"${c.record_status ? " checked" : ""}> Verbindungsstatus aufzeichnen</label>
    <span class="help">Eigene Variable in denselben Datenbanken: 1 = gelesen, 0 = Lesen nicht möglich. So lässt sich im Verlauf ein Ausfall des Geräts von einem Ausfall der Datenbank unterscheiden. Fehlt auch der Status, lief die Verbindung nicht.</span></div>
  ${writeFields(c.write || {}, false)}`;
}
const readTargets = form => $$("input[name=_target]:checked", form).map(i => +i.value);

// Schreibmodus: immer oder nur bei Änderung (Totzone + Pflicht-Schreiben)
function writeFields(w, isVar) {
  const opts = isVar ? [["", "wie Verbindung"], ["immer", "jede Abfrage"], ["aenderung", "nur bei Änderung"]]
                     : [["immer", "jede Abfrage"], ["aenderung", "nur bei Änderung"]];
  const mode = w.mode || (isVar ? "" : "immer");
  return `<label>Schreiben<select name="_wmode">${opts.map(([k, l]) => `<option value="${k}"${k === mode ? " selected" : ""}>${l}</option>`).join("")}</select>
      <span class="help">„nur bei Änderung“ spart Speicher bei langsam veränderlichen Werten</span></label>
    <label>Totzone<input name="_wdead" type="number" step="any" min="0" value="${esc(w.deadband)}" placeholder="${isVar ? "wie Verbindung" : "0 = jede Änderung"}">
      <span class="help">Geschrieben wird erst, wenn sich der Wert um mehr als diesen Betrag ändert (z. B. 0,5 °C)</span></label>
    <label>Spätestens schreiben nach (s)<input name="_wbeat" type="number" step="1" min="0" value="${esc(w.heartbeat_s)}" placeholder="${isVar ? "wie Verbindung" : "600"}">
      <span class="help">Pflicht-Schreiben, damit im Verlauf keine Lücken entstehen. 0 = nie</span></label>
    <label class="full">Aufzeichnen nur wenn<input name="_wcond" maxlength="1000" value="${esc(w.condition || "")}" placeholder="${isVar ? "wie Verbindung" : "leer = immer"}">
      <span class="help">${isVar ? "Ersetzt die Bedingung der Verbindung. 1 = immer aufzeichnen."
        : "Bedingung in Formel-Syntax, z. B. status == \"printing\" oder [PV/PAC] > 50, mehrere mit and(…) / or(…). Live-Werte, Alarme und Zähler laufen weiter, nur das Schreiben in die Datenbank entfällt. Fehlt ein Wert, wird nicht aufgezeichnet."}</span></label>`;
}
// Leere Felder werden weggelassen, damit bei Variablen die Einstellung der Verbindung gilt.
function readWrite(form) {
  const w = {}, m = form.elements._wmode.value, d = form.elements._wdead.value, b = form.elements._wbeat.value;
  if (m) w.mode = m;
  if (d !== "") w.deadband = Number(d);
  if (b !== "") w.heartbeat_s = Number(b);
  const cnd = form.elements._wcond.value.trim();
  if (cnd) w.condition = cnd;
  return w;
}

// ---------- Verbindungen ----------
// Stammdaten neu laden und alles neu zeichnen, nach jeder Änderung an Verbindungen oder Variablen.
async function loadAll() {
  const [plugins, conns, ttypes, tgs] = await Promise.all([api("/api/plugins"), api("/api/connections"), api("/api/target-types"), api("/api/targets")]);
  TTYPES = Object.fromEntries(ttypes.map(t => [t.type_id, t]));
  TARGETS = tgs;
  PLUGINS = Object.fromEntries(plugins.map(p => [p.type_id, p]));
  CONNS = conns;
  await loadTemplates();
  renderList();
  if (SEL) renderDetail();
}

// Text und Farbe zum Zustand einer Verbindung. Verbunden, aber mit Fehlermeldung (z. B. einzelne Variable) =
// Warnung.
function stateBadge(st) {
  if (!st || !st.running) return ["gestoppt", ""];
  if (st.state === "verbunden" && !st.error) return ["verbunden", "ok"];
  if (st.state === "verbunden") return ["Warnung", "warn"];
  if (st.state === "fehler") return ["Fehler", "err"];
  return [st.state, "warn"];
}

// ---------- Gerätebaum ----------
// Ordner stehen nur als Pfad (Liste mit bis zu 4 Namen) an den Verbindungen, der Baum entsteht hier. Ein Ordner ohne
// Verbindung verschwindet damit von selbst. Auch der Verlauf baut seine Liste so auf.
const FOLDER_LEVELS = ["Ebene 1, z. B. Standort", "Ebene 2, z. B. Halle", "Ebene 3, z. B. Linie", "Ebene 4, z. B. Anlage"];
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

// Vier Eingaben für den Ordner. Die Vorschläge kommen aus den vorhandenen Ordnern, passend zu den Ebenen darüber.
let FOLDER_LISTS = 0;
const folderFields = path => `<div class="folderIn">${FOLDER_LEVELS.map((l, i) => { const id = `folderList${FOLDER_LISTS++}`;
  return `<input name="_folder" value="${esc((path || [])[i])}" maxlength="60" autocomplete="off" placeholder="${l}" title="${l}" list="${id}"><datalist id="${id}"></datalist>`; }).join("")}</div>`;
const readFolder = form => { const p = $$("input[name=_folder]", form).map(i => i.value.trim()); while (p.length && !p.at(-1)) p.pop(); return p; };
document.addEventListener("focusin", e => {
  if (e.target.name !== "_folder") return;
  const all = $$("input[name=_folder]", e.target.parentElement), lvl = all.indexOf(e.target), dir = all.slice(0, lvl).map(i => i.value.trim());
  const names = new Set(CONNS.filter(c => inFolder(c.folder, dir)).map(c => (c.folder || [])[lvl]).filter(Boolean));
  e.target.list.innerHTML = [...names].sort(byName).map(n => `<option value="${esc(n)}"></option>`).join("");
});

// Zugeklappte Ordner, im Browser gemerkt.
let FCLOSED;
try { FCLOSED = new Set(JSON.parse(localStorage.getItem("dc.connClosed") || "[]")); } catch (e) { FCLOSED = new Set(); }
const saveFolders = () => { try { localStorage.setItem("dc.connClosed", JSON.stringify([...FCLOSED])); } catch (e) { /* kein Speicher */ } };
// Ordner der Verbindung aufklappen, damit eine neue oder verschobene auch zu sehen ist.
function revealConn(id) {
  const p = CONNS.find(c => c.id === id)?.folder || [];
  p.forEach((_, i) => FCLOSED.delete(JSON.stringify(p.slice(0, i + 1))));
  saveFolders();
}

// MULTI = Mehrfachauswahl ist an, MSEL = Ids der angehakten Verbindungen. CDRAG = was gerade gezogen wird.
let MULTI = false, MSEL = new Set(), CDRAG = null, LISTHTML = null;
// Verbindungen, auf die der Suchtext passt (Name, Typ oder Ordner).
function shownConns() {
  const q = $("#connFilter").value.trim().toLowerCase();
  return !q ? CONNS : CONNS.filter(c => [c.name, PLUGINS[c.type]?.label || c.type, (c.folder || []).join(" › ")].some(t => t.toLowerCase().includes(q)));
}
function renderList() {
  if (CDRAG) return;   // Neuzeichnen würde das Ziehen abbrechen
  for (const id of [...MSEL]) if (!CONNS.some(c => c.id === id)) MSEL.delete(id);
  const filtering = !!$("#connFilter").value.trim();
  const pad = d => d ? ` style="margin-left:${d * 12}px"` : "";
  const row = (c, d) => {
    const [txt, cls] = stateBadge(STATUS[c.id]);
    const box = MULTI ? `<input type="checkbox" class="csel"${MSEL.has(c.id) ? " checked" : ""}> ` : "";
    return `<li data-id="${c.id}" draggable="true"${pad(d)} class="${c.id === SEL && !MULTI ? "sel" : ""}"><span>${box}<span translate="no">${esc(c.name)}</span><br><small>${esc(PLUGINS[c.type]?.label || c.type)}</small></span><span class="badge ${cls}" title="${esc(STATUS[c.id]?.running ? (STATUS[c.id].error || "OK") : "")}">${txt}</span></li>`;
  };
  // Störungen stehen auch am Ordner, sonst wären sie im zugeklappten Zustand unsichtbar.
  const dir = (n, d) => {
    const key = JSON.stringify(n.path), open = filtering || !FCLOSED.has(key);
    const cnt = k => n.all.filter(c => stateBadge(STATUS[c.id])[1] === k).length, err = cnt("err"), warn = cnt("warn");
    const on = n.all.filter(c => MSEL.has(c.id)).length;
    return `<li class="folder" data-folder="${esc(key)}" draggable="true"${pad(d)}>${MULTI ? `<input type="checkbox" class="fsel"${on === n.all.length ? " checked" : ""}${on && on < n.all.length ? ` data-part="1"` : ""}>` : ""}
      <button type="button" class="ftoggle" aria-expanded="${open}"><span class="arrow">${open ? "▾" : "▸"}</span> <span translate="no">${esc(n.path.at(-1))}</span> <small>${n.all.length}</small></button>
      ${err ? `<span class="badge err" title="Fehler">${err}</span>` : ""}${warn ? `<span class="badge warn" title="Warnung">${warn}</span>` : ""}
      <button type="button" class="fedit" title="Ordner umbenennen oder verschieben">✎</button></li>` + (open ? level(n, d + 1) : "");
  };
  const level = (n, d) => n.dirs.map(x => dir(x, d)).join("") + n.items.map(c => row(c, d)).join("");
  const shown = shownConns(), hasFolders = CONNS.some(c => (c.folder || []).length);
  const html = (shown.length ? level(folderTree(shown), 0) : `<li class="muted">${CONNS.length ? "Keine Treffer" : "Noch keine Verbindungen"}</li>`)
    + (hasFolders ? `<li class="rootdrop">Hierher ziehen: ohne Ordner</li>` : "");
  // Der Status kommt alle 2 s: nur neu zeichnen, wenn sich etwas geändert hat.
  if (html !== LISTHTML) {
    $("#connList").innerHTML = LISTHTML = html;
    $$("#connList [data-part]").forEach(i => i.indeterminate = true);
  }
  $("#connFold").classList.toggle("hidden", !hasFolders);
  $("#connMulti").textContent = MULTI ? "Mehrfachauswahl beenden" : "Mehrere auswählen";
  $("#connBulkBar").classList.toggle("hidden", !MULTI);
  $("#connBulkCount").textContent = `${MSEL.size} ausgewählt`;
}

$("#connList").onclick = e => {
  const li = e.target.closest("li"), f = li?.dataset.folder;
  if (f) {
    if (e.target.closest(".fedit")) return folderDialog(JSON.parse(f));
    if (e.target.classList.contains("fsel")) {
      // Mit Suchtext zählen nur die angezeigten Verbindungen
      const ids = shownConns().filter(c => inFolder(c.folder, JSON.parse(f))).map(c => c.id), all = ids.every(i => MSEL.has(i));
      ids.forEach(i => all ? MSEL.delete(i) : MSEL.add(i));
    } else if (!$("#connFilter").value.trim()) {
      FCLOSED.has(f) ? FCLOSED.delete(f) : FCLOSED.add(f);
      saveFolders();
    }
    LISTHTML = null; renderList();
    $$("#connList li.folder").find(x => x.dataset.folder === f)?.querySelector(e.target.classList.contains("fsel") ? ".fsel" : ".ftoggle")?.focus();
    return;
  }
  const id = +li?.dataset.id;
  if (!id) return;
  if (MULTI) { MSEL.has(id) ? MSEL.delete(id) : MSEL.add(id); LISTHTML = null; renderList(); return; }
  SEL = id; renderList(); renderDetail();
};
$("#connFilter").oninput = () => renderList();
$("#connOpenAll").onclick = () => { FCLOSED.clear(); saveFolders(); renderList(); };
$("#connCloseAll").onclick = () => {
  CONNS.forEach(c => (c.folder || []).forEach((_, i) => FCLOSED.add(JSON.stringify(c.folder.slice(0, i + 1)))));
  saveFolders(); renderList();
};

function folderDialog(path) {
  const n = CONNS.filter(c => inFolder(c.folder, path)).length;
  openDialog(`<h2 class="full">Ordner umbenennen oder verschieben</h2>
    <p class="help full"><span translate="no">${esc(path.join(" › "))}</span> · <span>${n} Verbindungen</span></p>
    <div class="full">${folderFields(path)}
      <span class="help">Gilt auch für alle Unterordner. Wird die letzte Ebene geleert, rückt der Inhalt eine Ebene nach oben. Gibt es den Ordner schon, werden beide zusammengelegt.</span></div>`,
    async form => { await api("/api/connections/move-folder", {method: "POST", body: {folder: path, to: readFolder(form)}}); await loadAll(); });
}

// Ziehen mit der Maus: Verbindung (bei Mehrfachauswahl alle angehakten) oder ganzer Ordner auf einen Ordner.
const dropPath = e => { const li = e.target.closest("#connList li"); return !li || !CDRAG ? null : li.dataset.folder ? JSON.parse(li.dataset.folder) : li.classList.contains("rootdrop") ? [] : null; };
const dropOk = p => p && !(CDRAG.folder && (inFolder(p, CDRAG.folder) || (p.length === CDRAG.folder.length - 1 && inFolder(CDRAG.folder, p))));
const dropMark = el => { $$("#connList .dropto").forEach(x => x !== el && x.classList.remove("dropto")); el?.classList.add("dropto"); };
$("#connList").addEventListener("dragstart", e => {
  const li = e.target.closest?.("li");
  if (!li) return;
  const id = +li.dataset.id;
  CDRAG = li.dataset.folder ? {folder: JSON.parse(li.dataset.folder)} : {ids: MULTI && MSEL.has(id) ? [...MSEL] : [id]};
  e.dataTransfer.effectAllowed = "move";
  e.dataTransfer.setData("text/plain", "");
  setTimeout(() => CDRAG && $("#connList").classList.add("dragging"));   // erst danach, sonst bricht Chrome das Ziehen ab
});
$("#connList").addEventListener("dragover", e => {
  const ok = dropOk(dropPath(e));
  if (ok) e.preventDefault();
  dropMark(ok ? e.target.closest("li") : null);
});
$("#connList").addEventListener("drop", async e => {
  const p = dropPath(e), d = CDRAG;
  if (!dropOk(p)) return;
  e.preventDefault();
  try {
    if (d.folder) await api("/api/connections/move-folder", {method: "POST", body: {folder: d.folder, to: [...p, d.folder.at(-1)]}});
    else await api("/api/connections/bulk-update", {method: "POST", body: {ids: d.ids, set: {folder: p}}});
    CDRAG = null;
    await loadAll();
  } catch (err) { alert("Fehler: " + err.message); }
});
$("#connList").addEventListener("dragend", () => { CDRAG = null; dropMark(null); $("#connList").classList.remove("dragging"); renderList(); });

$("#connMulti").onclick = e => { e.preventDefault(); MULTI = !MULTI; MSEL.clear(); renderList(); };
// Eine Aktion auf alle angehakten Verbindungen anwenden.
async function connBulk(body) {
  if (!MSEL.size) return;
  await api("/api/connections/bulk-update", {method: "POST", body: {ids: [...MSEL], ...body}});
  await loadAll();
}
$("#cbStart").onclick = () => connBulk({action: "start"});
$("#cbStop").onclick = () => connBulk({action: "stop"});
$("#cbDel").onclick = () => { if (MSEL.size && confirm(`${MSEL.size} Verbindungen mit allen Variablen löschen?`)) connBulk({action: "delete"}).then(() => MSEL.clear()); };
$("#cbEdit").onclick = () => {
  if (!MSEL.size) return;
  openDialog(`<h2 class="full">${MSEL.size} Verbindungen gemeinsam bearbeiten</h2>
    <p class="help full">Nur ausgefüllte bzw. angehakte Felder werden geändert.</p>
    <label>Abfrageintervall (s)<input name="b_int" type="number" step="0.1" min="0.1" placeholder="unverändert"></label>
    <label>Measurement / Tabelle<input name="b_meas" placeholder="unverändert (- = Standard)"></label>
    <label>Tags hinzufügen/ändern<input name="b_tags" placeholder="z. B. standort=keller"></label>
    <label>Schreiben<select name="b_wmode"><option value="">– unverändert –</option><option value="immer">jede Abfrage</option><option value="aenderung">nur bei Änderung</option></select></label>
    <label>Totzone<input name="b_dead" type="number" step="any" min="0" placeholder="unverändert"></label>
    <label>Spätestens schreiben nach (s)<input name="b_beat" type="number" step="1" min="0" placeholder="unverändert"></label>
    <label>Aufzeichnen nur wenn<input name="b_cond" maxlength="1000" placeholder="unverändert (- = immer)"></label>
    <label>Verbindungsstatus aufzeichnen<select name="b_status"><option value="">– unverändert –</option><option value="1">an</option><option value="0">aus</option></select></label>
    <div class="full"><label class="inline"><input type="checkbox" name="b_setfolder"> In Ordner verschieben:</label>${folderFields([])}
      <span class="help">Nichts eingetragen = ohne Ordner.</span></div>
    <div class="full"><label class="inline"><input type="checkbox" name="b_settargets"> Schreiben nach ändern:</label>
      <div class="row">${TARGETS.map(t => `<label class="inline"><input type="checkbox" name="b_target" value="${t.id}"> ${esc(t.name)}</label>`).join("") || `<span class="muted">Keine Datenbanken angelegt.</span>`}</div>
      <span class="help">Nichts angehakt = in alle aktiven Datenbanken.</span></div>`,
    async form => {
      const E = form.elements, set = {};
      if (E.b_int.value !== "") set.interval_s = Number(E.b_int.value);
      if (E.b_meas.value !== "") set.measurement = E.b_meas.value === "-" ? "" : E.b_meas.value;
      if (E.b_tags.value.trim()) { set.tags = strToTags(E.b_tags.value); set.tags_merge = true; }
      if (E.b_settargets.checked) set.targets = $$("input[name=b_target]:checked", form).map(i => +i.value);
      if (E.b_setfolder.checked) set.folder = readFolder(form);
      else if (readFolder(form).length) throw new Error("„In Ordner verschieben“ ist nicht angehakt");
      const wp = {};
      if (E.b_wmode.value) wp.mode = E.b_wmode.value;
      if (E.b_dead.value !== "") wp.deadband = Number(E.b_dead.value);
      if (E.b_beat.value !== "") wp.heartbeat_s = Number(E.b_beat.value);
      const cnd = E.b_cond.value.trim();
      if (cnd) wp.condition = cnd === "-" ? null : cnd;
      if (Object.keys(wp).length) set.write_patch = wp;
      if (E.b_status.value) set.record_status = E.b_status.value === "1";
      await connBulk({action: "update", set});
    });
};

$("#newConn").onclick = () => {
  const types = Object.values(PLUGINS);
  openDialog(`<h2 class="full">Neue Verbindung</h2>
    <label class="full">Verbindungstyp<select name="_type">${types.map(p => `<option value="${p.type_id}">${esc(p.label)}</option>`).join("")}</select>
    <span class="help" id="typeDesc"></span></label>
    ${commonConnFields({})}
    <div id="typeFields" class="full grid"></div>
    <label class="full hidden" id="newTplLbl">Variablen aus eigener Gerätevorlage<select name="_dtpl"></select>
      <span class="help">Legt alle Variablen der Vorlage gleich mit an.</span></label>
    <div class="full row"><button type="button" id="newConnTest">Verbindung testen</button></div><div id="newConnDiag" class="full"></div>`,
    async form => {
      const p = PLUGINS[form.elements._type.value];
      const res = await api("/api/connections", {method: "POST", body: {
        name: form.elements._name.value, type: p.type_id, enabled: false,
        interval_s: Number(form.elements._interval.value || 5), measurement: form.elements._measurement.value,
        tags: strToTags(form.elements._tags.value), params: readFields(form, p.connection_fields), targets: readTargets(form),
        write: readWrite(form), record_status: form.elements._status.checked, folder: readFolder(form)}});
      SEL = res.id;
      const tid = form.elements._dtpl.value;
      if (tid) {
        const r = await api(`/api/connections/${res.id}/device-templates/${tid}/items`);
        await api(`/api/connections/${res.id}/variables/bulk`, {method: "POST", body: r.items.map(foundToVar)});
      }
      await loadAll();
      revealConn(res.id); renderList();
    },
    form => {
      const upd = () => {
        const p = PLUGINS[form.elements._type.value];
        $("#typeDesc").textContent = p.description;
        $("#typeFields").innerHTML = p.connection_fields.map(f => fieldHtml(f)).join("");
        const own = tplFamily(p.type_id) === "modbus" ? [] : tplsFor(p.type_id);   // Modbus: über „Gerätevorlage“
        form.elements._dtpl.innerHTML = `<option value="">keine</option>` + own.map(t => `<option value="${esc(t.id)}">${esc(t.name)} (${t.count})</option>`).join("");
        $("#newTplLbl").classList.toggle("hidden", !own.length);
      };
      form.elements._type.onchange = upd; upd();
      $("#newConnTest").onclick = async e => {
        const p = PLUGINS[form.elements._type.value];
        e.target.disabled = true;
        await DCDiag.run("/api/connections/diagnose", {type: p.type_id, params: readFields(form, p.connection_fields)}, $("#newConnDiag"));
        e.target.disabled = false;
      };
    });
};

// Rechte Seite: Einstellungen, Schaltflächen und Variablen der gewählten Verbindung.
function renderDetail() {
  const c = CONNS.find(x => x.id === SEL);
  const box = $("#connDetail");
  if (!c) { box.innerHTML = `<p class="muted">Verbindung links auswählen oder neu anlegen.</p>`; return; }
  const p = PLUGINS[c.type] || {connection_fields: [], variable_fields: []};
  box.innerHTML = "";
  box.append($("#tplConn").content.cloneNode(true));
  $(".cname", box).innerHTML = `${(c.folder || []).length ? `<small class="muted" translate="no">${esc(c.folder.join(" › "))}</small><br>` : ""}<span translate="no">${esc(c.name)}</span> – <span>${esc(p.label || c.type)}</span>`;
  const form = $(".connForm", box);
  form.innerHTML = commonConnFields(c) + p.connection_fields.map(f => fieldHtml(f, c.params[f.key])).join("") +
    `<div class="full row"><button class="primary">Einstellungen speichern</button></div>`;
  form.onsubmit = async e => {
    e.preventDefault();
    try {
      await api(`/api/connections/${c.id}`, {method: "PUT", body: {
        name: form.elements._name.value, type: c.type, enabled: c.enabled,
        interval_s: Number(form.elements._interval.value || 5), measurement: form.elements._measurement.value,
        tags: strToTags(form.elements._tags.value), params: readFields(form, p.connection_fields), targets: readTargets(form),
        write: readWrite(form), record_status: form.elements._status.checked, folder: readFolder(form)}});
      await loadAll(); revealConn(c.id); renderList(); flash(box, "Gespeichert.");
    } catch (err) { flash(box, "Fehler: " + err.message); }
  };
  if (!c.variables.length) $(".settings", box).open = true;
  $(".browseBtn", box).classList.toggle("hidden", !p.supports_browse);
  $(".startBtn", box).onclick = async () => { await api(`/api/connections/${c.id}/start`, {method: "POST"}); await refreshStatus(); await loadAll(); };
  $(".stopBtn", box).onclick = async () => { await api(`/api/connections/${c.id}/stop`, {method: "POST"}); await refreshStatus(); await loadAll(); };
  $(".delBtn", box).onclick = async () => {
    if (!confirm(`Verbindung "${c.name}" mit allen Variablen löschen?`)) return;
    await api(`/api/connections/${c.id}`, {method: "DELETE"}); SEL = null; await loadAll();
  };
  $(".testBtn", box).onclick = async e => {
    // Stufen-Test (DNS, Ping, Port, Protokoll, Testwert) mit den Werten aus dem Formular, auch ungespeichert
    e.target.disabled = true; flash(box, "");
    await DCDiag.run(`/api/connections/${c.id}/diagnose`, {params: readFields(form, p.connection_fields)}, $(".diagOut", box), c.variables);
    e.target.disabled = false;
  };
  $(".browseBtn", box).onclick = e => doBrowse(c, box, e.target);
  $(".reloadBtn", box).classList.toggle("hidden", !p.supports_reload);
  $(".reloadBtn", box).onclick = async () => {
    try { await api(`/api/connections/${c.id}/reload-symbols`, {method: "POST"}); flash(box, "Symboltabelle wird beim nächsten Lesezyklus neu geladen."); }
    catch (err) { flash(box, "Fehler: " + err.message); }
  };
  $(".etsBtn", box).classList.toggle("hidden", c.type !== "knx");
  $(".etsBtn", box).onclick = () => $(".etsFile", box).click();
  $(".etsFile", box).onchange = e => { const f = e.target.files[0]; e.target.value = ""; if (f) etsImport(c, box, f, ""); };
  $(".addVar", box).onclick = () => editVar(c);
  $(".tplSave", box).classList.toggle("hidden", !p.templates);
  $(".tplApply", box).classList.toggle("hidden", !p.templates || !tplsFor(c.type).length);
  $(".tplSave", box).onclick = () => saveTemplateDialog(c, box);
  $(".tplApply", box).onclick = () => applyTemplateDialog(c, box);
  renderVars(c, box);
  updateDetailStatus();
}

// Kurzbeschreibung einer Variable aus ihren Plugin-Feldern für die Liste.
function varDesc(v, p) {
  return p.variable_fields.map(f => v.params[f.key] !== undefined && v.params[f.key] !== "" ? (f.key === "address" ? esc(v.params[f.key]) : `<span class="muted">${esc(f.key)}=${esc(v.params[f.key])}</span>`) : "").filter(Boolean).join(" ");
}

// Variablentabelle. Werte und Zeiten trägt updateDetailStatus laufend nach, ohne die Tabelle neu zu bauen.
function renderVars(c, box) {
  const p = PLUGINS[c.type] || {variable_fields: []};
  $(".vars tbody", box).innerHTML = c.variables.map(v => `<tr data-vid="${v.id}">
    <td><input type="checkbox" class="vsel"></td>
    <td><input type="checkbox" class="venable"${v.enabled ? " checked" : ""}></td>
    <td><span translate="no">${esc(v.name)}</span>${v.scale !== 1 || v.offset !== 0 ? `<br><span class="help">×${esc(v.scale)} + ${esc(v.offset)}</span>` : ""}${v.interval_s > 0 ? `<br><span class="help">alle ${esc(v.interval_s)} s</span>` : ""}</td>
    <td>${v.kind === "status" ? `<span class="muted">Verbindungsstatus: 1 = gelesen, 0 = Lesen nicht möglich</span>` : varDesc(v, p)}</td><td class="val">–</td><td class="ts muted">–</td>
    <td><button class="vedit">Bearbeiten</button> <button class="vdel danger">✕</button></td></tr>`).join("")
    || `<tr><td colspan="7" class="muted">Noch keine Variablen. „+ Variable“ oder „Variablen suchen“.</td></tr>`;
  $$("tr[data-vid]", box).forEach(tr => {
    const v = c.variables.find(x => x.id === +tr.dataset.vid);
    $(".vedit", tr).onclick = () => editVar(c, v);
    $(".vdel", tr).onclick = async () => { if (confirm(`Variable "${v.name}" löschen?`)) { await api(`/api/variables/${v.id}`, {method: "DELETE"}); await loadAll(); } };
    $(".venable", tr).onchange = async e => { await api(`/api/variables/${v.id}`, {method: "PUT", body: {...v, enabled: e.target.checked}}); await loadAll(); };
  });
  setupBulk(c, box);
}

// ---------- Massenänderungen ----------
function setupBulk(c, box) {
  const sel = () => $$(".vsel:checked", box).map(i => +i.closest("tr").dataset.vid);
  const bar = $(".bulkBar", box), all = $(".selAll", box);
  const upd = () => {
    const n = sel().length;
    bar.classList.toggle("hidden", !n);
    $(".bulkCount", box).textContent = `${n} ausgewählt:`;
    all.checked = n > 0 && n === c.variables.length;
    all.indeterminate = n > 0 && n < c.variables.length;
  };
  $$(".vsel", box).forEach(i => i.onchange = upd);
  all.checked = false;
  all.onchange = () => { $$(".vsel", box).forEach(i => i.checked = all.checked); upd(); };
  upd();
  const run = async body => {
    const r = await api(`/api/connections/${c.id}/variables/bulk-update`, {method: "POST", body: {ids: sel(), ...body}});
    await loadAll();
    return r;
  };
  $(".bulkOn", box).onclick = () => run({set: {enabled: true}});
  $(".bulkOff", box).onclick = () => run({set: {enabled: false}});
  $(".bulkDel", box).onclick = () => { const n = sel().length; if (confirm(`${n} Variablen löschen?`)) run({delete: true}); };
  $(".bulkEdit", box).onclick = () => bulkEditDialog(c, sel());
  $(".csvExport", box).onclick = () => { location.href = `/api/connections/${c.id}/variables.csv`; };
  $(".csvImport", box).onchange = async e => {
    const f = e.target.files[0];
    if (!f) return;
    try {
      const r = await fetch(`/api/connections/${c.id}/variables.csv`, {method: "POST", body: await f.text(), headers: {"Content-Type": "text/csv", "X-DC": "1"}});
      const d = await r.json();
      if (!r.ok) throw new Error(d.detail || r.statusText);
      await loadAll();
      flash($("#connDetail"), `CSV: ${d.created} neu, ${d.updated} aktualisiert.` + (d.errors.length ? "\nFehler:\n" + d.errors.join("\n") : ""));
    } catch (err) { flash($("#connDetail"), "CSV-Import fehlgeschlagen: " + err.message); }
    e.target.value = "";
  };
}

// Mehrere Variablen gemeinsam ändern: Leere Felder bleiben unverändert, „-“ leert ein Feld.
function bulkEditDialog(c, ids) {
  const p = PLUGINS[c.type] || {variable_fields: []};
  const unchanged = `<option value="">– unverändert –</option>`;
  const paramFields = p.variable_fields.filter(f => f.type === "select" || ["unit_id"].includes(f.key));
  openDialog(`<h2 class="full">${ids.length} Variablen gemeinsam bearbeiten</h2>
    <p class="help full">Nur ausgefüllte Felder werden geändert, leere bleiben, wie sie sind.</p>
    <label>Faktor<input name="b_scale" type="number" step="any" placeholder="unverändert"></label>
    <label>Offset<input name="b_offset" type="number" step="any" placeholder="unverändert"></label>
    <label>Measurement / Tabelle<input name="b_meas" placeholder="unverändert (- = leeren)"></label>
    <label>Einheit<input name="b_unit" list="bUnitList" maxlength="16" placeholder="unverändert (- = leeren)">${unitList("bUnitList")}</label>
    <label>Tags hinzufügen/ändern<input name="b_tags" placeholder="z. B. standort=keller"></label>
    <label>Schreiben<select name="b_wmode">${unchanged}<option value="inherit">wie Verbindung</option><option value="immer">jede Abfrage</option><option value="aenderung">nur bei Änderung</option></select></label>
    <label>Totzone<input name="b_dead" type="number" step="any" min="0" placeholder="unverändert"></label>
    <label>Spätestens schreiben nach (s)<input name="b_beat" type="number" step="1" min="0" placeholder="unverändert"></label>
    <label>Abfrageintervall (s)<input name="b_int" type="number" step="0.1" min="0" max="604800" placeholder="unverändert (0 = wie Verbindung)"></label>
    <label>Aufzeichnen nur wenn<input name="b_cond" maxlength="1000" placeholder="unverändert (- = wie Verbindung)"></label>
    ${paramFields.map(f => f.type === "select"
      ? `<label>${esc(f.label)}<select name="p_${f.key}">${unchanged}${f.options.map(o => `<option>${esc(o)}</option>`).join("")}</select></label>`
      : `<label>${esc(f.label)}<input name="p_${f.key}" type="${f.type === "number" ? "number" : "text"}" placeholder="unverändert"></label>`).join("")}`,
    async form => {
      const E = form.elements, set = {}, params = {};
      if (E.b_scale.value !== "") set.scale = Number(E.b_scale.value);
      if (E.b_offset.value !== "") set.offset = Number(E.b_offset.value);
      if (E.b_meas.value !== "") set.measurement = E.b_meas.value === "-" ? "" : E.b_meas.value;
      if (E.b_unit.value.trim() !== "") set.unit = E.b_unit.value.trim() === "-" ? "" : E.b_unit.value.trim();
      if (E.b_tags.value.trim()) { set.tags = strToTags(E.b_tags.value); set.tags_merge = true; }
      if (E.b_int.value !== "") set.interval_s = Number(E.b_int.value);
      paramFields.forEach(f => { const x = E["p_" + f.key].value; if (x !== "") params[f.key] = f.type === "number" ? Number(x) : x; });
      if (Object.keys(params).length) set.params = params;
      const wm = E.b_wmode.value, dead = E.b_dead.value, beat = E.b_beat.value, cnd = E.b_cond.value.trim();
      if (wm || dead !== "" || beat !== "" || cnd) {
        set.write_patch = {};
        if (wm) set.write_patch.mode = wm === "inherit" ? null : wm;
        if (dead !== "") set.write_patch.deadband = Number(dead);
        if (beat !== "") set.write_patch.heartbeat_s = Number(beat);
        if (cnd) set.write_patch.condition = cnd === "-" ? null : cnd;
      }
      await api(`/api/connections/${c.id}/variables/bulk-update`, {method: "POST", body: {ids, set}});
      await loadAll();
    });
}


// Zähler (Strom, Wasser, Gas, Wärme): Verbrauchsauswertung und Bereinigung
const METER_KINDS = [["", "kein Zähler"], ["strom_bezug", "Strom – Bezug"], ["strom_einspeisung", "Strom – Einspeisung"],
  ["wasser", "Wasser"], ["gas", "Gas"], ["waerme", "Wärme"], ["sonstige", "sonstiger Zähler"]];
const METER_UNIT = {strom_bezug: "kWh", strom_einspeisung: "kWh", wasser: "m³", gas: "m³", waerme: "kWh", sonstige: ""};
// Vorschläge für die Einheit (frei eingebbar, max. 16 Zeichen)
const UNITS = ["W", "kW", "VA", "var", "Wh", "kWh", "MWh", "V", "A", "mA", "Hz", "%", "°C", "K", "bar", "mbar", "hPa",
  "m³", "m³/h", "l", "l/min", "l/h", "kg", "m/s", "km/h", "lx", "ppm", "s", "min", "h", "rpm", "dBm", "W/m²", "€", "ct/kWh"];
const unitList = id => `<datalist id="${id}">${UNITS.map(u => `<option value="${esc(u)}">`).join("")}</datalist>`;
// Einheit einer Variable; ältere Zähler haben sie nur in der Zähler-Einstellung.
const unitOf = v => (v && (v.unit || (v.meter && v.meter.kind ? v.meter.unit : ""))) || "";
// Formularteil „Zähler“; aufgeklappt, wenn die Variable schon ein Zähler ist.
function meterFields(m, vid) {
  m = m || {};
  const on = !!m.kind;
  return `<details class="full meterBox"${on ? " open" : ""}><summary>Zähler (Strom, Wasser, Gas, Wärme)</summary><div class="grid">
    <label>Zählerart<select name="_mkind">${METER_KINDS.map(([k, l]) => `<option value="${k}"${k === (m.kind || "") ? " selected" : ""}>${l}</option>`).join("")}</select>
      <span class="help">Als Zähler: Verbrauch je Stunde/Tag/Monat/Jahr als Balken im Verlauf, Überlauf und Zählertausch werden ausgeglichen.</span></label>
    <label>Überlauf bei<input name="_mroll" type="number" step="any" min="0" value="${m.rollover || ""}" placeholder="0 = kein Überlauf">
      <span class="help">Stand, bei dem der Zähler wieder bei 0 beginnt, z. B. 65536 (16 Bit), 4294967296 (32 Bit) oder 100000 (5 Stellen). Faktor bereits eingerechnet.</span></label>
    <label>Max. Verbrauch pro Stunde<input name="_mmax" type="number" step="any" min="0" value="${m.max_per_h || ""}" placeholder="0 = keine Prüfung">
      <span class="help">Größere Sprünge gelten als Lesefehler. Erst wenn 3 Werte hintereinander passen, wird der neue Stand übernommen (Zählertausch).</span></label>
    <label>Stichtag für Jahresverbrauch (MM-TT)<input name="_mday" value="${esc(m.stichtag || "01-01")}" pattern="(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])" placeholder="01-01">
      <span class="help">z. B. 10-01, wenn der Netzbetreiber am 1. Oktober abliest</span></label>
    <label class="inline"><input type="checkbox" name="_mzero"${m.ignore_zero === false ? "" : " checked"}> 0-Werte verwerfen (Lesefehler)</label>
    ${vid && on ? `<div class="full row"><button type="button" class="meterReset">Bereinigung neu beginnen</button>
      <span class="help">Der nächste Wert gilt wieder unverändert, z. B. nach einer falsch erkannten Zählertausch-Meldung.</span></div>` : ""}
  </div></details>`;
}
// Zählerart gewählt: passende Einheit vorschlagen, aber eine eingetragene nie überschreiben.
function meterWire(form, vid) {
  const k = form.elements._mkind, u = form.elements._unit;
  k.onchange = () => { if (!u.value && METER_UNIT[k.value]) u.value = METER_UNIT[k.value]; };
  const rb = $(".meterReset", form);
  if (rb) rb.onclick = async () => {
    if (!confirm("Bereinigung des Zählers neu beginnen?")) return;
    await api(`/api/variables/${vid}/meter-reset`, {method: "POST"});
    rb.disabled = true;
  };
}
function readMeter(form) {
  const e = form.elements;
  if (!e._mkind.value) return {kind: ""};
  return {kind: e._mkind.value, rollover: Number(e._mroll.value || 0), max_per_h: Number(e._mmax.value || 0),
          ignore_zero: e._mzero.checked, stichtag: e._mday.value.trim() || "01-01"};
}

// Der Verbindungsstatus wird nicht vom Gerät gelesen: nur Name, Einheit, Tabelle und Tags.
function editStatusVar(v) {
  openDialog(`<h2 class="full">Variable bearbeiten</h2>
    <p class="help full">Verbindungsstatus: 1 = gelesen, 0 = Lesen nicht möglich</p>
    <label>Name (Feldname in InfluxDB) *<input name="_name" value="${esc(v.name)}" required></label>
    <label>Einheit<input name="_unit" list="unitList" maxlength="16" value="${esc(unitOf(v))}">${unitList("unitList")}</label>
    <label>Measurement / Tabelle (optional)<input name="_measurement" value="${esc(v.measurement)}" placeholder="wie Verbindung"></label>
    <label>Zusätzliche Tags<input name="_tags" value="${esc(tagsToStr(v.tags))}"></label>`,
    async form => {
      const E = form.elements;
      await api(`/api/variables/${v.id}`, {method: "PUT", body: {name: E._name.value, enabled: v.enabled, unit: E._unit.value.trim(),
        measurement: E._measurement.value, tags: strToTags(E._tags.value)}});
      await loadAll();
    });
}

// Dialog zum Anlegen (ohne v) und Bearbeiten einer Variable.
function editVar(c, v) {
  const p = PLUGINS[c.type];
  if (v && v.kind === "status") return editStatusVar(v);
  v = v || {name: "", enabled: true, measurement: "", tags: {}, scale: 1, offset: 0, params: {}, meter: {}, unit: ""};
  openDialog(`<h2 class="full">${v.id ? "Variable bearbeiten" : "Neue Variable"}</h2>
    <label>Name (Feldname in InfluxDB) *<input name="_name" value="${esc(v.name)}" required></label>
    ${p.variable_fields.map(f => fieldHtml(f, v.params[f.key])).join("")}
    <label>Faktor<input name="_scale" type="number" step="any" value="${esc(v.scale)}"></label>
    <label>Offset<input name="_offset" type="number" step="any" value="${esc(v.offset)}"></label>
    <label>Einheit<input name="_unit" list="unitList" maxlength="16" value="${esc(unitOf(v))}" placeholder="z. B. W, kWh, °C">${unitList("unitList")}
      <span class="help">Erscheint in der Liste, im Verlauf, bei Alarmen und (je nach Datenbank) in den gespeicherten Daten. Faktor so wählen, dass der Wert in dieser Einheit ankommt.</span></label>
    <label>Measurement / Tabelle (optional)<input name="_measurement" value="${esc(v.measurement)}" placeholder="wie Verbindung"><span class="help">Eigene Tabelle nur für diese Variable (SQL: „Eigene Tabelle je Measurement“)</span></label>
    <label>Zusätzliche Tags<input name="_tags" value="${esc(tagsToStr(v.tags))}"></label>
    <label>Abfrageintervall (s)<input name="_interval" type="number" step="0.1" min="0" max="604800" value="${v.interval_s > 0 ? esc(v.interval_s) : ""}" placeholder="wie Verbindung (${esc(c.interval_s)} s)">
      <span class="help">Eigenes Intervall nur für diese Variable, z. B. 1 s für Leistung, 3600 s für Zählerstände. Leer = wie Verbindung</span></label>
    ${writeFields(v.write || {}, true)}
    ${meterFields(v.meter, v.id)}`,
    async form => {
      const body = {name: form.elements._name.value, enabled: v.enabled, measurement: form.elements._measurement.value,
        tags: strToTags(form.elements._tags.value), scale: Number(form.elements._scale.value || 1),
        offset: Number(form.elements._offset.value || 0), params: readFields(form, p.variable_fields), write: readWrite(form),
        meter: readMeter(form), unit: form.elements._unit.value.trim(), interval_s: Number(form.elements._interval.value || 0)};
      const addr = body.params.address;
      if (p.supports_browse && addr && (!v.id || addr !== v.params.address)) {   // z. B. S7: Adresse in der SPS bekannt?
        const chk = await api(`/api/connections/${c.id}/check-addresses`, {method: "POST", body: {params: [body.params]}}).catch(() => null);
        const msg = chk && chk.errors && chk.errors["0"];
        if (msg && !confirm(`${msg}\n\n${DCI18N.t("Trotzdem speichern?")}`)) throw new Error(DCI18N.t("Nicht gespeichert."));
      }
      if (v.id) await api(`/api/variables/${v.id}`, {method: "PUT", body});
      else await api(`/api/connections/${c.id}/variables`, {method: "POST", body});
      await loadAll();
    });
  meterWire($("#dlgForm"), v.id);
}

// ETS-Projekt hochladen. Ist es geschützt, nach dem Passwort fragen und noch einmal senden. setTimeout, weil sich
// der Passwort-Dialog erst schließen muss, bevor es weitergeht.
async function etsImport(c, box, file, pw) {
  flash(box, `Lese ${file.name} …`);
  const r = await fetch(`/api/connections/${c.id}/ets-import?filename=${encodeURIComponent(file.name)}`,
    {method: "POST", body: file, headers: {"X-DC": "1", "Content-Type": "application/octet-stream", "X-ETS-Password": pw}})
    .then(x => x.ok ? x.json() : x.json().then(j => ({ok: false, error: j.detail || x.statusText})))
    .catch(err => ({ok: false, error: err.message}));
  if (!r.ok && r.password_needed) {
    return openDialog(`<h2 class="full">Projektpasswort</h2><p class="full help">${esc(r.error)}</p>
      <label class="full">Passwort des ETS-Projekts<input name="pw" type="password" autocomplete="off" required></label>`,
      async f => { const p = f.elements.pw.value; setTimeout(() => etsImport(c, box, file, p), 0); });
  }
  if (!r.ok) return flash(box, "ETS-Import fehlgeschlagen: " + r.error);
  showFound(c, box, r.items, `${r.items.length} Gruppenadressen aus ${file.name}. Gewünschte anhaken und übernehmen.`);
}

// Variablen direkt aus dem Gerät lesen (nur Plugins mit Suchfunktion).
async function doBrowse(c, box, btn) {
  btn.disabled = true; flash(box, "Suche Variablen im Gerät …");
  const r = await api(`/api/connections/${c.id}/browse`, {method: "POST"}).catch(err => ({ok: false, error: err.message}));
  btn.disabled = false;
  if (!r.ok) return flash(box, "Suchen fehlgeschlagen: " + r.error);
  showFound(c, box, r.items, `${r.items.length} Variablen gefunden.`);
}

// Auswahlliste für gefundene Variablen, gemeinsam für Gerätesuche, ETS-Import und Vorlagen. Gruppen („A › B“)
// lassen sich zuklappen und als Ganzes anhaken; schon angelegte Variablen sind gesperrt.
function showFound(c, box, items, msg) {
  flash(box, msg);
  const card = $(".browse", box); card.classList.remove("hidden");
  const key = it => JSON.stringify(it.params);
  const pkeys = Object.keys(items[0]?.params || {});
  const have = new Set(c.variables.map(v => key({params: Object.fromEntries(pkeys.map(k => [k, v.params[k] ?? (k === "datatype" ? "auto" : k === "rate" ? "Wert" : "")]))})));
  const SEL = new Set(), CLOSED = new Set();
  const free = n => !have.has(key(items[n]));
  const parts = i => (i.group || "").split(" › ").filter(Boolean);
  let visible = [];
  const count = () => { $(".browseCount", card).textContent = `${SEL.size} ausgewählt`; };
  const boxState = (el, ns) => {           // Gruppen-Häkchen: an, aus oder teilweise
    const f = ns.filter(free), k = f.filter(n => SEL.has(n)).length;
    el.checked = f.length > 0 && k === f.length; el.indeterminate = k > 0 && k < f.length; el.disabled = !f.length;
  };
  const render = () => {
    const q = $(".browseFilter", card).value.toLowerCase();
    visible = items.map((i, n) => n).filter(n => { const i = items[n];
      return !q || i.label.toLowerCase().includes(q) || (i.group || "").toLowerCase().includes(q) || (i.info || "").toLowerCase().includes(q); }).slice(0, 5000);
    const groups = new Map();              // Pfad-Präfix -> Indizes
    visible.forEach(n => { const p = parts(items[n]); for (let d = 1; d <= p.length; d++) {
      const k = p.slice(0, d).join(" › "); (groups.get(k) || groups.set(k, []).get(k)).push(n); } });
    let html = "", prev = [];
    visible.forEach(n => {
      const i = items[n], p = parts(i);
      let d = 0; while (d < p.length && d < prev.length && p[d] === prev[d]) d++;
      for (let lvl = d; lvl < p.length; lvl++) {
        const k = p.slice(0, lvl + 1).join(" › "), hidden = p.slice(0, lvl).some((_, j) => CLOSED.has(p.slice(0, j + 1).join(" › ")));
        if (hidden) continue;
        const open = !CLOSED.has(k);
        html += `<div class="bgroup lvl${Math.min(lvl, 2)}"><input type="checkbox" class="gsel" data-g="${esc(k)}">`
          + `<span class="gtoggle" data-g="${esc(k)}">${open ? "▾" : "▸"} ${esc(p[lvl])}</span> <span class="muted">(${groups.get(k).length})</span></div>`;
      }
      prev = p;
      if (p.some((_, j) => CLOSED.has(p.slice(0, j + 1).join(" › ")))) return;
      html += `<label class="lvl${Math.min(p.length, 2)}"><input type="checkbox" class="isel" value="${n}"${free(n) ? (SEL.has(n) ? " checked" : "") : " disabled"}> ${esc(i.label)} <span class="muted">${esc(i.info)}</span></label>`;
    });
    $(".browseList", card).innerHTML = html || `<p class="muted">Nichts gefunden.</p>`;
    $$(".gsel", card).forEach(el => boxState(el, groups.get(el.dataset.g)));
    $$(".gsel", card).forEach(el => el.onchange = () => {
      groups.get(el.dataset.g).filter(free).forEach(n => el.checked ? SEL.add(n) : SEL.delete(n)); render(); });
    $$(".gtoggle", card).forEach(el => el.onclick = () => {
      CLOSED.has(el.dataset.g) ? CLOSED.delete(el.dataset.g) : CLOSED.add(el.dataset.g); render(); });
    $$(".isel", card).forEach(el => el.onchange = () => { el.checked ? SEL.add(+el.value) : SEL.delete(+el.value);
      $$(".gsel", card).forEach(g => boxState(g, groups.get(g.dataset.g))); count(); });
    count();
  };
  $(".browseFilter", card).value = "";
  $(".browseFilter", card).oninput = render;
  $(".browseAll", card).onclick = () => { visible.filter(free).forEach(n => SEL.add(n)); render(); };
  $(".browseNone", card).onclick = () => { SEL.clear(); render(); };
  $(".browseFold", card).onclick = () => {
    const all = new Set(items.flatMap(i => { const p = parts(i); return p.map((_, d) => p.slice(0, d + 1).join(" › ")); }));
    if (CLOSED.size) CLOSED.clear(); else all.forEach(g => CLOSED.add(g)); render(); };
  render();
  $(".browseAdd", card).onclick = async () => {
    const sel = [...SEL].sort((a, b) => a - b).map(n => items[n]);
    if (!sel.length) return;
    const vars = sel.map(foundToVar);
    const res = await api(`/api/connections/${c.id}/variables/bulk`, {method: "POST", body: vars});
    card.classList.add("hidden");
    await loadAll(); flash($("#connDetail"), `${res.created} Variablen übernommen.` + (res.skipped.length ? ` Übersprungen: ${res.skipped.join(", ")}` : ""));
  };
}

// Gefundenen Eintrag in eine Variable umwandeln; im Namen bleiben nur Buchstaben, Ziffern und _ . [ ] -
const foundToVar = i => ({name: i.name.replace(/[^\p{L}\p{N}_.\[\]-]/gu, "_"), enabled: true, measurement: "", tags: {},
  scale: i.scale ?? 1, offset: i.offset ?? 0, params: i.params, unit: i.unit || "", ...(i.meter ? {meter: i.meter} : {}), ...(i.write ? {write: i.write} : {}), ...(i.interval_s ? {interval_s: i.interval_s} : {})});

// ---------- Eigene Gerätevorlagen ----------
// Modbus TCP und RTU teilen sich Vorlagen, weil die Register gleich sind.
const tplFamily = t => (t === "modbus_tcp" || t === "modbus_rtu") ? "modbus" : t;
const tplsFor = type => DTPL.items.filter(t => t.family === tplFamily(type));
async function loadTemplates() { try { DTPL = await api("/api/device-templates"); } catch (e) { DTPL = {items: [], builtin: []}; } }

// Variablen dieser Verbindung (alle oder nur die angehakten) als eigene Vorlage speichern.
function saveTemplateDialog(c, box) {
  const ids = $$(".vsel:checked", box).map(i => +i.closest("tr").dataset.vid);
  if (!c.variables.length) return flash(box, "Keine Variablen für die Vorlage");
  openDialog(`<h2 class="full">Als Gerätevorlage speichern</h2>
    <p class="help full">Gespeichert werden nur die Variablen (Adresse, Datentyp, Byte-Reihenfolge, Faktor, Offset, Einheit, Zähler) – keine IP, Benutzer oder Passwörter.</p>
    <label class="full">Name *<input name="t_name" maxlength="100" required value="${esc(c.name)}"></label>
    <label class="full">Beschreibung<textarea name="t_desc" rows="3" maxlength="1000" placeholder="z. B. Gerät, Firmware, Unit-ID, Quelle der Registerliste"></textarea></label>
    ${ids.length ? `<label class="full inline"><input type="checkbox" name="t_sel" checked> Nur die ${ids.length} ausgewählten Variablen</label>` : ""}`,
    async form => {
      const E = form.elements;
      const r = await api(`/api/connections/${c.id}/device-template`, {method: "POST", body: {
        name: E.t_name.value, description: E.t_desc.value, ids: E.t_sel?.checked ? ids : null}});
      await loadAll(); flash($("#connDetail"), `Vorlage „${r.name}“ mit ${r.count} Variablen gespeichert.`);
    });
}

// Vorlage wählen; ihre Variablen landen in derselben Auswahlliste wie bei der Gerätesuche.
function applyTemplateDialog(c, box) {
  const own = tplsFor(c.type);
  if (!own.length) return flash(box, "Keine passende eigene Gerätevorlage. Unter „Gerätevorlagen“ importieren oder hier „Als Vorlage speichern“.");
  openDialog(`<h2 class="full">Variablen aus Gerätevorlage</h2>
    <label class="full">Vorlage<select name="t_id">${own.map(t => `<option value="${esc(t.id)}">${esc(t.name)} (${t.count})</option>`).join("")}</select></label>
    <p class="help full" id="tplDesc"></p>`,
    async form => {
      const r = await api(`/api/connections/${c.id}/device-templates/${form.elements.t_id.value}/items`);
      const t = own.find(x => x.id === form.elements.t_id.value);
      setTimeout(() => showFound(c, $("#connDetail"), r.items, `${r.items.length} Variablen aus Vorlage ${t.name}. Gewünschte anhaken und übernehmen.`), 0);
    },
    form => {
      const upd = () => { $("#tplDesc").textContent = own.find(x => x.id === form.elements.t_id.value)?.description || ""; };
      form.elements.t_id.onchange = upd; upd();
      $("button[value=ok]", form).textContent = "Weiter";
    });
}

// Eigene Vorlagen umbenennen, löschen, als JSON aus- und einlesen.
function manageTemplates() {
  const row = t => `<tr data-tid="${esc(t.id)}"><td><b translate="no">${esc(t.name)}</b>${t.description ? `<br><span class="help">${esc(t.description)}</span>` : ""}</td>
    <td>${esc(PLUGINS[t.type]?.label || t.type)}</td><td>${t.count}</td>
    <td><div class="row"><button type="button" class="tExp">Exportieren</button><button type="button" class="tRen">Umbenennen</button><button type="button" class="tDel danger">✕</button></div></td></tr>`;
  openDialog(`<h2 class="full">Gerätevorlagen</h2>
    <p class="help full">Eigene Vorlagen entstehen über „Als Vorlage speichern …“ bei einer Verbindung oder per Import einer JSON-Datei. Modbus-Vorlagen erscheinen beim Anlegen unter „Gerätevorlage“ mit dem Zusatz „Eigene:“, alle anderen unter „Variablen aus eigener Gerätevorlage“ bzw. „Aus Vorlage …“.</p>
    <div class="full tablewrap"><table class="dtab"><thead><tr><th>Name</th><th>Typ</th><th>Variablen</th><th></th></tr></thead>
      <tbody id="tplRows">${DTPL.items.map(row).join("") || `<tr><td colspan="4" class="muted">Noch keine eigenen Vorlagen.</td></tr>`}</tbody></table></div>
    <div class="full row"><label class="button">Vorlage importieren (JSON)<input type="file" accept=".json,application/json" id="tplFile" class="hidden"></label>
      <span class="muted" id="tplMsg"></span></div><p class="help full" id="tplNotes"></p>
    <div class="full row"><label>Eingebaute Modbus-Vorlage als Ausgangspunkt exportieren<select id="tplBuiltin">${DTPL.builtin.map(n => `<option>${esc(n)}</option>`).join("")}</select></label>
      <button type="button" id="tplBuiltinExp">Exportieren</button></div>`,
    async () => {},
    form => {
      $("button[value=ok]", form).classList.add("hidden");
      $("button[value=cancel]", form).textContent = "Schließen";
      const msg = t => { $("#tplMsg").textContent = t; $("#tplNotes").textContent = ""; };
      const refresh = async () => { await loadAll(); $("#tplRows").innerHTML = DTPL.items.map(row).join("") || `<tr><td colspan="4" class="muted">Noch keine eigenen Vorlagen.</td></tr>`; wire(); };
      const wire = () => $$("#tplRows tr[data-tid]").forEach(tr => {
        const t = DTPL.items.find(x => x.id === tr.dataset.tid);
        $(".tExp", tr).onclick = () => { location.href = `/api/device-templates/${encodeURIComponent(t.id)}/export`; };
        $(".tDel", tr).onclick = async () => { if (confirm(`Vorlage "${t.name}" löschen?`)) { await api(`/api/device-templates/${encodeURIComponent(t.id)}`, {method: "DELETE"}); await refresh(); } };
        $(".tRen", tr).onclick = async () => {
          const n = prompt("Neuer Name", t.name);
          if (n == null || !n.trim()) return;
          try { await api(`/api/device-templates/${encodeURIComponent(t.id)}`, {method: "PUT", body: {name: n.trim(), description: t.description}}); await refresh(); }
          catch (err) { msg("Fehler: " + err.message); }
        };
      });
      wire();
      $("#tplBuiltinExp").onclick = () => { location.href = "/api/device-templates/builtin/export?name=" + encodeURIComponent($("#tplBuiltin").value); };
      $("#tplFile").onchange = async e => {
        const f = e.target.files[0]; e.target.value = "";
        if (!f) return;
        if (f.size > 1024 * 1024) return msg("Datei zu groß (max. 1 MB)");
        try {
          const r = await fetch("/api/device-templates/import", {method: "POST", body: await f.text(), headers: {"Content-Type": "application/json", "X-DC": "1"}});
          const d = await r.json().catch(() => ({}));
          if (!r.ok) throw new Error(d.detail || r.statusText);
          await refresh();
          msg(`Vorlage „${d.name}“ mit ${d.count} Variablen importiert.`);
          $("#tplNotes").textContent = d.notes.join(" ");
        } catch (err) { msg("Import fehlgeschlagen: " + err.message); }
      };
    });
}
// ---------- Info: Änderungen der laufenden Version (CHANGELOG.md, offline) ----------
// Fett, Code und https-Links. Zuerst wird maskiert, danach kommen nur eigene Tags dazu. Codestellen werden vorher
// herausgenommen, damit Sternchen darin stehen bleiben.
function mdInline(s) {
  const code = [];
  s = esc(s).replace(/(`+) ?(.+?) ?\1/g, (_, q, c) => `\u0000${code.push(c) - 1}\u0000`);
  s = s.replace(/\*\*(.+?)\*\*/g, "<b>$1</b>")
       .replace(/\[([^\]]+)\]\((https:\/\/[^\s)]+)\)/g, '<a href="$2" target="_blank" rel="noopener">$1</a>');
  return s.replace(/\u0000(\d+)\u0000/g, (_, i) => `<code>${code[i]}</code>`);
}
// Kleiner Markdown-Umsetzer für das, was CHANGELOG.md nutzt (Überschriften, Listen, Absätze); spart eine
// Bibliothek.
function mdRender(md) {
  let out = "", depth = [];          // depth = Einrückung je offener Liste
  const close = to => { while (depth.length > to) { out += "</li></ul>"; depth.pop(); } };
  for (const line of md.split("\n")) {
    const li = line.match(/^(\s*)[-*] (.*)$/), h = line.match(/^#{2,4} (.*)$/);
    if (li) {
      const ind = li[1].length;
      while (depth.length && ind < depth[depth.length - 1]) close(depth.length - 1);
      if (!depth.length || ind > depth[depth.length - 1]) { out += "<ul><li>"; depth.push(ind); }
      else out += "</li><li>";
      out += mdInline(li[2]);
    } else if (!line.trim()) { close(0); }
    else if (h) { close(0); out += `<h4>${mdInline(h[1])}</h4>`; }
    else if (depth.length) { out += " " + mdInline(line.trim()); }
    else out += `<p>${mdInline(line)}</p>`;
  }
  close(0);
  return out;
}
$("#infoBtn").onclick = async () => {
  const dlg = $("#infoDlg");
  const upd = !$("#updBanner").classList.contains("hidden");
  $("#infoUpd").classList.toggle("hidden", !upd);
  $("#infoUpdText").textContent = upd ? $("#updBannerText").textContent : "";
  $("#infoLangHint").classList.toggle("hidden", DCI18N.lang() === "de");
  $("#infoNotes").textContent = DCI18N.t("Lade …");
  dlg.showModal();
  try {
    const c = await api("/api/changelog");
    $("#infoVer").textContent = c.version;
    $("#infoMore").href = c.url;
    if (c.notes) $("#infoNotes").innerHTML = mdRender(c.notes);
    else $("#infoNotes").textContent = DCI18N.t("Für diese Version liegen keine Änderungsnotizen bei.");
  } catch (e) { $("#infoNotes").textContent = e.message; }
};
// Lizenztexte erst beim Aufklappen laden (rund 1 MB). Nach einem Fehler lädt das nächste Aufklappen neu.
let licLoaded = false;
$("#infoLic").ontoggle = async e => {
  if (!e.target.open || licLoaded) return;
  licLoaded = true;
  const pre = $("#infoLicText");
  pre.textContent = DCI18N.t("Lade …");
  try {
    const r = await fetch("/api/licenses", {headers: {"X-DC": "1"}});
    if (!r.ok) throw new Error(r.statusText || r.status);
    pre.textContent = await r.text();
  } catch (err) { licLoaded = false; pre.textContent = err.message; }
};
$("#infoClose").onclick = () => $("#infoDlg").close();
$("#infoUpdGo").onclick = e => { e.preventDefault(); $("#infoDlg").close(); $(".tab[data-view=backup]").click(); };
$("#tplManage").onclick = e => { e.preventDefault(); manageTemplates(); };

// Kurze Rückmeldung im Ergebnisfeld der Verbindung.
function flash(box, msg) { const el = $(".result", box); if (el) el.textContent = msg; }

// ---------- Dialog ----------
// Gemeinsamer Dialog für alle Formulare. onSubmit darf einen Error werfen: Der Text erscheint im Dialog und dieser
// bleibt offen. onOpen verdrahtet Felder vor dem Anzeigen.
function openDialog(html, onSubmit, onOpen) {
  const dlg = $("#dlg"), form = $("#dlgForm");
  form.innerHTML = html + `<p class="error full" id="dlgErr"></p><div class="full row"><button value="ok" class="primary">Speichern</button><button value="cancel" formnovalidate>Abbrechen</button></div>`;
  form.onsubmit = async e => {
    if (e.submitter?.value === "cancel") return;
    e.preventDefault();
    try { await onSubmit(form); dlg.close(); } catch (err) { $("#dlgErr").textContent = err.message; }
  };
  onOpen && onOpen(form);
  dlg.showModal();
}

// ---------- Status ----------
// Zelle „Wert“ einer Variable: Fehler, Einheit und Hinweise (Zählerstand, nicht aufgezeichnet).
function fmtVal(x, vr) {
  if (!x) return "–";
  if (x.error) return `<span class="verr" title="${esc(x.error)}">Fehler: ${esc(x.error.length > 50 ? x.error.slice(0, 50) + "…" : x.error)}</span>`;
  const v = x.value, unit = typeof v === "number" ? unitOf(vr) : "";
  let out = typeof v === "number" ? (Number.isInteger(v) ? String(v) : v.toFixed(3)) : esc(typeof v === "object" ? JSON.stringify(v) : v);
  if (unit) out += ` <span class="muted" translate="no">${esc(unit)}</span>`;
  // Zähler: Rohwert und letzte Bereinigung (z. B. Überlauf, Zählertausch, verworfener Wert)
  if (x.raw != null && x.raw !== v) out += `<br><span class="help">${esc(`Zähler zeigt ${x.raw}`)}</span>`;
  if (x.event) out += `<br><span class="help">${esc(x.event)}</span>`;
  if (x.skipped) out += `<br><span class="help" title="${esc(x.skipped)}">${esc(`nicht aufgezeichnet: ${x.skipped}`)}</span>`;
  return out;
}

// Läuft alle 2 s. Fehler werden übergangen, der nächste Durchlauf versucht es wieder.
async function refreshStatus() {
  try {
    const s = await api("/api/status");
    STATUS = s.connections;
    TSTATUS = s.targets;
    const ts = Object.values(TSTATUS).filter(t => t.enabled);
    const bad = ts.filter(t => t.ok === false);
    const b = $("#targetBadge");
    b.className = "badge " + (!ts.length ? "warn" : bad.length ? "err" : ts.every(t => t.ok) ? "ok" : "");
    b.textContent = !ts.length ? "Keine Datenbank angelegt" :
      `Datenbanken: ${bad.length ? bad.map(t => t.name).join(", ") + " Fehler" : "OK"} · ${ts.reduce((a, t) => a + t.written, 0)} geschrieben · Puffer ${ts.reduce((a, t) => a + t.buffered, 0)}`;
    b.title = bad.map(t => `${t.name}: ${t.last_error}`).join("\n");
    if (!$("#view-targets").classList.contains("hidden")) renderTargetList();
    renderList();
    updateDetailStatus();
  } catch (e) { /* ignore */ }
}

// Takt für refreshStatus: überspringen, solange die letzte Abfrage noch läuft (sonst stauen sich bei langsamem Server
// immer mehr) oder die Seite nicht sichtbar ist.
let POLLING = false;
async function pollStatus() {
  if (POLLING || document.hidden) return;
  POLLING = true;
  try { await refreshStatus(); } finally { POLLING = false; }
}
document.addEventListener("visibilitychange", () => { if (ME) pollStatus(); });

// Nur Werte und Zustand nachtragen; Formulareingaben bleiben dabei erhalten.
function updateDetailStatus() {
  const box = $("#connDetail"), st = STATUS[SEL];
  if (!st || !$(".state", box)) return;
  const [txt, cls] = stateBadge(st);
  const sb = $(".state", box); sb.className = "state badge " + cls;
  sb.textContent = DCI18N.t(txt) + (st.read_ms != null && st.running ? ` · ${st.read_ms} ms` : "");
  // Warnung erklären: welche Variablen liefern einen Fehler und warum
  const c = CONNS.find(x => x.id === SEL);
  const bad = st.running && c ? c.variables.filter(v => v.enabled && st.values?.[v.id]?.error) : [];
  let why = st.running ? (st.error || "") : "";
  if (bad.length) why = `${cls === "err" ? "Fehler" : "Warnung"}: Verbindung steht, aber ${bad.length} von ${c.variables.filter(v => v.enabled).length} Variablen liefern keinen Wert:\n`
    + bad.slice(0, 15).map(v => `• ${v.name}: ${st.values[v.id].error}`).join("\n") + (bad.length > 15 ? `\n… und ${bad.length - 15} weitere (in der Tabelle rot markiert)` : "");
  else if (st.running && st.error === "Keine aktiven Variablen") why = "Warnung: Es sind keine aktiven Variablen angelegt – „+ Variable“ oder „Variablen suchen“.";
  $(".error", box).textContent = why;
  $(".error", box).classList.toggle("warnmsg", cls === "warn");
  sb.title = why || "Alles in Ordnung";
  $(".startBtn", box).classList.toggle("hidden", st.running);
  $(".stopBtn", box).classList.toggle("hidden", !st.running);
  $$("tr[data-vid]", box).forEach(tr => {
    const x = st.values?.[tr.dataset.vid];
    $(".val", tr).innerHTML = fmtVal(x, c && c.variables.find(v => v.id === +tr.dataset.vid));
    tr.classList.toggle("rowerr", !!(x && x.error));
    $(".ts", tr).textContent = x ? new Date(x.ts * 1000).toLocaleTimeString(DCI18N.locale()) : "–";
  });
}

// ---------- Datenbanken (Schreibziele) ----------
async function loadTargets() {
  TARGETS = await api("/api/targets");
  loadBuffer().catch(() => {});
  renderTargetList();
  renderTarget();
}

// ok ist null, solange noch nichts geschrieben wurde: „wartet“.
function targetBadge(st) {
  if (!st || !st.enabled) return ["inaktiv", ""];
  if (st.ok === true) return ["OK", "ok"];
  if (st.ok === false) return ["Fehler", "err"];
  return ["wartet", "warn"];
}

function renderTargetList() {
  $("#targetList").innerHTML = TARGETS.map(t => {
    const [txt, cls] = targetBadge(TSTATUS[t.id]);
    return `<li data-id="${t.id}" class="${t.id === TSEL ? "sel" : ""}"><span><span translate="no">${esc(t.name)}</span><br><small>${esc(TTYPES[t.type]?.label || t.type)}</small></span><span class="badge ${cls}">${txt}</span></li>`;
  }).join("") || `<li class="muted">Noch keine Datenbank</li>`;
  $$("#targetList li[data-id]").forEach(li => li.onclick = () => { TSEL = +li.dataset.id; renderTargetList(); renderTarget(); });
  const st = TSTATUS[TSEL], info = $("#targetStatus");
  if (info && st) info.textContent = `${st.written} geschrieben · Puffer ${st.buffered}` +
    (st.buffer_disk ? ` (davon ${st.buffer_disk} auf Festplatte, ${st.buffer_mb} MB = ${st.buffer_pct} %)` : "") +
    ` · verworfen ${st.dropped}` + (st.last_error ? `\nLetzter Fehler: ${st.last_error}` : "");
  const box = $("#targetUsage");
  if (box) box.innerHTML = st && st.usage ? `<span class="lbl">Belegter Speicher</span>${DCDiag.usageCell(st.usage)}` : "";
}

// Einstellung des Festplatten-Puffers.
async function loadBuffer() {
  const f = $("#bufferForm"); if (!f) return;
  const b = await api("/api/buffer");
  f.elements.max_mb.value = b.max_mb; f.elements.warn_pct.value = b.warn_pct;
  const gb = mb => (mb / 1024).toLocaleString(undefined, {maximumFractionDigits: 1});
  const sp = $("#bufferSpace");
  sp.innerHTML = b.disk_free_mb == null ? "" : `<span>${esc(`Frei auf dem Datenträger: ${gb(b.disk_free_mb)} GB, davon bleiben ${gb(b.disk_reserve_mb)} GB reserviert.`)}</span>` +
    (b.fits ? "" : ` <span class="dwarn">Die eingestellte Größe passt derzeit nicht auf den Datenträger. Ist der Platz bis auf die Reserve belegt, werden die ältesten Werte verworfen.</span>`);
  f.onsubmit = async e => {
    e.preventDefault();
    try {
      await api("/api/buffer", {method: "PUT", body: {max_mb: Number(f.elements.max_mb.value), warn_pct: Number(f.elements.warn_pct.value)}});
      await loadBuffer();
      $(".result", f).textContent = "Gespeichert.";
    } catch (err) { $(".result", f).textContent = "Fehler: " + err.message; }
  };
}

// Formular eines Schreibziels, die Felder liefert der Zieltyp vom Server.
function targetFormHtml(t) {
  const tt = TTYPES[t.type];
  return `<label>Name *<input name="_name" value="${esc(t.name)}" required></label>
    <label class="inline"><input type="checkbox" name="_enabled"${t.enabled ? " checked" : ""}> aktiv</label>
    <p class="help full">${esc(tt.description)}</p>
    ${tt.fields.map(f => fieldHtml(f, t.params?.[f.key])).join("")}`;
}

function readTarget(form, type) {
  return {name: form.elements._name.value.trim(), type, enabled: form.elements._enabled.checked,
          params: readFields(form, TTYPES[type].fields)};
}

// Prüft die Werte im Formular, ohne sie zu speichern.
async function testTarget(form, type, id, out) {
  out.textContent = "Teste …";
  const r = await api(`/api/targets/test${id ? "?id=" + id : ""}`, {method: "POST", body: readTarget(form, type)})
    .catch(err => ({ok: false, error: err.message}));
  out.textContent = r.ok ? "OK – " + r.info : "Fehler: " + r.error;
}

function renderTarget() {
  const t = TARGETS.find(x => x.id === TSEL), box = $("#targetDetail");
  if (!t) return;
  box.innerHTML = `<div class="card"><div class="row space"><h2><span translate="no">${esc(t.name)}</span> – <span>${esc(TTYPES[t.type]?.label || t.type)}</span></h2>
      <button class="danger" id="tDel">Löschen</button></div>
    <form id="tForm" class="grid" autocomplete="off">${targetFormHtml(t)}
      <div class="full row"><button class="primary">Speichern</button><button type="button" id="tTest">Verbindung testen</button></div></form>
    <pre class="result" id="tResult"></pre><pre class="result" id="targetStatus"></pre><div id="targetUsage"></div></div>
    <div class="card" id="tRet"></div><div class="card hidden" id="tMig"></div>`;
  const form = $("#tForm");
  form.onsubmit = async e => {
    e.preventDefault();
    try { await api(`/api/targets/${t.id}`, {method: "PUT", body: readTarget(form, t.type)}); await loadTargets(); $("#tResult").textContent = "Gespeichert."; renderRetention(t.id); }
    catch (err) { $("#tResult").textContent = "Fehler: " + err.message; }
  };
  $("#tTest").onclick = () => testTarget(form, t.type, t.id, $("#tResult"));
  $("#tDel").onclick = async () => {
    if (!confirm(`Datenbank "${t.name}" entfernen? (Die Daten in der Datenbank bleiben erhalten.)`)) return;
    await api(`/api/targets/${t.id}`, {method: "DELETE"}); TSEL = null; $("#targetDetail").innerHTML = ""; await loadTargets(); await loadAll();
  };
  renderTargetList();
  renderRetention(t.id);
  renderMigration(t.id);
}

// Aufbewahrung/Verdichtung: Status, Vorschau, Bestätigung (läuft erst nach Bestätigung)
const fmtTs = x => x ? new Date(x * 1000).toLocaleString(DCI18N.locale()) : "–";
// TSEL wird nach dem Laden noch einmal geprüft: Inzwischen kann eine andere Datenbank gewählt sein.
async function renderRetention(id) {
  const box = $("#tRet");
  if (!box || TSEL !== id) return;
  let r;
  try { r = await api(`/api/targets/${id}/retention`); } catch (e) { box.innerHTML = ""; return; }
  if (TSEL !== id) return;
  // Datenbanktyp ohne Verdichtung (InfluxDB 3): kein Abschnitt
  const tgt = TARGETS.find(x => x.id === id);
  if (tgt && !TTYPES[tgt.type]?.fields.some(f => f.key === "ret_enabled")) { box.innerHTML = ""; return; }
  const line = (txt, cls = "") => `<div class="${cls}">${esc(txt)}</div>`;
  let h = `<h3>Aufbewahrung und Verdichtung</h3>`;
  const c = r.cfg;
  if (r.invalid) h += line(`Einstellung ungültig: ${r.invalid}`, "error");
  else if (!c.enabled) h += line("Aus – alle Werte bleiben unbegrenzt erhalten.", "muted");
  else {
    h += line(`Rohwerte ${c.raw_days} Tage, danach Mittelwerte je ${c.step}`);
    if (c.hour_days && c.interval < 3600) h += line(`Ab ${c.hour_days} Tagen Stundenmittel`);
    h += line(c.delete_days ? `Löschen nach ${c.delete_days} Tagen` : "Nichts wird endgültig gelöscht");
    if (r.changed) h += line("Einstellung geändert – bitte Vorschau ansehen und neu bestätigen. Bis dahin ruht die Verdichtung.", "error");
    else if (!r.confirmed) h += line("Wartet auf Bestätigung – es wird noch nichts verdichtet oder gelöscht.", "error");
    else {
      h += line(r.running ? "Läuft gerade …" : `Letzter Lauf: ${fmtTs(r.last_run)}`);
      if (r.error) h += line(`Fehler: ${r.error}`, "error");
      if (r.backlog) h += line("Rest folgt beim nächsten Lauf.", "muted");
      if (r.total) h += line(`Bisher ${r.total.before} Werte zu ${r.total.after} verdichtet, ${r.total.purged} gelöscht`, "muted");
    }
    if (r.journal) h += line("Ein abgebrochener Lauf wird beim nächsten Lauf nachgeschrieben.", "error");
    h += `<div class="row"><button type="button" id="retPrev">Vorschau</button>` +
      (r.confirmed ? `<button type="button" id="retRun">Jetzt ausführen</button>` : "") + `</div><div id="retOut"></div>`;
  }
  box.innerHTML = h;
  const out = $("#retOut");
  if ($("#retRun")) $("#retRun").onclick = async () => {
    try { await api(`/api/targets/${id}/retention/run`, {method: "POST"}); out.innerHTML = line("Gestartet. Der Status aktualisiert sich beim nächsten Öffnen.", "muted"); }
    catch (e) { out.innerHTML = line("Fehler: " + e.message, "error"); }
  };
  if ($("#retPrev")) $("#retPrev").onclick = async e => {
    e.target.disabled = true; out.innerHTML = line("Zähle Werte …", "muted");
    let p;
    try { p = await api(`/api/targets/${id}/retention/preview`, {method: "POST"}); }
    catch (err) { out.innerHTML = line("Fehler: " + err.message, "error"); e.target.disabled = false; return; }
    e.target.disabled = false;
    let o = "";
    for (const u of p.units) {
      o += `<div><b translate="no">${esc(u.unit)}</b></div>` + line(`Ältester Wert: ${fmtTs(u.oldest)}`);
      for (const i of u.items) o += line(`${i.what}: ${i.values} Werte älter als ${fmtTs(i.before)}`);
    }
    if (!p.units.length) o += line("Keine Tabellen mit Werten gefunden.", "muted");
    o += line("Verdichten und Löschen lässt sich nicht rückgängig machen. Vorher die Datenbank sichern.", "error");
    if (!r.confirmed) o += `<div class="row"><button type="button" class="danger" id="retOk">Bestätigen und aktivieren</button></div>`;
    out.innerHTML = o;
    if ($("#retOk")) $("#retOk").onclick = async () => {
      if (!confirm(DCI18N.t("Alte Werte werden ab jetzt regelmäßig verdichtet bzw. gelöscht. Fortfahren?"))) return;
      try { await api(`/api/targets/${id}/retention/confirm`, {method: "POST", body: {fingerprint: p.fingerprint}}); renderRetention(id); }
      catch (err) { out.innerHTML = line("Fehler: " + err.message, "error"); }
    };
  };
}

// Alte Werte aus einer anderen Datenbank übernehmen (app/migrate.py), jeder Typ in jeden. Der Abschnitt steht bei der
// Zieldatenbank und nur, wenn es eine zweite Datenbank gibt. Solange die Übernahme läuft, wird der Stand alle 3 s geholt.
const fmtN = n => Number(n || 0).toLocaleString(DCI18N.locale());
let MIGT = null;
async function renderMigration(id) {
  clearTimeout(MIGT);
  const box = $("#tMig"), tgt = TARGETS.find(x => x.id === id);
  const sources = TARGETS.filter(t => t.id !== id);
  if (!box || !tgt || TSEL !== id || !sources.length) return;
  let st;
  try { st = await api("/api/migration"); } catch (e) { return; }
  if (TSEL !== id || !box.isConnected) return;
  const line = (txt, cls = "") => `<div class="${cls}">${esc(txt)}</div>`;
  const mine = st.target === id, running = st.status === "running";
  box.classList.remove("hidden");
  let h = `<h3>Alte Werte übernehmen</h3>`;
  if (mine) {
    const label = {running: st.stopping ? "Wird angehalten …" : "Übernahme läuft", stopped: "Angehalten", done: "Fertig", error: "Abgebrochen"}[st.status];
    h += `<div><b>${label}</b> <span translate="no">${st.pct} % · ${esc(st.source_name || "?")}</span></div>
      <progress max="100" value="${st.pct}" style="width:100%"></progress>`;
    if (running) h += line(`Übernommen bis ${fmtTs(st.pos)}`);
    h += line(`${fmtN(st.written)} Werte geschrieben, ${fmtN(st.existing)} waren schon vorhanden`);
    if (st.rejected) h += line(`${fmtN(st.rejected)} Werte von der Datenbank abgelehnt`, "error") + (st.warning ? line(st.warning, "muted") : "");
    if (st.error) h += line(`Fehler: ${st.error}`, "error");
  }
  if (running && mine) h += `<div class="row"><button type="button" id="migStop">Anhalten</button></div>`;
  else if (running) h += line("Gerade läuft eine Übernahme in eine andere Datenbank.", "muted");
  else {
    h += `<p class="help">Kopiert die Werte des Collectors aus einer anderen Datenbank hierher. Die Quelle wird nur gelesen, schon vorhandene Werte werden ausgelassen. Der Collector schreibt währenddessen normal weiter.</p>
      <div class="grid"><label>Quelle<select id="migSrc">${sources.map(t => `<option value="${t.id}" translate="no"${t.id === st.source ? " selected" : ""}>${esc(t.name)}</option>`).join("")}</select></label>
      <label>Werte ab (leer = alle)<input type="date" id="migSince"></label></div>
      <div class="row"><button type="button" id="migPrev">Vorschau</button></div><div id="migOut"></div>`;
  }
  box.innerHTML = h;
  if (running) MIGT = setTimeout(() => renderMigration(id), 3000);
  if ($("#migStop")) $("#migStop").onclick = async e => {
    e.target.disabled = true;
    try { await api("/api/migration/stop", {method: "POST"}); } catch (err) { /* der Stand unten zeigt es */ }
    renderMigration(id);
  };
  if (!$("#migPrev")) return;
  const out = $("#migOut");
  $("#migSrc").onchange = $("#migSince").onchange = () => { out.innerHTML = ""; };   // Vorschau passt nicht mehr
  $("#migPrev").onclick = async e => {
    const since = $("#migSince").value;   // Datum in Ortszeit
    const body = {source: +$("#migSrc").value, target: id, since: since ? new Date(since + "T00:00").getTime() / 1000 : null};
    e.target.disabled = true; out.innerHTML = line("Zähle Werte …", "muted");
    let p;
    try { p = await api("/api/migration/preview", {method: "POST", body}); }
    catch (err) { out.innerHTML = line("Fehler: " + err.message, "error"); e.target.disabled = false; return; }
    e.target.disabled = false;
    if (!p.values) { out.innerHTML = line("Keine Werte gefunden.", "muted"); return; }
    out.innerHTML = line(`${fmtN(p.values)} Werte von ${fmtTs(p.first)} bis ${fmtTs(p.last)}`) +
      `<div class="tablewrap"><table><thead><tr><th>Verbindung</th><th>Measurement</th><th>Werte</th><th>Erster Wert</th></tr></thead><tbody translate="no">` +
      p.series.map(s => `<tr><td>${esc(s.connection)}</td><td>${esc(s.measurement)}</td><td>${fmtN(s.values)}</td><td>${fmtTs(s.first)}</td></tr>`).join("") + `</tbody></table></div>` +
      (p.done_until ? line(`Bis ${fmtTs(p.done_until)} schon übernommen, es geht dahinter weiter.`) +
        `<label class="inline"><input type="checkbox" id="migFull"> Alles erneut vergleichen</label>` : "") +
      (p.warnings || []).map(w => line(w, "error")).join("") +
      `<div class="row"><button type="button" class="primary" id="migStart">Übernahme starten</button></div><div id="migErr"></div>`;
    $("#migStart").onclick = async ev => {
      ev.target.disabled = true;
      try { await api("/api/migration/start", {method: "POST", body: {...body, full: !!$("#migFull")?.checked}}); renderMigration(id); }
      catch (err) { $("#migErr").innerHTML = line("Fehler: " + err.message, "error"); ev.target.disabled = false; }
    };
  };
}

$("#newTarget").onclick = () => {
  openDialog(`<h2 class="full">Neue Datenbank</h2>
    <label class="full">Typ<select name="_type">${Object.values(TTYPES).map(t => `<option value="${t.type_id}">${esc(t.label)}</option>`).join("")}</select></label>
    <div id="tNewFields" class="full grid"></div>
    <div class="full row"><button type="button" id="tNewTest">Verbindung testen</button></div><pre class="result full" id="tNewResult"></pre>`,
    async form => {
      const res = await api("/api/targets", {method: "POST", body: readTarget(form, form.elements._type.value)});
      TSEL = res.id; await loadTargets(); await loadAll();
    },
    form => {
      const upd = () => { const type = form.elements._type.value;
        $("#tNewFields").innerHTML = targetFormHtml({type, name: TTYPES[type].label, enabled: true, params: {}}); };
      form.elements._type.onchange = upd; upd();
      $("#tNewTest").onclick = () => testTarget(form, form.elements._type.value, null, $("#tNewResult"));
    });
};

// ---------- Benachrichtigung ----------
let NOTIFY = null;
// Reiter „Benachrichtigung“: Einstellungen, Kanäle und Zustand; Alarme und Anomalien zeichnen eigene Dateien.
async function loadNotify() {
  NOTIFY = await api("/api/notify");
  const f = $("#notifyForm");
  f.elements.enabled.checked = NOTIFY.enabled; f.elements.recovery.checked = NOTIFY.recovery;
  f.elements.delay_min.value = NOTIFY.delay_min; f.elements.repeat_h.value = NOTIFY.repeat_h;
  f.elements.db_warn_pct.value = NOTIFY.db_warn_pct;
  const langs = (await api("/api/i18n")).languages;
  f.elements.lang.innerHTML = Object.entries(langs).map(([k, n]) => `<option value="${esc(k)}"${k === (NOTIFY.lang || "de") ? " selected" : ""}>${esc(n)}</option>`).join("");
  $("#channelList").innerHTML = NOTIFY.channels.map(c => `<tr data-id="${esc(c.id)}">
      <td><input type="checkbox" class="chEn"${c.enabled ? " checked" : ""}></td><td>${esc(c.name)}</td>
      <td>${esc(NOTIFY.channel_types[c.type]?.label || c.type)}</td>
      <td><button class="chTest">Testen</button> <button class="chEdit">Bearbeiten</button> <button class="chDel danger">✕</button></td></tr>`).join("")
    || `<tr><td colspan="4" class="muted">Noch kein Kanal. Mit „+ Kanal“ z. B. E-Mail, Pushover oder Telegram einrichten.</td></tr>`;
  $$("#channelList tr[data-id]").forEach(tr => {
    const c = NOTIFY.channels.find(x => x.id === tr.dataset.id);
    $(".chEdit", tr).onclick = () => editChannel(c);
    $(".chDel", tr).onclick = async () => { if (confirm(`Kanal "${c.name}" löschen?`)) { await api(`/api/notify/channels/${encodeURIComponent(c.id)}`, {method: "DELETE"}); loadNotify(); } };
    $(".chEn", tr).onchange = async e => { await api("/api/notify/channels", {method: "POST", body: {...c, enabled: e.target.checked}}); loadNotify(); };
    $(".chTest", tr).onclick = async e => {
      e.target.disabled = true; $("#notifyMonitor").textContent = "Sende Testnachricht …";
      const r = await api("/api/notify/test", {method: "POST", body: c}).catch(err => ({ok: false, result: err.message}));
      e.target.disabled = false; $("#notifyMonitor").textContent = `${c.name}: ${r.ok ? "Testnachricht gesendet ✓" : r.result}`;
    };
  });
  const m = NOTIFY.monitor, d = Object.entries(m.disturbed);
  if (!$("#notifyMonitor").textContent || $("#notifyMonitor").dataset.auto) {
    $("#notifyMonitor").dataset.auto = "1";
    $("#notifyMonitor").textContent = (d.length ? "Aktuell gestört: " + d.map(([k, v]) => `${k} (${v} min)`).join(", ") : "Aktuell keine Störung.")
      + (m.last_send ? `\nLetzte Meldung: ${new Date(m.last_send.ts * 1000).toLocaleString(DCI18N.locale())} – ${m.last_send.title}` : "");
  }
  window.renderAlarms && renderAlarms(NOTIFY);
  window.renderAnomalies && renderAnomalies(NOTIFY);
}

$("#notifyForm").onsubmit = async e => {
  e.preventDefault();
  const f = e.target;
  try {
    await api("/api/notify/settings", {method: "PUT", body: {enabled: f.elements.enabled.checked, recovery: f.elements.recovery.checked,
      delay_min: Number(f.elements.delay_min.value || 0), repeat_h: Number(f.elements.repeat_h.value || 0), db_warn_pct: Number(f.elements.db_warn_pct.value || 0), lang: f.elements.lang.value}});
    $("#notifyResult").textContent = "Gespeichert.";
  } catch (err) { $("#notifyResult").textContent = "Fehler: " + err.message; }
};

// Kanal anlegen/bearbeiten. Beim Wechsel des Typs werden die passenden Felder gezeigt und ein nicht selbst
// vergebener Name mitgezogen.
function editChannel(c) {
  const types = NOTIFY.channel_types;
  c = c || {name: "", type: "email", enabled: true, params: {}};
  openDialog(`<h2 class="full">${c.id ? "Kanal bearbeiten" : "Neuer Kanal"}</h2>
    <label>Typ<select name="_type"${c.id ? " disabled" : ""}>${Object.entries(types).map(([k, t]) => `<option value="${k}"${k === c.type ? " selected" : ""}>${esc(t.label)}</option>`).join("")}</select></label>
    <label>Name *<input name="_name" value="${esc(c.name)}" required></label>
    <div id="chFields" class="full grid"></div>
    <div class="full row"><button type="button" id="chTestBtn">Testnachricht senden</button></div><pre class="result full" id="chTestRes"></pre>`,
    async form => {
      const type = form.elements._type.value;
      await api("/api/notify/channels", {method: "POST", body: {id: c.id, name: form.elements._name.value, type, enabled: c.enabled, params: readFields(form, types[type].fields)}});
      loadNotify();
    },
    form => {
      const upd = () => {
        const type = form.elements._type.value;
        if (!form.elements._name.value || Object.values(types).some(t => t.label === form.elements._name.value)) form.elements._name.value = types[type].label;
        $("#chFields").innerHTML = types[type].fields.map(f => fieldHtml(f, type === c.type ? c.params[f.key] : undefined)).join("");
      };
      form.elements._type.onchange = upd; upd();
      $("#chTestBtn").onclick = async () => {
        const type = form.elements._type.value;
        $("#chTestRes").textContent = "Sende …";
        const r = await api("/api/notify/test", {method: "POST", body: {id: c.id, name: form.elements._name.value || "Test", type, params: readFields(form, types[type].fields)}})
          .catch(err => ({ok: false, result: err.message}));
        $("#chTestRes").textContent = r.ok ? "Testnachricht gesendet ✓" : r.result;
      };
    });
}
$("#newChannel").onclick = () => editChannel();

// ---------- Import ----------
$("#importBtn").onclick = async () => {
  const file = $("#importFile").files[0];
  if (!file) return;
  try {
    const data = JSON.parse(await file.text());
    await api(`/api/import?replace=${$("#importReplace").checked}`, {method: "POST", body: data});
    $("#importResult").textContent = "Import erfolgreich.";
    await loadAll();
  } catch (e) { $("#importResult").textContent = "Fehler: " + e.message; }
};

// ---------- Sicherungen (nur Admin) ----------
const BK_KIND = {auto: "automatisch", manuell: "manuell", "vor-wiederherstellung": "vor Wiederherstellung", upload: "hochgeladen"};
const bkMsg = s => { $("#bkResult").textContent = DCI18N.t(s); };
// Einstellungen und Liste der Sicherungen auf diesem Gerät.
async function loadBackups() {
  let b;
  try { b = await api("/api/backups"); } catch (e) { bkMsg(e.message); return; }
  const f = $("#bkForm");
  f.elements.enabled.checked = b.enabled; f.elements.hour.value = b.hour; f.elements.keep.value = b.keep;
  $("#bkDir").textContent = b.dir;
  if (b.error) bkMsg("Letzte Sicherung fehlgeschlagen: " + b.error);
  $("#bkList").innerHTML = b.items.map(x => `<tr data-name="${esc(x.name)}">
      <td>${esc(new Date(x.created * 1000).toLocaleString(DCI18N.locale()))}</td><td>${esc(BK_KIND[x.kind] || x.kind)}</td>
      <td translate="no">${esc(x.version)}</td><td translate="no">${Math.max(1, Math.round(x.size / 1024))} kB</td>
      <td class="row"><a class="button" href="/api/backups/${encodeURIComponent(x.name)}" download>Herunterladen</a>
        <button class="bkRestore">Wiederherstellen</button><button class="bkDel danger">Löschen</button></td></tr>`).join("")
    || `<tr><td colspan="5" class="muted">Noch keine Sicherung vorhanden.</td></tr>`;
  $$(".bkRestore", $("#bkList")).forEach(btn => btn.onclick = async () => {
    const name = btn.closest("tr").dataset.name;
    if (!confirm(DCI18N.t("Konfiguration aus dieser Sicherung wiederherstellen? Der aktuelle Stand wird vorher gesichert, alle Verbindungen starten neu und alle Benutzer müssen sich neu anmelden."))) return;
    bkMsg("Stelle wieder her …");
    try { await api(`/api/backups/${encodeURIComponent(name)}/restore`, {method: "POST"}); }
    catch (e) { bkMsg("Fehler: " + e.message); return; }
    location.reload();
  });
  $$(".bkDel", $("#bkList")).forEach(btn => btn.onclick = async () => {
    if (!confirm(DCI18N.t("Diese Sicherung löschen?"))) return;
    try { await api(`/api/backups/${encodeURIComponent(btn.closest("tr").dataset.name)}`, {method: "DELETE"}); }
    catch (e) { bkMsg("Fehler: " + e.message); }
    loadBackups();
  });
}
$("#bkForm").onsubmit = async e => {
  e.preventDefault();
  const f = e.target;
  try {
    await api("/api/backups/settings", {method: "PUT", body: {enabled: f.elements.enabled.checked,
      hour: parseInt(f.elements.hour.value, 10), keep: parseInt(f.elements.keep.value, 10)}});
    bkMsg("Gespeichert.");
  } catch (err) { bkMsg("Fehler: " + err.message); }
  loadBackups();
};
$("#bkNow").onclick = async () => {
  bkMsg("Sichere …");
  try { await api("/api/backups", {method: "POST"}); bkMsg("Sicherung erstellt."); }
  catch (e) { bkMsg("Fehler: " + e.message); }
  loadBackups();
};
$("#bkUpload").onchange = async e => {
  const file = e.target.files[0];
  e.target.value = "";
  if (!file) return;
  const headers = {"X-DC": "1", "Content-Type": "application/octet-stream"};
  if (/\.zip$/i.test(file.name)) {
    const pw = prompt(DCI18N.t("Passphrase der verschlüsselten Sicherung (leer = gespeicherte Passphrase verwenden):"), "");
    if (pw === null) return;
    if (pw) headers["X-Backup-Passphrase"] = pw;
  }
  bkMsg("Lade hoch …");
  const r = await fetch("/api/backups/upload", {method: "POST", body: file, headers})
    .then(x => x.ok ? {ok: true} : x.json().then(j => ({ok: false, error: j.detail || x.statusText})).catch(() => ({ok: false, error: x.statusText})))
    .catch(err => ({ok: false, error: err.message}));
  bkMsg(r.ok ? "Sicherung hochgeladen. Zum Einspielen in der Liste „Wiederherstellen“ wählen." : "Fehler: " + r.error);
  loadBackups();
};

// ---------- Zusätzliches Sicherungsziel ----------
let RB = null;
const rbMsg = s => { $("#rbResult").textContent = DCI18N.t(s); };
// Felder des gewählten Ziels; gespeicherte Werte nur, wenn der Typ gleich geblieben ist.
function rbRenderFields() {
  const f = $("#rbForm"), typ = f.elements._type.value, c = RB.cfg;
  const params = c.type === typ ? c.params : {};
  $("#rbFields").innerHTML = RB.types[typ].fields.map(x => fieldHtml(x, params[x.key])).join("");
}
async function loadRemoteBackup() {
  try { RB = await api("/api/backups/remote"); } catch (e) { rbMsg(e.message); return; }
  const f = $("#rbForm"), c = RB.cfg, st = RB.state;
  f.elements._type.innerHTML = Object.entries(RB.types).map(([k, t]) => `<option value="${k}"${k === c.type ? " selected" : ""}>${esc(t.label)}</option>`).join("");
  f.elements._enabled.checked = c.enabled; f.elements._keep.value = c.keep; f.elements._encrypt.checked = c.encrypt;
  f.elements._passphrase.value = c.passphrase;
  f.elements._passphrase.disabled = c.passphrase_env;
  if (c.passphrase_env) $("#rbPassHelp").textContent = DCI18N.t("Wird aus der Umgebungsvariable BACKUP_PASSPHRASE gelesen.");
  rbRenderFields();
  const parts = [];
  if (st.last_ok) parts.push(DCI18N.t("Zuletzt übertragen:") + " " + new Date(st.last_ok * 1000).toLocaleString(DCI18N.locale()) +
    (st.remote_count != null ? ` · ${st.remote_count} ` + DCI18N.t("Sicherungen am Ziel") : ""));
  if (st.last_error) parts.push(DCI18N.t("Fehler:") + " " + st.last_error);
  $("#rbState").textContent = parts.join(" — ");
}
// Formular in das Format der API umsetzen, für Speichern und Testen gleich.
function rbBody() {
  const f = $("#rbForm"), typ = f.elements._type.value;
  return {enabled: f.elements._enabled.checked, type: typ, keep: parseInt(f.elements._keep.value, 10) || 30,
    encrypt: f.elements._encrypt.checked, passphrase: f.elements._passphrase.value, params: readFields(f, RB.types[typ].fields)};
}
$("#rbType").onchange = rbRenderFields;
$("#rbForm").onsubmit = async e => {
  e.preventDefault();
  try { await api("/api/backups/remote", {method: "PUT", body: rbBody()}); rbMsg("Gespeichert."); }
  catch (err) { rbMsg("Fehler: " + err.message); return; }
  loadRemoteBackup();
};
$("#rbTest").onclick = async () => {
  rbMsg("Teste …");
  const r = await api("/api/backups/remote/test", {method: "POST", body: rbBody()}).catch(err => ({ok: false, result: err.message}));
  $("#rbResult").textContent = (r.ok ? "✓ " : "✗ ") + DCI18N.t(r.result);
};
$("#rbSync").onclick = async () => {
  rbMsg("Übertrage …");
  try {
    const r = await api("/api/backups/remote/sync", {method: "POST"});
    rbMsg(`Übertragen: ${r.sent}, am Ziel gelöscht: ${r.deleted}, am Ziel vorhanden: ${r.remote_count}`);
  } catch (e) { rbMsg("Fehler: " + e.message); }
  loadRemoteBackup();
};

// ---------- Angemeldeter Benutzer ----------
let ME = null;
// Angemeldeten Benutzer holen und die Oberfläche nach Rolle zuschneiden. Das dient nur der Übersicht, die Rechte
// prüft der Server. Betrachter kommen auf ihre eigene Seite.
async function loadMe() {
  ME = await api("/api/me");
  if (ME.role === "betrachter") { location.href = "/ansicht"; return false; }
  const admin = ME.role === "admin";
  ["targets", "notify", "backup", "users"].forEach(v => $(`.tab[data-view=${v}]`).classList.toggle("hidden", !admin));
  $("#who").textContent = ME.auth_active ? (ME.user.display || ME.user.username) + " · " + DCI18N.t(ME.role_label) : "";
  DCI18N.ready.then(() => DCI18N.fromAccount(ME.lang));
  $("#pwBtn").classList.toggle("hidden", !ME.can_change_password);
  $("#logoutBtn").classList.toggle("hidden", !ME.auth_active || ME.user.source === "fenster" || ME.app);
  $("#noAuthBanner").classList.toggle("hidden", ME.auth_active);
  return true;
}
$("#logoutBtn").onclick = async () => { await api("/api/logout", {method: "POST"}).catch(() => {}); location.href = "/login"; };
$("#pwBtn").onclick = () => openDialog(`<h2 class="full">Passwort ändern</h2>
    <label class="full">Bisheriges Passwort<input name="old" type="password" autocomplete="current-password" required></label>
    <label>Neues Passwort<input name="new" type="password" autocomplete="new-password" minlength="8" required></label>
    <label>Wiederholen<input name="new2" type="password" autocomplete="new-password" required></label>`,
  async f => {
    if (f.elements.new.value !== f.elements.new2.value) throw new Error("Die neuen Passwörter stimmen nicht überein.");
    await api("/api/me/password", {method: "PUT", body: {old: f.elements.old.value, new: f.elements.new.value}});
  });
$("#noAuthGo").onclick = e => { e.preventDefault(); $(".tab[data-view=users]").click(); };

// ---------- Updates (nur Admin) ----------
const KIND = {docker: "Docker/Unraid", "linux-service": "Linux-Dienst", windows: "Windows-Programm", "windows-service": "Windows-Dienst", python: "Python"};
// Stand der Updatesuche im Reiter und als Hinweis oben anzeigen.
function showUpdate(u) {
  const when = u.checked_at ? new Date(u.checked_at * 1000).toLocaleString(DCI18N.locale()) : "noch nie";
  $("#updInfo").textContent = `Installiert: ${u.current} (${KIND[u.kind] || u.kind}) · Neueste: ${u.latest || "?"} · zuletzt gesucht: ${when}`
    + (u.error ? ` · Fehler: ${u.error}` : "");
  $("#updEnabled").checked = u.enabled;
  $("#updEnabled").disabled = u.env_disabled;
  $("#updInstall").classList.toggle("hidden", !u.can_install);
  $("#updInstall").disabled = ["installing", "restarting"].includes(u.status);
  $("#updHowto").textContent = u.newer ? u.howto : "";
  $("#updNotesBox").classList.toggle("hidden", !(u.newer && u.notes));
  $("#updNotes").textContent = u.notes || "";
  $("#updResult").textContent = u.status === "error" ? "Update fehlgeschlagen: " + u.error : (u.message || (u.newer ? "" : "Aktuell."));
  $("#updBanner").classList.toggle("hidden", !u.newer);
  $("#updBannerText").textContent = u.newer ? `Version ${u.latest} ist verfügbar (installiert: ${u.current}).` : "";
}
async function loadUpdate() { try { showUpdate(await api("/api/update")); } catch (e) { /* kein Admin */ } }
$("#updCheck").onclick = async () => { $("#updResult").textContent = "Suche …"; showUpdate(await api("/api/update/check", {method: "POST"})); };
$("#updEnabled").onchange = async e => showUpdate(await api("/api/update/settings", {method: "PUT", body: {enabled: e.target.checked}}));
$("#updBannerGo").onclick = e => { e.preventDefault(); $(".tab[data-view=backup]").click(); };
$("#updInstall").onclick = async () => {
  if (!confirm("Neue Version laden, Prüfsumme prüfen und das Programm neu starten?")) return;
  try { showUpdate(await api("/api/update/install", {method: "POST"})); } catch (e) { $("#updResult").textContent = e.message; return; }
  // Während des Neustarts antwortet der Server nicht; sobald die neue Version läuft, Seite neu laden.
  const t = setInterval(async () => {
    try { const u = await api("/api/update"); showUpdate(u); if (u.status === "error") clearInterval(t);
          if (!u.newer && u.status !== "restarting") { clearInterval(t); location.reload(); } }
    catch (e) { $("#updResult").textContent = "Neustart läuft … die Seite lädt gleich neu."; }
  }, 2000);
};

// Start: erst die Rolle klären, dann Daten laden und den Status laufend abfragen.
loadMe().then(ok => { if (ok) { loadAll().then(refreshStatus); setInterval(pollStatus, 2000); if (ME.role === "admin") loadUpdate(); } });
