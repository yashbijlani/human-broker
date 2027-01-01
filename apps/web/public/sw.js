// NameOne Web Push service worker. If any NameOne window is visible, the push
// is handed to the app (in-app popup) instead of an OS notification; otherwise
// show a system notification even with every tab closed.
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
  event.waitUntil(
    (async () => {
      const clients = await self.clients.matchAll({
        type: "window",
        includeUncontrolled: true,
      });
      const visible = clients.filter((c) => c.visibilityState === "visible");
      const focused = visible.find((c) => c.focused) || visible[0];
      if (focused) {
        focused.postMessage({ type: "nameone:push", payload });
        return;
      }
      await self.registration.showNotification(payload.title || "NameOne", {
        body: payload.body || "",
        icon: "/favicon.svg",
        tag: payload.tag || undefined,
        data: {
          url: payload.url || "/",
          conversationId: payload.conversation_id || null,
        },
      });
    })(),
  );
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const url = (event.notification.data && event.notification.data.url) || "/";
  const conversationId =
    event.notification.data && event.notification.data.conversationId;
  event.waitUntil(
    (async () => {
      const clients = await self.clients.matchAll({
        type: "window",
        includeUncontrolled: true,
      });
      const target = clients.find((c) => c.focused) || clients[0];
      if (target) {
        await target.focus();
        if (conversationId) {
          target.postMessage({
            type: "nameone:open-conversation",
            conversationId,
          });
        }
        if ("navigate" in target) await target.navigate(url);
        return;
      }
      await self.clients.openWindow(url);
    })(),
  );
});
