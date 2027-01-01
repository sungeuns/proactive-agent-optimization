"use strict";
const { chromium } = require("/pw");
const assert = require("node:assert/strict");
const delay = (ms) => new Promise((r) => setTimeout(r, ms));
const wait = async (fn) => {
  for (let i = 0; i < 300; i++) {
    if (fn()) return;
    await delay(10);
  }
  throw Error("wait");
};
const log = (obj) => console.log(JSON.stringify(obj));
async function main() {
  const ext = "/tmp/extension";
  const ctx = await chromium.launchPersistentContext("/tmp/temporary", {
    executablePath: "/chrome/chrome",
    headless: false,
    ignoreDefaultArgs: ["--disable-extensions"],
    args: [
      "--disable-extensions-except=" + ext,
      "--load-extension=" + ext,
      "--disable-background-networking",
      "--enable-features=NativeNotifications",
    ],
  });
  try {
    const w0 =
      ctx.serviceWorkers()[0] ||
      (await ctx.waitForEvent("serviceworker", { timeout: 7000 }));
    const url = w0.url(),
      popup = url.replace("worker.js", "popup.html");
    assert(/^chrome-extension:\/\/[a-p]{32}\/worker\.js$/.test(url));
    const s = await ctx.newCDPSession(ctx.pages()[0]);
    let status = "running",
      logbook = [];
    s.on("ServiceWorker.workerVersionUpdated", ({ versions }) => {
      for (const v of versions)
        if (v.scriptURL === url) {
          status = v.runningStatus;
          logbook.push([Date.now(), status]);
        }
    });
    await s.send("ServiceWorker.enable");
    const stop = async () => {
      await s.send("ServiceWorker.stopAllWorkers");
      await wait(() => status === "stopped");
      return Date.now();
    };
    const view = async () => {
      const p = await ctx.newPage();
      p.setDefaultTimeout(5000);
      await p.goto(popup);
      await p.waitForSelector("#status[data-state]");
      return p;
    };
    log({ engine: ctx.browser().version() });
    let mark, interruption, action;
    for await (const line of require("node:readline").createInterface({
      input: process.stdin,
    })) {
      const d = JSON.parse(line);
      if (d.op === "close") break;
      if (d.op === "cal") {
        log(
          await w0.evaluate(
            (total) => chrome.notifications.create("cal", notice(total)),
            d.total,
          ),
        );
        continue;
      }
      if (d.op === "blank") {
        log(await w0.evaluate(() => chrome.notifications.clear("cal")));
        continue;
      }
      if (d.op === "prep") {
        const p = await view();
        logbook = [];
        action = "test";
        interruption = null;
        if (d.ui) {
          action = "popup";
          await p.selectOption("#format", d.html ? "html" : "json");
          await p.selectOption(
            "#scene",
            d.scene === "cancel" ? "clear" : d.scene,
          );
          await p.click("#start");
          await p.waitForSelector('#status[data-state="scheduled"]');
          mark = await p.evaluate(
            async () => (await chrome.storage.session.get("trial")).trial,
          );
          if (d.scene === "cancel") {
            await p.click("#cancel");
            await p.waitForSelector('#status[data-state="cancel"]');
          }
        } else {
          const active = ctx.serviceWorkers().find((w) => w.url() === url);
          mark = await active.evaluate(
            (x) =>
              serialized(async () => {
                const w = await begin(
                  "both",
                  x.html,
                  x.busy !== undefined ? x.scene : "clear",
                  {
                    wait: x.scene === "idle" ? 32500 : 1420,
                    backup: x.backup,
                  },
                );
                if (x.busy !== undefined) {
                  await chrome.storage.session.remove("stall");
                  await save({ ...w, busy: x.busy });
                }
                return w;
              }),
            d,
          );
        }
        await p.close();
        if (d.scene !== "idle") await stop();
        assert(
          ctx.pages().every((p) => !p.url().startsWith("chrome-extension:")),
        );
        log({
          open: mark.open,
          until: mark.until,
          created: mark.created,
          pre: status,
          action,
        });
        continue;
      }
      if (d.op === "break") {
        interruption = await stop();
        log(interruption);
        continue;
      }
      assert.equal(d.op, "end");
      const events = logbook.slice();
      const p = await view();
      const r = await p.evaluate(async () => {
        const w = (await chrome.storage.session.get("trial")).trial;
        const active = Object.keys(await chrome.notifications.getAll());
        return {
          stall: (await chrome.storage.session.get("stall")).stall,
          active: active.length,
          closed: w.closed || null,
          removed: w.removed || false,
          reason: w.reason || null,
          request: w.requested || null,
          status: w.status,
          fired: w.fired || null,
          newWorker: w.fireBoot ? w.fireBoot !== w.scheduledBy : null,
          recovered:
            w.closeBoot && w.fireBoot ? w.closeBoot !== w.fireBoot : null,
        };
      });
      await p.click("#cancel");
      await p.evaluate(async (id) => chrome.notifications.clear(id), mark.id);
      await p.close();
      log({ ...r, events, interruption });
    }
  } finally {
    await ctx.close();
  }
}
main().catch((e) => {
  console.error(e);
  process.exit(1);
});
