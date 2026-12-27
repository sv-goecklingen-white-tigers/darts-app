// Minimaler Service Worker: macht die Seite installierbar, speichert aber nichts zwischen.
// So sehen alle immer sofort die neueste Version.
self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", e => e.waitUntil(self.clients.claim()));
self.addEventListener("fetch", () => {});
