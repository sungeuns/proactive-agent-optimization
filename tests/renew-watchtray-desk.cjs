"use strict";
const assert = require("node:assert/strict"),
  fs = require("node:fs"),
  os = require("node:os"),
  path = require("node:path"),
  cp = require("node:child_process"),
  readline = require("node:readline"),
  { chromium } = require("playwright");
const python = process.env.PYTHON || "python3";
const build = cp.execFileSync(python, [
  "-B",
  "-S",
  "-c",
  "from optional.catch_renew_watchtray_kit import app;import sys;sys.stdout.buffer.write(app())",
]);
const cwd = fs.mkdtempSync(path.join(os.tmpdir(), "tray-session-"));
fs.writeFileSync(path.join(cwd, "WatchTray.pyz"), build);
const cli = ["-B", "-I", "-S", "WatchTray.pyz"];
const invoke = (op, value, file = "local.db") =>
  JSON.parse(
    cp.execFileSync(python, [...cli, op, file], {
      cwd,
      input: JSON.stringify(value),
    }),
  );
async function start(args, raw, run) {
  const proc = cp.spawn(python, [...cli, ...args], {
    cwd,
    stdio: ["pipe", "pipe", "pipe"],
  });
  const err = [];
  proc.stderr.on("data", (b) => err.push(String(b)));
  const end = new Promise((res) => proc.on("close", res));
  try {
    proc.stdin.end(raw ? JSON.stringify(raw) : "");
    const rl = readline.createInterface({ input: proc.stdout });
    const { value: url } = await rl[Symbol.asyncIterator]().next();
    assert.match(url, /^http:\/\/127\.0\.0\.1:\d+\/[a-zA-Z0-9_-]+$/);
    await run(url);
    assert.equal(await end, 0);
    assert.deepEqual(err, []);
  } finally {
    if (proc.exitCode === null) proc.kill();
  }
}
async function main() {
  const browser = await chromium.launch({ args: ["--disable-gpu"] });
  const errors = [];
  try {
    const page = await browser.newPage({
      viewport: { width: 1040, height: 820 },
      serviceWorkers: "block",
    });
    page.setDefaultTimeout(4000);
    page.on("pageerror", (e) => errors.push(e.message));
    await page.route("**/*", (route) => {
      const u = new URL(route.request().url());
      if (u.hostname === "127.0.0.1") return route.continue();
      errors.push("unexpected origin");
      return route.abort();
    });
    const expect = async (status, price = "", banner = false) => {
      await page.waitForFunction(
        ([status, price, banner]) =>
          document.querySelector("#tray")?.dataset.status === status &&
          document.querySelector("#total").textContent === price &&
          document.querySelector("#banner").hidden === !banner,
        [status, price, banner],
      );
    };
    const click = (id) => page.locator("#" + id).click();
    await start(["try"], null, async (url) => {
      await page.goto(url);
      await click("advance");
      await expect("card", "279,400원", true);
      await page.reload();
      await expect("card", "279,400원", false);
      await click("dismiss");
      await expect("hidden");
      await click("advance");
      await expect("hidden");
      await click("advance");
      await expect("high");
      await click("advance");
      await expect("card", "279,400원", true);
      await click("retire");
      await expect("retired");
      await page.reload();
      await expect("retired");
      await click("stop");
    });
    const [enroll, check] = JSON.parse(
      cp.execFileSync(
        python,
        [
          "-B",
          "-S",
          "-c",
          `import json
from tools.offerwatch_renew_watchtray_desk import fixture,WIRE,tray
h=WIRE.History("Demo")
n=tray.stamp()
print(json.dumps([dict(channel="Demo",cap=280000,**fixture(h.record(n-2000,289000),n-1000)),fixture(h.record(n-500,279400),n)]))`,
        ],
        { encoding: "utf8" },
      ),
    );
    assert.equal(invoke("enroll", enroll).status, "waiting");
    await start(["show", "local.db"], check, async (url) => {
      await page.goto(url);
      await expect("card", "279,400원", true);
      assert.equal(invoke("retire", {}).status, "retired");
      await expect("retired");
      await click("stop");
    });
    // Hold the first card response after the server has written its reservation.
    // A different process retires the watch before the browser can see it.
    const file = "delayed.db";
    assert.equal(invoke("enroll", enroll, file).status, "waiting");
    await start(["show", file], check, async (url) => {
      await page.addInitScript(() => {
        window.banners = [];
        new MutationObserver(() => {
          if (document.querySelector("#tray")?.dataset.status === "card")
            window.banners.push(document.querySelector("#total").textContent);
        }).observe(document, {
          subtree: true,
          attributes: true,
          childList: true,
        });
      });
      let delayed = false;
      await page.route(url, async (route) => {
        const r = route.request();
        if (r.method() !== "POST" || r.postDataJSON().op !== "ready")
          return route.fallback();
        const response = await route.fetch();
        const value = await response.json();
        assert.equal(value.view.alert, true);
        assert.equal(invoke("retire", {}, file).status, "retired");
        delayed = true;
        await route.fulfill({ response });
      });
      await page.goto(url);
      await expect("retired");
      assert.equal(delayed, true);
      assert.deepEqual(await page.evaluate(() => window.banners), []);
      await click("stop");
    });
    assert.deepEqual(errors, []);
    console.log(
      "WatchTray browser: reserve after ready, same episode, dismiss, refresh, new episode, cancellation, separate process and delayed response passed.",
    );
  } finally {
    await browser.close();
  }
}
main()
  .catch((e) => {
    console.error(e);
    process.exitCode = 1;
  })
  .finally(() => {
    for (const name of ["local.db", "delayed.db", "WatchTray.pyz"]) {
      const p = path.join(cwd, name);
      if (fs.existsSync(p)) fs.unlinkSync(p);
    }
    fs.rmdirSync(cwd);
  });
