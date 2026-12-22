/* Service worker du Calendrier des pompiers (servi à l'adresse /sw.js).
   Il ne fait que deux choses :
   - afficher les notifications envoyées par le Pi (« Votre tournée : … ») ;
   - ouvrir l'appli quand on touche une notification.
   Il ne met rien en cache : la page et ses saisies hors ligne fonctionnent comme avant.
   SPDX-License-Identifier: AGPL-3.0-or-later */
self.addEventListener('install', () => self.skipWaiting());
self.addEventListener('activate', e => e.waitUntil(self.clients.claim()));

self.addEventListener('push', e => {
  let d = {};
  try { d = e.data ? e.data.json() : {}; } catch (_) { d = {corps: e.data ? e.data.text() : ''}; }
  e.waitUntil(self.registration.showNotification(d.titre || 'Calendrier des pompiers', {
    body: d.corps || '',
    icon: '/static/icones/icone-192.png',
    badge: '/static/icones/icone-192.png',
    tag: d.url || 'calendrier',          // une nouvelle notification de la même tournée remplace l'ancienne
    data: {url: d.url || '/'},
  }));
});

self.addEventListener('notificationclick', e => {
  e.notification.close();
  // Seulement une adresse de ce site (jamais un lien vers ailleurs)
  const cible = new URL(e.notification.data && e.notification.data.url || '/', self.location.origin);
  if (cible.origin !== self.location.origin) return;
  e.waitUntil((async () => {
    const fenetres = await self.clients.matchAll({type: 'window', includeUncontrolled: true});
    for (const f of fenetres) {
      if (new URL(f.url).origin === cible.origin) { await f.focus(); return f.navigate(cible.href); }
    }
    return self.clients.openWindow(cible.href);
  })());
});
