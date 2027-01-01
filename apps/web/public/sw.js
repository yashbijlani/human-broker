// NameOne Web Push service worker. Pushes arrive even with every tab closed;
// notificationclick focuses an open tab or opens the app at the payload URL.
self.addEventListener("push", (event) => {
  let payload = { title: "NameOne", body: "You have a new message." };
  try {
    if (event.data) payload = { ...payload, ...event.data.json() };
  } catch {
    try {
      payload.body = event.data.text();
    } catch {
      /* keep default body */
    }
  }
  const url = payload.url || "/";
  event.waitUntil(
    self.registration.showNotification(payload.title || "NameOne", {
      body: payload.body || "",
      icon: "/favicon.svg",
      tag: payload.tag || undefined,
      data: { url },
    }),
  );
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const url = (event.notification.data && event.notification.data.url) || "/";
  event.waitUntil(
    (async () => {
      const clients = await self.clients.matchAll({
        type: "window",
        includeUncontrolled: true,
      });
      for (const client of clients) {
        if ("focus" in client) {
          await client.focus();
          if ("navigate" in client) await client.navigate(url);
          return;
        }
      }
      await self.clients.openWindow(url);
    })(),
  );
});
