"use strict";
importScripts("offerwatch_renew_wake.js", "render.js", "seller.js");
const id = "shelf",
  bootId = crypto.randomUUID();
const readJob = async () => (await chrome.storage.local.get("job")).job;
const saveJob = (job) => chrome.storage.local.set({ job });
let chain = Promise.resolve();
function serial(fn) {
  const work = chain.then(fn, fn);
  chain = work.catch(() => {});
  return work;
}
async function icon() {
  const c = new OffscreenCanvas(64, 64),
    g = c.getContext("2d");
  g.fillStyle = "#0a5140";
  g.fillRect(0, 0, 64, 64);
  g.lineWidth = 7;
  g.lineJoin = g.lineCap = "round";
  g.strokeStyle = "#d7fa86";
  g.beginPath();
  g.moveTo(12, 34);
  g.lineTo(24, 44);
  g.lineTo(50, 20);
  g.stroke();
  return (
    "data:image/png;base64," +
    btoa(
      String.fromCharCode(
        ...new Uint8Array(await (await c.convertToBlob()).arrayBuffer()),
      ),
    )
  );
}
async function clear() {
  await chrome.alarms.clearAll();
  await chrome.notifications.clear(id);
}
async function cancel() {
  await chrome.storage.local.remove("job");
  await clear();
}
async function arm(config) {
  const plan = await shelfShop.plan(config);
  if ((await chrome.notifications.getPermissionLevel()) !== "granted")
    throw Error("denied");
  if (
    !Array.isArray(plan.times) ||
    plan.times.length < 1 ||
    plan.times.length > 2 ||
    !plan.times.every((t) => Number.isSafeInteger(t) && t > Date.now())
  )
    throw Error("time");
  await cancel();
  const job = {
    ...plan,
    key: crypto.randomUUID(),
    boot: bootId,
    since: Date.now(),
    events: [],
  };
  await saveJob(job);
  for (const [i, t] of job.times.entries())
    await chrome.alarms.create(job.key + "-" + i, { when: t });
  await shelfShop.record("armed", { times: job.times, since: job.since });
}
async function wake(key, phase) {
  let job = await readJob();
  if (!job || key !== job.key || job.events[phase] || !job.times[phase]) return;
  const time = Date.now(),
    due = job.times[phase];
  const event = {
    time,
    due,
    newWorker: bootId !== job.boot,
    state: "checking",
    items: [],
  };
  job.events[phase] = event;
  await saveJob(job);
  try {
    if (time < due || time >= due + 10000) throw Error("late");
    const rows = await shelfShop.read(job, phase);
    if (
      rows.length !== 8 ||
      rows.some(
        ([sku, , , stamp, rate], j) =>
          sku !== "WX-" + (101 + j) ||
          (job.source === "history" &&
            (!Number.isSafeInteger(stamp) || !Number.isSafeInteger(rate))),
      )
    )
      throw Error("missing");
    const watches = new Map(
      Array.from({ length: 8 }, (_, i) => [
        "WX-" + (101 + i),
        [job.since, 100000],
      ]),
    );
    const api = offerWatchWake;
    const choices = api.choose(rows, watches, Date.now(), job.limit, true);
    const verified = [];
    for (const item of choices) {
      const before = Date.now();
      const nonce = Array.from(
        crypto.getRandomValues(new Uint8Array(12)),
        (x) => x.toString(16).padStart(2, "0"),
      ).join("");
      const query = api.request(item, nonce, before);
      const reply = await shelfShop.quote(job, phase, query);
      verified.push(api.verify(item, query, reply, before, Date.now()));
    }
    const iconUrl = await icon();
    const current = await readJob();
    if (
      current?.key !== key ||
      (await chrome.notifications.getPermissionLevel()) !== "granted"
    )
      throw Error("revoked");
    const shown = Date.now();
    if (
      !api.message(verified, shown, true) ||
      verified.some((r) => r[2] <= shown + 2500)
    )
      throw Error("expired");
    const end = Math.min(shown + 4000, ...verified.map((r) => r[2] - 500));
    const text = shelfFormat(verified, job.style);
    event.shown = shown;
    event.clear = end;
    event.state = "pending";
    event.items = verified;
    await saveJob(job);
    await chrome.alarms.create("clear-" + key + "-" + phase, { when: end });
    if (Date.now() >= end) throw Error("expired");
    await chrome.notifications.create(id, {
      type: "basic",
      iconUrl,
      ...text,
      requireInteraction: true,
      silent: true,
    });
    event.accepted = Date.now();
    event.state = "registered";
  } catch {
    await chrome.notifications.clear(id);
    event.state = "hold";
    event.items = [];
  }
  await saveJob(job);
  await shelfShop.record("checked", { phase, event });
}
async function alarm(a) {
  const job = await readJob();
  if (!job) return;
  for (let i = 0; i < job.times.length; i++) {
    const ref = job.key + "-" + i;
    if (a.name === ref) return wake(job.key, i);
    if (a.name === "clear-" + ref && job.events[i]?.clear) {
      const removed = await chrome.notifications.clear(id);
      await shelfShop.record("removed", {
        phase: i,
        time: Date.now(),
        removed,
      });
    }
  }
}
chrome.alarms.onAlarm.addListener((a) => serial(() => alarm(a)));
chrome.runtime.onMessage.addListener((msg, sender, reply) => {
  if (sender.url !== chrome.runtime.getURL("popup.html")) return;
  const task =
    msg.type === "stop" ? cancel : msg.type === "start" ? () => arm(msg) : null;
  if (!task) return;
  serial(task).then(
    () => reply({ ok: true }),
    () => reply({ ok: false }),
  );
  return true;
});
chrome.notifications.onClicked.addListener((which) => {
  if (which === id)
    chrome.tabs.create({ url: chrome.runtime.getURL("popup.html") });
});
chrome.runtime.onStartup.addListener(() =>
  serial(async () => {
    const job = await readJob();
    if (!job) return;
    await chrome.notifications.clear(id);
    for (const [i, t] of job.times.entries()) {
      if (!job.events[i] && Date.now() < t)
        await chrome.alarms.create(job.key + "-" + i, { when: t });
    }
  }),
);
