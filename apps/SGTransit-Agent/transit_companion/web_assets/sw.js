'use strict';
// No fetch handler, journey cache, background sync or background data collection.
self.addEventListener('install', event => event.waitUntil(self.skipWaiting()));
self.addEventListener('activate', event => event.waitUntil(self.clients.claim()));
self.addEventListener('push', event => {
  // Deliberately ignore payloads: no route or passenger details on the lock screen.
  event.waitUntil(self.registration.showNotification('SGTransit Companion', {
    body:'出行参考有更新，请打开应用查看。提醒仅供参考。',
    icon:'/icon-192.png', badge:'/icon-192.png', tag:'companion-update'
  }));
});
self.addEventListener('notificationclick', event => {
  event.notification.close();
  event.waitUntil((async () => {
    const clients=await self.clients.matchAll({type:'window',includeUncontrolled:true});
    const root=new URL('/',self.location.origin).href;
    for(const client of clients){if(client.url===root){await client.focus();return;}}
    await self.clients.openWindow('/');
  })());
});
