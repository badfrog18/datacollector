// Sprachumschaltung der Weboberfläche.
// Die Oberfläche ist deutsch geschrieben. Dieses Skript ersetzt sichtbare Texte (auch später
// eingefügte, z. B. Fehlermeldungen vom Server) anhand von static/lang/<code>.json.
// Platzhalter {0}, {1} … in einem Schlüssel stehen für eingesetzte Werte.
// Elemente mit translate="no" oder der Klasse "notr" (Namen, Messwerte) bleiben unverändert.
"use strict";
(function () {
  const SRC = "de", KEY = "dc_lang";
  const CODE_RX = /^[a-z]{2,3}(-[A-Za-z]{2,4})?$/;
  let LANG = SRC, D = null, PATS = [], CACHE = new Map(), LANGS = null;
  const done = new WeakMap();   // Textknoten/Attribut -> zuletzt gesetzter Text
  const root = document.documentElement;

  // Sprache wählen: gespeicherte, sonst die erste passende des Browsers.
  function pick(avail) {
    const saved = localStorage.getItem(KEY);
    if (saved && avail[saved]) return saved;
    for (const l of (navigator.languages || [navigator.language || ""])) {
      const c = String(l).toLowerCase();
      if (avail[c]) return c;
      const b = c.split("-")[0];
      if (avail[b]) return b;
    }
    return avail.en ? "en" : SRC;
  }

  // Wörterbücher zusammenlegen: Was in der gewählten Sprache fehlt, kommt aus Englisch. Schlüssel mit Platzhaltern
  // werden zu Suchmustern, die längsten zuerst, damit das genaueste gewinnt.
  function build(dicts) {
    D = Object.assign({}, ...dicts.reverse());
    delete D._name;
    PATS = [];
    for (const [k, v] of Object.entries(D)) {
      if (!k.includes("{0}") || k.replace(/\{\d+\}|[\W\d_]/g, "").length < 3) continue;
      const parts = k.split(/\{(\d+)\}/);   // Text, Nummer, Text, Nummer, …, Text
      const lits = parts.filter((_, i) => i % 2 === 0), nums = parts.filter((_, i) => i % 2 === 1);
      if (new Set(nums).size === nums.length) PATS.push([lits, nums, v, k.length]);
    }
    PATS.sort((a, b) => b[3] - a[3]);
  }

  // Passt der Text auf die festen Teile mit beliebigem Text (mindestens ein Zeichen) dazwischen? Ohne regulären
  // Ausdruck, dessen Aufwand bei langen Gerätetexten quadratisch wuchs (wie _fit in app/i18n.py).
  function fit(lits, nums, s) {
    const last = lits.length - 1;
    if (!s.startsWith(lits[0]) || !s.endsWith(lits[last])) return null;
    const out = {}, end = s.length - lits[last].length;
    let pos = lits[0].length;
    for (let n = 1; n < last; n++) {
      const i = s.indexOf(lits[n], pos + 1);
      if (i < 0 || i + lits[n].length > end) return null;
      out[nums[n - 1]] = s.slice(pos, i);
      pos = i + lits[n].length;
    }
    if (pos >= end) return null;
    out[nums[last - 1]] = s.slice(pos, end);
    return out;
  }

  const SUFFIX = [" *", " …", "…", ":", " ↗", " ✓", " ▾", " ▸"];
  // Übersetzung suchen: genau, dann ohne angehängte Zeichen, dann über die Muster. Eingesetzte Werte werden selbst
  // wieder übersetzt; depth begrenzt diese Verschachtelung. null = nicht gefunden.
  function look(core, depth) {
    if (Object.prototype.hasOwnProperty.call(D, core)) return D[core];
    if (CACHE.has(core)) return CACHE.get(core);
    let r = null;
    for (const s of SUFFIX) {
      if (core.length > s.length && core.endsWith(s)) {
        const x = look(core.slice(0, -s.length).trimEnd(), depth);
        if (x != null) { r = x + s; break; }
      }
    }
    if (r == null && core.startsWith("+ ")) { const x = look(core.slice(2), depth); if (x != null) r = "+ " + x; }
    if (r == null && depth < 3 && /[A-Za-zÄÖÜäöüß]{2}/.test(core)) {
      for (const [lits, nums, tpl] of PATS) {
        const m = fit(lits, nums, core);
        if (!m) continue;
        r = tpl.replace(/\{(\d+)\}/g, (all, i) => {
          const g = m[i];
          if (g == null) return all;
          const t = look(g.trim(), depth + 1);
          return t != null ? g.replace(g.trim(), t) : g;
        });
        break;
      }
    }
    if (CACHE.size > 20000) CACHE.clear();
    CACHE.set(core, r);
    return r;
  }

  // Text übersetzen; Leerraum außen bleibt, Unbekanntes bleibt deutsch.
  function tr(s) {
    if (!D || s == null) return s;
    s = String(s);
    const core = s.trim();
    if (!core || !/[A-Za-zÄÖÜäöüß]/.test(core)) return s;
    const r = look(core, 0);
    if (r != null) return s.replace(core, r);
    if (core.includes("\n")) {   // mehrzeilige Meldungen zeilenweise
      const lines = s.split("\n");
      let changed = false;
      const out = lines.map(l => { const t = tr(l); if (t !== l) changed = true; return t; });
      if (changed) return out.join("\n");
    }
    return s;
  }

  const SKIP = new Set(["SCRIPT", "STYLE", "TEXTAREA", "CODE", "PRE", "NOSCRIPT"]);
  // Liegt das Element in einem Bereich, der nicht übersetzt werden darf?
  function skipped(el) {
    for (let e = el; e && e !== root; e = e.parentElement) {
      if (SKIP.has(e.tagName) || e.getAttribute("translate") === "no" || e.classList.contains("notr") || e.isContentEditable) return true;
    }
    return false;
  }

  // „done“ merkt sich das Ergebnis je Knoten, sonst würde die eigene Änderung den Beobachter endlos auslösen.
  // OPTION ohne value behält den deutschen Text als Wert, weil der Server ihn so erwartet.
  function doText(n) {
    if (done.get(n) === n.data) return;
    const p = n.parentElement;
    if (!p || skipped(p)) return;
    const t = tr(n.data);
    if (t !== n.data) {
      if (p.tagName === "OPTION" && !p.hasAttribute("value")) p.setAttribute("value", n.data.trim());
      n.data = t;
    }
    done.set(n, n.data);
  }

  const ATTRS = ["placeholder", "title", "aria-label", "data-tip"];
  function doAttrs(el) {
    if (skipped(el)) return;
    for (const a of ATTRS) {
      const v = el.getAttribute(a);
      if (!v) continue;
      const m = done.get(el) || {};
      if (m[a] === v) continue;
      const t = tr(v);
      if (t !== v) el.setAttribute(a, t);
      m[a] = t; done.set(el, m);
    }
    if (el.tagName === "INPUT" && (el.type === "button" || el.type === "submit") && el.value) {
      const t = tr(el.value); if (t !== el.value) el.value = t;
    }
  }

  // Element samt Inhalt übersetzen.
  function walk(node) {
    if (node.nodeType === 3) { doText(node); return; }
    if (node.nodeType !== 1 && node.nodeType !== 9 && node.nodeType !== 11) return;
    if (node.nodeType === 1) {
      if (SKIP.has(node.tagName)) return;
      doAttrs(node);
    }
    const w = document.createTreeWalker(node, NodeFilter.SHOW_TEXT | NodeFilter.SHOW_ELEMENT);
    let n;
    while ((n = w.nextNode())) {
      if (n.nodeType === 3) doText(n); else doAttrs(n);
    }
  }

  function translateAll() {
    if (!D) return;
    document.title = tr(document.title);
    walk(document.body || root);
  }

  // Dialoge des Browsers ebenfalls übersetzen
  const _alert = window.alert.bind(window), _confirm = window.confirm.bind(window), _prompt = window.prompt.bind(window);
  window.alert = m => _alert(tr(m));
  window.confirm = m => _confirm(tr(m));
  window.prompt = (m, d) => _prompt(tr(m), d);

  // Später eingefügte Inhalte automatisch übersetzen; der übrige Code muss sich nicht darum kümmern.
  const obs = new MutationObserver(list => {
    if (!D) return;
    for (const m of list) {
      if (m.type === "characterData") doText(m.target);
      else if (m.type === "attributes") doAttrs(m.target);
      else m.addedNodes.forEach(walk);
    }
  });

  async function getJson(url) {
    const r = await fetch(url, {credentials: "same-origin"});
    if (!r.ok) throw new Error(r.status);
    return r.json();
  }

  // Zahlen- und Datumsformat zur Sprache; Deutsch in österreichischer Schreibweise.
  function locale() { return LANG === "de" ? "de-AT" : LANG; }

  // Sprache umstellen. Neu laden ist nötig, weil die deutschen Originale nach dem Ersetzen weg sind.
  async function setLang(code, opts = {}) {
    if (!CODE_RX.test(code)) return;
    localStorage.setItem(KEY, code);
    if (opts.save !== false) {
      try { await fetch("/api/me/lang", {method: "PUT", headers: {"Content-Type": "application/json", "X-DC": "1"}, body: JSON.stringify({lang: code})}); }
      catch (e) { /* nicht angemeldet: nur im Browser merken */ }
    }
    location.reload();
  }

  // Auswahlfeld: in jedes Element mit class="langSlot"
  function selector() {
    if (!LANGS) return;
    document.querySelectorAll(".langSlot").forEach(slot => {
      if (slot.querySelector("select")) return;
      const s = document.createElement("select");
      s.className = "langSel"; s.setAttribute("translate", "no"); s.title = "Sprache / Language";
      s.setAttribute("aria-label", "Sprache / Language");
      for (const [c, n] of Object.entries(LANGS)) {
        const o = document.createElement("option"); o.value = c; o.textContent = n; o.selected = c === LANG; s.appendChild(o);
      }
      s.onchange = () => setLang(s.value);
      slot.appendChild(s);
    });
  }

  // Start: bis die Texte ersetzt sind, hält die Klasse i18n-wait die Seite verborgen (kein Aufblitzen von
  // Deutsch).
  async function init() {
    try {
      LANGS = (await getJson("/api/i18n")).languages || {de: "Deutsch"};
    } catch (e) { LANGS = {de: "Deutsch"}; }
    LANG = pick(LANGS);
    root.lang = LANG;
    if (LANG !== SRC) {
      const files = [LANG];
      if (LANG !== "en" && LANGS.en) files.push("en");
      try {
        build(await Promise.all(files.map(c => getJson(`/static/lang/${c}.json?v=${encodeURIComponent(window.DC_VERSION || "")}`).catch(() => ({})))));
      } catch (e) { D = null; }
    }
    const start = () => {
      if (D) {
        translateAll();
        obs.observe(document.body, {subtree: true, childList: true, characterData: true, attributes: true, attributeFilter: ATTRS});
      }
      selector();
      root.classList.remove("i18n-wait");
      window.dispatchEvent(new Event("dc-i18n"));
    };
    if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start); else start();
  }

  // Sprache aus dem Benutzerkonto übernehmen (anderer Browser): einmal neu laden
  function fromAccount(lang) {
    if (lang && LANGS && LANGS[lang] && lang !== localStorage.getItem(KEY)) {
      localStorage.setItem(KEY, lang);
      if (lang !== LANG) location.reload();
    }
  }

  setTimeout(() => root.classList.remove("i18n-wait"), 2500);   // nie dauerhaft unsichtbar
  window.DCI18N = {t: s => tr(s), lang: () => LANG, locale, setLang, fromAccount, ready: init()};
})();
