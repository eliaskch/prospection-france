// Reçoit le signal du serveur et affiche la notification. Ne garde rien en mémoire.
'use strict';
self.addEventListener('install', () => self.skipWaiting());
self.addEventListener('activate', e => e.waitUntil(self.clients.claim()));
self.addEventListener('push', e => e.waitUntil((async () => {
  let n = {title: 'EK Development', body: 'Quelque chose t\'attend dans ton CRM.', url: '/#avis'};
  try { const r = await fetch('/api/dbv/notice', {credentials: 'same-origin'}); if (r.ok) n = await r.json(); } catch { /* hors ligne ou déconnecté : le texte simple suffit */ }
  await self.registration.showNotification(n.title, {body: n.body, icon: '/static/dbv/icon.png', tag: 'dbv', data: n.url});
})()));
self.addEventListener('notificationclick', e => {
  e.notification.close();
  e.waitUntil((async () => {
    const url = new URL(e.notification.data || '/', self.location.origin).href;
    for (const c of await self.clients.matchAll({type: 'window'})) if ('navigate' in c) { try { await c.navigate(url); return await c.focus(); } catch { /* page non contrôlée : on en ouvre une */ } }
    return self.clients.openWindow(url);
  })());
});
