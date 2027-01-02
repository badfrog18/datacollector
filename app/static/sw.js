"use strict";
// Service Worker für die installierbare Web-App (PWA).
// Hält nur die Oberfläche (HTML/JS/CSS/Symbole) vor, damit die App schnell startet und ohne Netz
// eine Seite statt einer Browser-Fehlermeldung zeigt. Messwerte und alle /api-Aufrufe gehen immer
// direkt an den Server und werden nie zwischengespeichert.
const CACHE = "dc-shell-v1";
const SHELL = ["/dashboard", "/static/style.css", "/static/i18n.js", "/static/tree.js", "/static/dashboard.js",
  "/static/icon-192.png", "/static/favicon-32.png"];

self.addEventListener("install", e => {
  e.waitUntil(caches.open(CACHE).then(c => c.addAll(SHELL)).catch(() => {}).then(() => self.skipWaiting()));
});

self.addEventListener("activate", e => {
  e.waitUntil(caches.keys().then(keys => Promise.all(keys.filter(k => k !== CACHE).map(k => caches.delete(k))))
    .then(() => self.clients.claim()));
});

self.addEventListener("fetch", e => {
  const req = e.request, url = new URL(req.url);
  if (req.method !== "GET" || url.origin !== location.origin) return;
  const shell = url.pathname === "/dashboard" || url.pathname.startsWith("/static/");
  if (!shell) return;   // /api, Anmeldung usw.: Browser ganz normal
  // Netz zuerst (immer aktuelle Version), bei Ausfall die zuletzt geladene
  e.respondWith(fetch(req).then(r => {
    if (r.ok && !r.redirected && r.type === "basic") {
      const copy = r.clone();
      caches.open(CACHE).then(c => c.put(req, copy)).catch(() => {});
    }
    return r;
  }).catch(() => caches.match(req, {ignoreSearch: true}).then(r => r || new Response(
    "<!DOCTYPE html><meta charset=utf-8><meta name=viewport content='width=device-width'><title>Datencollector</title>" +
    "<p style='font:16px system-ui;padding:24px'>Datencollector nicht erreichbar. / Datacollector not reachable.</p>",
    {status: 503, headers: {"Content-Type": "text/html; charset=utf-8"}}))));
});
