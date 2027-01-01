"use strict";
// Local demo: no web content, customer data, host permissions or remote scripts.
importScripts("offerwatch_renew_encore.js", "offerwatch_renew_doorbell.js");
const storage = chrome.storage.session,
  boot = crypto.randomUUID();
const read = async () => (await storage.get("trial")).trial;
const save = (trial) => storage.set({ trial });
const serialized = (fn) => navigator.locks.request("ow-demo", fn);
const alarm = (type, id) => type + "-" + id;
function packet(w, rev) {
  const rows = [
    [w.created - 1000, 102000],
    [w.created, 100000],
    [w.created + 1, 99000],
    [w.open - 100, w.scene === "steady" ? 100000 : 102000],
    [w.open, 100000],
    [w.open + 240, 100000],
  ];
  const csv = [
    Encore.header,
    ...rows.map(([t, value], i) =>
      [
        "CartLab",
        "Mug",
        "63122",
        i + 1,
        t,
        value - 4000,
        4000,
        1,
        i < 4 ? t + 30000 : w.until,
      ].join(","),
    ),
  ].join("\n");
  return Encore.serialize(
    Encore.publish(Encore.series(csv), rev, w.kind),
    w.html,
  );
}
async function hide(id, reason) {
  const w = await read();
  if (!w || id !== w.id || w.done) return;
  await chrome.alarms.clear(alarm("start", id));
  const removed = await chrome.notifications.clear(id);
  await save({
    ...w,
    done: true,
    reason,
    removed,
    closed: Date.now(),
    closeBoot: boot,
  });
  await chrome.alarms.clear(alarm("close", id));
}
async function begin(kind, html, scene, { backup = true, wait = 2000 } = {}) {
  if (
    !["now", "last", "both"].includes(kind) ||
    typeof html !== "boolean" ||
    !["clear", "gap", "steady", "stock"].includes(scene)
  )
    throw Error("hold");
  const old = await read();
  if (old && !old.done) await hide(old.id, "cancel");
  const created = Date.now(),
    open = created + wait,
    until = open + 1800,
    id = crypto.randomUUID();
  const w = {
    created,
    open,
    until,
    kind,
    html,
    scene,
    id,
    backup,
    scheduledBy: boot,
    status: "scheduled",
    done: false,
  };
  const first = Encore.read(packet(w, 2));
  w.watch = Doorbell.start(
    Encore.remember(first, "sku,budget_krw\nMug,100000\n"),
    true,
  );
  await save(w);
  if (backup)
    await chrome.alarms.create(alarm("close", id), { when: until - 120 });
  await chrome.alarms.create(alarm("start", id), {
    when: open + (scene === "gap" ? 380 : 0),
  });
  return w;
}
async function fire(id) {
  const w = await read();
  if (!w || id !== w.id || w.done || w.status !== "scheduled") return;
  w.fired = Date.now();
  w.fireBoot = boot;
  // Consume the single attempt before handing off to the OS.
  w.status = "pending";
  await save(w);
  const first = Doorbell.enter(w.watch, packet(w, 3), Date.now());
  if (first.status !== "quiet") throw Error("unexpected first price");
  const rev = w.scene === "gap" ? 6 : 5;
  const result = Doorbell.enter(first.next, packet(w, rev), Date.now());
  if (result.status !== "inspect") {
    await save({ ...w, status: result.status, done: true });
    return;
  }
  w.watch = result.next;
  const bill = {
    shop: "CartLab",
    zone: "63122",
    sku: "Mug",
    rev,
    quantity: 1,
    currency: "KRW",
    total: 100000,
    available: w.scene !== "stock",
    end: w.until,
    checked: Date.now(),
  };
  w.status = Doorbell.check(w.watch, bill, Date.now());
  if (w.status !== "candidate") {
    await save({ ...w, done: true });
    return;
  }
  await chrome.notifications.create(id, notice(bill.total));
  w.requested = Date.now();
  w.status = "requested";
  await save(w);
  setTimeout(
    () => serialized(() => hide(id, "timer")),
    Math.max(0, w.until - 120 - Date.now()),
  );
}
function notice(total) {
  return {
    type: "basic",
    iconUrl: "clock.png",
    title: "실습 · Mug " + total.toLocaleString("ko-KR") + "원",
    message: "가상 상품 1개 · 배송비 포함 · 주문 없음",
    silent: true,
    requireInteraction: true,
  };
}
chrome.alarms.onAlarm.addListener((a) => {
  const pos = a.name.indexOf("-"),
    cmd = a.name.slice(0, pos),
    id = a.name.slice(pos + 1);
  if (cmd === "start")
    serialized(() => fire(id)).catch(() => serialized(() => hide(id, "error")));
  if (cmd === "close") serialized(() => hide(id, "alarm"));
});
chrome.runtime.onMessage.addListener((m, sender, respond) => {
  if (
    sender.id !== chrome.runtime.id ||
    sender.url !== chrome.runtime.getURL("popup.html")
  )
    return;
  serialized(async () => {
    if (m.op === "start") await begin(m.kind, m.html, m.scene);
    else if (m.op === "cancel") {
      const w = await read();
      if (w) await hide(w.id, "cancel");
    } else if (m.op !== "read") throw Error("hold");
    const w = await read();
    if (!w) return { status: "ready" };
    return { status: w.status, done: w.done, reason: w.reason, until: w.until };
  }).then(respond, () => respond({ status: "error" }));
  return true;
});
