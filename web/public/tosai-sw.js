const SHELL = "tosai-public-shell-v1";
const OFFLINE = "/tosai-offline.html";

self.addEventListener("install", (event) => {
  event.waitUntil(caches.open(SHELL).then((cache) =>
    cache.add(new Request(OFFLINE, { credentials: "omit", cache: "reload", redirect: "error" }))));
});

self.addEventListener("activate", (event) => {
  event.waitUntil(caches.keys().then((names) =>
    Promise.all(names.filter((name) => name.startsWith("tosai-public-shell-") && name !== SHELL)
      .map((name) => caches.delete(name)))));
});

self.addEventListener("fetch", (event) => {
  const { request } = event;
  const url = new URL(request.url);
  if (request.method !== "GET" || request.mode !== "navigate" || url.origin !== self.location.origin
      || url.pathname !== "/" || url.search) return;
  event.respondWith(fetch(request).catch(async () =>
    (await caches.match(OFFLINE, { cacheName: SHELL })) ?? Response.error()));
});
