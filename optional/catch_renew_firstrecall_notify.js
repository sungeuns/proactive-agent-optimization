// Classic service worker helper. Only pass authenticated decisions and a
// device-local, opaque slot that is never reassigned across users or shops.
// Run inside event.waitUntil. This does not subscribe to any external service.
"use strict";

async function applyFirstRecall(slot, event, canShow) {
  if (typeof slot !== "string" || !/^[a-zA-Z0-9_-]{1,64}$/.test(slot))
    throw new TypeError("slot");
  function read(v) {
    const pos = (n) => Number.isSafeInteger(n) && n > 0;
    if (
      !v ||
      typeof v !== "object" ||
      Object.keys(v).sort().join() !== "krw,seq,until" ||
      !pos(v.seq) ||
      !pos(v.until) ||
      (v.krw !== null && !pos(v.krw))
    )
      throw new TypeError("decision");
    return { seq: v.seq, until: v.until, krw: v.krw };
  }
  const incoming = event === null ? null : read(event);
  const tag = "OfferWatch.Recall." + slot;
  return navigator.locks.request(tag, async () => {
    const db = await caches.open("OfferWatch.Recall.v1");
    const key = new URL("/.offerwatch/recall/" + slot, self.location.origin);
    const prior = await db.match(key);
    let state = prior ? read(await prior.json()) : null;
    let action = "inspect";
    if (incoming) {
      if (!state || incoming.seq > state.seq) {
        action = "advance";
        state = incoming;
      } else if (incoming.seq < state.seq) action = "old";
      else if (incoming.until === state.until && incoming.krw === state.krw)
        action = "repeat";
      else {
        // Never choose a price when two authoritative decisions disagree.
        action = "conflict";
        state.krw = null;
      }
    }
    // Persist first. A replay after a crash must not post a second copy.
    if (action === "advance" || action === "conflict")
      await db.put(key, new Response(JSON.stringify(state)));
    let requested = false,
      closed = 0;
    if (Notification.permission !== "granted")
      return { action, requested, closed, status: "unavailable" };
    const registry = self.registration;
    const active = () =>
      state && state.krw !== null && Date.now() < state.until;
    const matches = (n) =>
      active() &&
      n.data?.seq === state.seq &&
      n.data?.until === state.until &&
      n.data?.krw === state.krw;
    const rows = () => registry.getNotifications({ tag });
    for (const n of await rows())
      if (n.tag === tag && !matches(n)) {
        n.close();
        closed++;
      }
    if (
      action === "advance" &&
      active() &&
      typeof canShow === "function" &&
      (await canShow()) === true &&
      active() &&
      Notification.permission === "granted"
    ) {
      await registry.showNotification("OfferWatch", {
        tag,
        body: state.krw + " KRW",
        data: state,
        silent: true,
        renotify: false,
        requireInteraction: true,
      });
      requested = true;
    }
    const list = await rows();
    let status = "empty";
    if (Notification.permission !== "granted") status = "unavailable";
    else if (list.length === 1 && matches(list[0])) status = "listed";
    else if (list.length) {
      status = "retry";
      for (const n of list)
        if (n.tag === tag && !matches(n)) {
          n.close();
          closed++;
        }
    }
    return { action, requested, closed, status };
  });
}
