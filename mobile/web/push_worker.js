/* Imported by the existing Workbox worker. Payloads contain only app routes. */
'use strict';

const pushRoutes = new Set([
  '/home', '/home?push=player', '/home?push=program', '/home?push=nutrition',
  '/coach/alerts?push=coach', '/coach/requests?push=coach',
  '/player-notifications?push=player', '/food-swap-requests?push=player',
  '/home?push=progress',
  // Kind-push buttons (#983); the app runs the action when it opens.
  '/home?nudge=short', '/home?nudge=tomorrow', '/home?nudge=choose',
  '/home?voice=strict', '/home?voice=gentle', '/home?voice=ask',
]);

function pushTarget(route) {
  const safe = pushRoutes.has(route) ? route : '/home';
  return new URL(`.${safe}`, self.registration.scope).href;
}

function receiptEndpoint(raw) {
  if (typeof raw !== 'string' || !raw) return null;
  try {
    const parsed = new URL(raw);
    if (parsed.protocol !== 'https:' && parsed.protocol !== 'http:') return null;
    if (!parsed.pathname.endsWith('/push/receipts')) return null;
    return parsed.href;
  } catch (_) {
    return null;
  }
}

async function reportReceipt(url, token, kind) {
  if (!url || !token || typeof fetch !== 'function') return;
  try {
    await fetch(url, {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({token, kind}),
      keepalive: true,
    });
  } catch (_) {
    // Receipt reporting is best-effort and must never fail notification handling.
  }
}

// Store before display for at-most-once presentation, including sender timeouts
// after the push service accepted a request and concurrent deliveries.
async function firstPush(tag) {
  const db = await new Promise((resolve, reject) => {
    const request = indexedDB.open('mayos-push-seen', 1);
    request.onupgradeneeded = () => request.result.createObjectStore('seen');
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  });
  try {
    return await new Promise((resolve, reject) => {
      const tx = db.transaction('seen', 'readwrite');
      const store = tx.objectStore('seen');
      let fresh = false;
      const read = store.get(tag);
      read.onsuccess = () => {
        fresh = read.result === undefined;
        if (fresh) store.put(Date.now(), tag);
      };
      tx.oncomplete = () => resolve(fresh);
      tx.onerror = () => reject(tx.error);
      tx.onabort = () => reject(tx.error);
    });
  } finally {
    db.close();
  }
}

self.addEventListener('push', event => {
  event.waitUntil((async () => {
    let payload;
    try { payload = event.data.json(); } catch (_) { return; }
    if (!payload || typeof payload.tag !== 'string' || typeof payload.body !== 'string') return;
    if (!(await firstPush(payload.tag))) return;
    const title = typeof payload.title === 'string' && payload.title ? payload.title : 'MAYOS';
    const buttons = Array.isArray(payload.actions) ? payload.actions.slice(0, 2) : [];
    const routes = {};
    const actions = buttons
      .filter(button => button && typeof button.title === 'string' && typeof button.url === 'string')
      .map((button, index) => {
        routes[`a${index}`] = pushTarget(button.url);
        return {action: `a${index}`, title: button.title};
      });
    const receiptToken = typeof payload.receipt_token === 'string' && payload.receipt_token
      ? payload.receipt_token : null;
    const receiptUrl = receiptEndpoint(payload.receipt_url);
    const data = {url: pushTarget(payload.url), routes};
    if (receiptToken && receiptUrl) {
      data.receiptToken = receiptToken;
      data.receiptUrl = receiptUrl;
    }
    await self.registration.showNotification(title, {
      body: payload.body, tag: payload.tag, renotify: false,
      icon: new URL('mayos-icon-192.png', self.registration.scope).href,
      data,
      actions,
    });
    if (receiptToken && receiptUrl) {
      await reportReceipt(receiptUrl, receiptToken, 'shown');
    }
  })());
});

self.addEventListener('notificationclick', event => {
  event.notification.close();
  event.waitUntil((async () => {
    const data = event.notification.data || {};
    const receipt = reportReceipt(
      receiptEndpoint(data.receiptUrl),
      typeof data.receiptToken === 'string' ? data.receiptToken : null,
      'tapped',
    );
    const supplied = (event.action && data.routes && data.routes[event.action]) || data.url;
    const allowed = [...pushRoutes].map(pushTarget);
    const target = allowed.includes(supplied) ? supplied : pushTarget('/home');
    const windows = await self.clients.matchAll({type: 'window', includeUncontrolled: true});
    let opened = false;
    for (const client of windows) {
      if (client.url.startsWith(self.registration.scope) && 'navigate' in client) {
        await client.navigate(target);
        await client.focus();
        opened = true;
        break;
      }
    }
    if (!opened) {
      await self.clients.openWindow(target);
    }
    await receipt;
  })());
});
