"use strict";
// Private, disposable loopback TLS lab controlled by pin_live.py.
const { chromium } = require("playwright"),
  assert = require("node:assert/strict");
const { join } = require("node:path"),
  { execFileSync } = require("node:child_process");
const { createInterface } = require("node:readline"),
  fs = require("node:fs");
const build = require("../tests/pin-browser.cjs");
const input = createInterface({ input: process.stdin });
let env, port, certificate, paths, ctx, pageUrl, ext, delivered;
async function open() {
  const args = [
    "--disable-extensions-except=" + ext,
    "--load-extension=" + ext,
    "--host-resolver-rules=MAP offerwatch.invalid 127.0.0.1:" +
      port +
      ", MAP * ~NOTFOUND",
    "--ignore-certificate-errors-spki-list=" + certificate,
    "--disable-background-networking",
    "--no-proxy-server",
    "--window-position=650,210",
    "--window-size=800,590",
  ];
  ctx = await chromium.launchPersistentContext(join(env.HOME, "profile"), {
    args,
    channel: "chromium",
    headless: false,
    env,
    ignoreDefaultArgs: ["--disable-extensions"],
    timeout: 15000,
  });
  const worker =
    ctx.serviceWorkers()[0] ||
    (await ctx.waitForEvent("serviceworker", { timeout: 9000 }));
  const actual = new URL("popup.html", worker.url()).href;
  if (pageUrl) assert.equal(pageUrl, actual);
  pageUrl = actual;
  return ctx.browser().version();
}
async function command(m) {
  if (m.op === "init") {
    ({ env, port, certificate, paths, delivered } = m);
    assert(
      /^\/tmp\/offer-screen-[A-Za-z0-9_-]+$/.test(env.HOME) &&
        fs.realpathSync(env.HOME) === env.HOME,
    );
    assert.equal(
      env.DBUS_SESSION_BUS_ADDRESS,
      "unix:path=" + env.HOME + "/bus",
    );
    assert.equal(env.XAUTHORITY, env.HOME + "/auth");
    assert(/^:\d{4,5}$/.test(env.DISPLAY));
    assert(
      /^[a-zA-Z0-9+/]{43}=$/.test(certificate) &&
        Number.isInteger(port) &&
        port > 1024 &&
        port < 65536,
    );
    assert(
      paths.length === (delivered ? 12 : 100) &&
        paths.every((x) => x.startsWith("https://offerwatch.invalid/product/")),
    );
    const zip = join(env.HOME, "store.zip");
    ext = join(env.HOME, "ext");
    await build("docs/pin.ko.html", zip);
    execFileSync("unzip", ["-q", zip, "-d", ext]);
    return open();
  }
  if (m.op === "open") return open();
  if (m.op === "quit" || m.op === "close") {
    await ctx.close();
    return true;
  }
  if (m.op === "sample") {
    assert(delivered && [4, 2, 1].includes(m.n));
    return ctx
      .serviceWorkers()[0]
      .evaluate(
        async (n) => chrome.notifications.create("sample", await bell(n, true)),
        m.n,
      );
  }
  if (m.op === "calibrate")
    return ctx
      .serviceWorkers()[0]
      .evaluate(async () =>
        chrome.notifications.create("sample", await bell(77)),
      );
  if (m.op === "single")
    return ctx
      .serviceWorkers()[0]
      .evaluate(async () =>
        chrome.notifications.create("sample", await bell(1)),
      );
  if (m.op === "dismiss")
    return ctx
      .serviceWorkers()[0]
      .evaluate(() => chrome.notifications.clear("drop"));
  if (m.op === "hide")
    return ctx
      .serviceWorkers()[0]
      .evaluate(() => chrome.notifications.clear("sample"));
  if (m.op === "empty")
    return ctx.pages().map((p) => p.url() === "about:blank");
  const p = await ctx.newPage();
  p.on("pageerror", (e) => console.error(e.message));
  p.setDefaultTimeout(8000);
  try {
    await p.goto(pageUrl);
    await p.waitForSelector("#setup:visible,#live:visible");
    if (m.op === "arm") {
      await ctx.addCookies([
        {
          url: "https://offerwatch.invalid/",
          name: "private_marker",
          value: "do_not_send",
        },
      ]);
      if (delivered)
        await p.selectOption(
          "#basis",
          m.pulse ? "pulse" : m.board ? "board" : "delivery",
        );
      const selected = m.thirdOnly ? [paths[2]] : paths;
      await p.fill("#urls", selected.join("\n"));
      await p.click("#read");
      await p.waitForSelector("#approve:visible");
      assert.equal(await p.locator("#items article").count(), selected.length);
      await p.fill("#limit", delivered ? "100000" : "95017");
      await p.selectOption("#count", delivered ? "1" : "3");
      if (m.fast) await p.selectOption("#minutes", "1");
      await p.click("#start");
      await p.waitForSelector("#live:visible");
    } else if (m.op === "stop") {
      await p.click("#stop");
      await p.waitForSelector("#setup:visible");
    } else if (m.op === "now") {
      await p.click("#now");
      await p.waitForFunction(
        () =>
          !document.getElementById("status").textContent.includes("있습니다"),
      );
    } else assert.equal(m.op, "inspect");
    return await p.evaluate(async (delay) => {
      const { plan } = await chrome.runtime.sendMessage({ action: "status" });
      if (delay) {
        // Keep shipped code intact. Only the first alarm and its due time are advanced.
        plan.next = Date.now() + delay;
        await chrome.storage.local.set({ plan });
        await chrome.alarms.create("pin", {
          when: plan.next,
          periodInMinutes: 15,
        });
      }
      if (plan) delete plan.token;
      const alarms = (await chrome.alarms.getAll()).map((a) => [
        a.name,
        a.scheduledTime,
      ]);
      return {
        plan,
        ...(plan?.delivered
          ? {
              displayed: [...document.querySelectorAll("#events article")].map(
                (n) => n.innerText,
              ),
            }
          : {}),
        alarms,
        notes: Object.keys(await chrome.notifications.getAll()).length,
        stored: Object.keys(await chrome.storage.local.get(null)),
        session: Object.keys(await chrome.storage.session.get(null)),
        text: document.getElementById("progress").textContent,
        error: document.getElementById("status").textContent,
      };
    }, m.delay);
  } catch (e) {
    console.error((await p.innerText("body")).slice(0, 550));
    throw e;
  } finally {
    await p.close();
  }
}
(async () => {
  try {
    for await (const line of input) {
      const m = JSON.parse(line);
      const r = await command(m);
      process.stdout.write(JSON.stringify(r) + "\n");
      if (m.op === "quit") {
        input.close();
        process.stdin.unref();
        break;
      }
    }
  } finally {
    await ctx?.close();
  }
})().catch((e) => {
  console.error(e);
  process.exit(1);
});
