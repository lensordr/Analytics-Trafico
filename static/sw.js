'use strict';
// Makes MalcomTrans installable as an app (opens in its own window, not a new browser tab).
// Nothing is cached: every request goes to the server, so the data is always the current one.
self.addEventListener('install',()=>self.skipWaiting());
self.addEventListener('activate',event=>event.waitUntil(self.clients.claim()));
// A request that fails (server busy a moment) is tried once more.
// Other sites (the Maestro page's font and Excel library) are left to the browser.
self.addEventListener('fetch',event=>{if(event.request.method!=='GET'||event.request.mode==='navigate'||new URL(event.request.url).origin!==location.origin)return;event.respondWith(fetch(event.request).catch(()=>new Promise(r=>setTimeout(r,300)).then(()=>fetch(event.request))));});
