/* Service Worker КТИ Мобайл WEB.
 * Оболочка приложения кэшируется по версии (относительные пути — работает
 * и в подпапке GitHub Pages /<repo>/). schedule.json НИКОГДА не кэшируется:
 * запрос уходит в сеть, а приложение хранит проверенные данные в IndexedDB.
 * Новая версия ждёт подтверждения пользователя (кнопка «Обновить приложение»),
 * без внезапной перезагрузки и без потери данных.
 */
const SHELL_VERSION = '1.0.1';
const CACHE_PREFIX = 'kti-shell-';
const CACHE_NAME = `${CACHE_PREFIX}${SHELL_VERSION}`;
const SHELL_ASSETS = [
  './',
  './index.html',
  './styles.css',
  './manifest.webmanifest',
  './js/app.js',
  './js/config.js',
  './js/time.js',
  './js/schedule-logic.js',
  './js/validation.js',
  './js/store.js',
  './js/net.js',
  './icons/icon-192.png',
  './icons/icon-512.png',
  './icons/apple-touch-icon.png',
  './icons/favicon-32.png',
];

function scopeUrl(rel) {
  return new URL(rel, self.registration.scope).href;
}

self.addEventListener('install', (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME).then((cache) =>
      cache.addAll(SHELL_ASSETS.map((rel) => new Request(scopeUrl(rel), { cache: 'reload' }))),
    ),
  );
  // Не вызываем skipWaiting: новая версия ждёт решения пользователя.
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    (async () => {
      const keys = await caches.keys();
      await Promise.all(
        keys
          .filter((key) => key.startsWith(CACHE_PREFIX) && key !== CACHE_NAME)
          .map((key) => caches.delete(key)),
      );
      await self.clients.claim();
    })(),
  );
});

self.addEventListener('message', (event) => {
  if (event.data && event.data.type === 'SKIP_WAITING') {
    self.skipWaiting();
  }
});

self.addEventListener('fetch', (event) => {
  const request = event.request;
  if (request.method !== 'GET') return;
  const url = new URL(request.url);
  if (url.origin !== self.location.origin) return;

  // Расписание — только сеть, без кэша service worker.
  if (url.pathname.endsWith('/schedule.json')) {
    return;
  }

  if (request.mode === 'navigate') {
    event.respondWith(
      (async () => {
        try {
          const net = await fetch(request);
          if (net && net.ok) return net;
        } catch {
          /* офлайн — отдаём оболочку из кэша */
        }
        const cache = await caches.open(CACHE_NAME);
        const cached =
          (await cache.match(scopeUrl('./index.html'))) || (await cache.match(scopeUrl('./')));
        if (cached) return cached;
        return new Response('Нет подключения к интернету', {
          status: 503,
          headers: { 'Content-Type': 'text/plain; charset=utf-8' },
        });
      })(),
    );
    return;
  }

  event.respondWith(
    (async () => {
      const cache = await caches.open(CACHE_NAME);
      const cached = await cache.match(request);
      if (cached) return cached;
      try {
        const net = await fetch(request);
        return net;
      } catch {
        return new Response('', { status: 504, statusText: 'Offline' });
      }
    })(),
  );
});
