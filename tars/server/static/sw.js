/* Service worker: оболочка интерфейса открывается без интернета.

Файлы интерфейса берём из сети-first: после обновления программы
пользователь сразу видит новую версию, а не старую из кэша.
Кэш работает только когда сети нет.
Ответы других доменов не кэшируются: они к программе не относятся.
*/

const CACHE = "tars-shell-v5";
const SHELL = [
  "/",
  "/index.html",
  "/sw.js",
];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(CACHE).then((cache) => cache.addAll(SHELL)).then(() => self.skipWaiting())
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys().then((keys) => Promise.all(
      keys.filter((key) => key !== CACHE).map((key) => caches.delete(key))
    )).then(() => self.clients.claim())
  );
});

function notLoaded() {
  return new Response(
    "Программа не открылась: нет связи с компьютером. " +
      "Запустите ТАРС и откройте адрес заново.",
    { status: 504, headers: { "Content-Type": "text/plain; charset=utf-8" } }
  );
}

// Оболочка: одна повторная попытка сети, потом свежий index.html из кэша.
// Пустого ответа быть не должно: телефон увидел бы белый экран.
async function shellFromNetwork(request) {
  let response;
  try {
    response = await fetch(request);
  } catch (first) {
    try {
      response = await fetch("/index.html");
    } catch (second) {
      const cached = await caches.match("/index.html");
      return cached || notLoaded();
    }
  }
  if (response && response.ok) {
    const copy = response.clone();
    caches.open(CACHE).then((cache) => cache.put("/index.html", copy));
  }
  return response;
}

self.addEventListener("fetch", (event) => {
  const request = event.request;
  if (request.method !== "GET") {
    return;
  }
  const url = new URL(request.url);
  if (url.origin !== self.location.origin) {
    return;
  }
  const wantsHtml = (request.headers.get("accept") || "").includes("text/html");
  if (request.mode === "navigate" || wantsHtml) {
    event.respondWith(shellFromNetwork(request));
    return;
  }
  if (url.pathname.includes("/api/")) {
    event.respondWith(fetch(request).catch(() => caches.match("/index.html")));
    return;
  }
  event.respondWith(
    fetch(request).then((response) => {
      if (response.ok) {
        const copy = response.clone();
        caches.open(CACHE).then((cache) => cache.put(request, copy));
      }
      return response;
    }).catch(() => caches.match(request).then((cached) =>
      cached || caches.match("/index.html")))
  );
});