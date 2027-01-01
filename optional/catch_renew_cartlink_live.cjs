"use strict";
const { chromium } = require("/pw"),
  assert = require("node:assert/strict");
const input = require("node:readline")
  .createInterface({ input: process.stdin })
  [Symbol.asyncIterator]();
const ext = "/lab/examples/renew-cartlink/extension";
async function ask(...args) {
  if (args.length) console.log(JSON.stringify(args));
  return JSON.parse((await input.next()).value);
}
const wait = (ms) => new Promise((r) => setTimeout(r, ms));
async function run() {
  const [id, port, key, smoke, hidden] = await ask();
  const origin = "http://127.0.0.1:" + port;
  const args = [
    "--disable-background-networking",
    "--no-first-run",
    "--enable-features=NativeNotifications",
    "--disable-dev-shm-usage",
    "--load-extension=" + ext,
    "--disable-extensions-except=" + ext,
  ];
  let child, link, ctx;
  if (hidden) {
    // Only the private, newly created /tmp/browse in this network namespace.
    assert.equal(process.cwd(), "/lab");
    const fs = require("node:fs");
    assert(!fs.existsSync("/tmp/browse"));
    child = require("node:child_process").spawn(
      "/chrome/chrome",
      args.concat([
        "--user-data-dir=/tmp/browse",
        "--disable-sync",
        "--no-default-browser-check",
        "--window-size=1070,760",
        "--remote-debugging-port=0",
        "--no-sandbox",
        "about:blank",
      ]),
      { stdio: "ignore" },
    );
    const marker = "/tmp/browse/DevToolsActivePort";
    for (let i = 0; i < 100 && !fs.existsSync(marker); i++) await wait(50);
    const [p, uri] = fs.readFileSync(marker, "utf8").split("\n");
    link = await chromium.connectOverCDP("ws://127.0.0.1:" + p + uri, {
      noDefaults: true,
    });
    ctx = link.contexts()[0];
  } else {
    ctx = await chromium.launchPersistentContext("/tmp/browse", {
      headless: false,
      executablePath: "/chrome/chrome",
      viewport: { width: 1070, height: 690 },
      ignoreDefaultArgs: ["--disable-extensions"],
      args,
    });
  }
  try {
    const worker =
      ctx.serviceWorkers().find((w) => w.url().endsWith("/open.js")) ||
      (await ctx.waitForEvent("serviceworker", {
        predicate: (w) => w.url().endsWith("/open.js"),
        timeout: 6000,
      }));
    const page = ctx.pages()[0];
    await page.setExtraHTTPHeaders({ "X-Ow-Lab": key });
    await page.goto(origin + "/");
    assert.equal(await page.title(), "Woo lab");
    const init = await page.evaluate(async (id) => {
      let nonce;
      const call = async (path, body) => {
        const res = await fetch(
          "/wp-json/wc/store/v1/cart" + path,
          body
            ? {
                method: "POST",
                headers: { Nonce: nonce, "Content-Type": "application/json" },
                body: JSON.stringify(body),
              }
            : {},
        );
        if (!res.ok) throw Error("Private cart setup error " + res.status);
        nonce = res.headers.get("Nonce");
        return await res.json();
      };
      const country = { country: "KR", postcode: "04524", state: "" };
      await call("");
      await call("/update-customer", {
        shipping_address: country,
        billing_address: country,
      });
      await call("/add-item", { id, quantity: 1 });
      const d = await call("");
      return [d.items.length, d.totals.total_price, d.shipping_address.country];
    }, id);
    console.error("native cart", init);
    assert.deepEqual(init, [1, "125000", "KR"]);
    const open = async () => {
      await page.bringToFront();
      const waiting = ctx.waitForEvent("page", { timeout: 4500 });
      await ask("invoke");
      const panel = await waiting;
      await panel.waitForURL(new URL("index.html", worker.url()).href + "#*", {
        timeout: 5000,
      });
      await panel.waitForLoadState();
      panel.setDefaultTimeout(5000);
      assert(
        panel.url().startsWith(new URL("index.html", worker.url()).href + "#"),
      );
      return panel;
    };
    const panel = await open();
    const req = [],
      errors = [];
    panel.on("pageerror", (e) => errors.push(e.message.slice(0, 80)));
    panel.on("console", (e) => {
      if (e.type() === "error") console.error(e.text().slice(0, 180));
    });
    page.on("request", (r) => {
      if (r.url().startsWith(origin + "/wp-json/")) {
        assert.equal(r.method(), "GET");
        const path = r
          .url()
          .slice(origin.length + "/wp-json/wc/store/v1/".length);
        assert(["products/" + id, "cart"].includes(path));
        req.push([path === "cart" ? "cart" : "product", Date.now()]);
      }
    });
    const phase = () => panel.locator("#phase").textContent();
    const click = (x) => panel.locator("#" + x).click();
    const text = (x) => panel.locator("#" + x).textContent();
    const info = () =>
      panel.evaluate(() =>
        [
          ...document.querySelectorAll(
            "#error,#message,#phase,#total,#next,#stats",
          ),
        ].map((e) => e.textContent),
      );
    async function scan() {
      await click("scan");
      try {
        await panel.locator("#setup").waitFor({ timeout: 3000 });
      } catch (e) {
        console.error(await info());
        throw e;
      }
      assert.equal(await text("total"), "125,000원");
      assert.equal(await panel.locator("#item").inputValue(), String(id));
    }
    async function authorize(blind) {
      await panel.fill("#limit", "100000");
      await panel.check("#agree");
      await click("start");
      try {
        await panel.waitForFunction(
          (s) => document.querySelector("#phase").textContent === s,
          blind ? "일정 대기" : "시작 대기",
          { timeout: 2200 },
        );
      } catch (e) {
        console.error(await info());
        throw e;
      }
    }
    const data = {
      engine: ctx.browser().version(),
      permission: await panel.evaluate(() => Notification.permission),
      cases: [],
    };

    assert.equal(data.permission, "granted");
    for (const [label, total] of [
      ["exact", 100000],
      ["wrong", 100001],
      ["lower", 99000],
      ["exact", 100000],
    ]) {
      await panel.evaluate((total) => {
        const price = (x) => x.toLocaleString("ko-KR") + "원";
        globalThis.ref = new Notification("CL-01 · " + price(total), {
          body: "배송 포함 합계 · " + price(125000 - total) + " 절약",
          silent: true,
          tag: "cal",
        });
      }, total);
      await ask("cal", label);
      await panel.evaluate(() => globalThis.ref.close());
      await ask("cal", "blank");
    }
    const scenes = hidden
      ? ["background", "cancel", "fee", "lower", "plus"]
      : smoke
        ? ["exact", "early2"]
        : [
            "exact",
            "blind",
            "postpone",
            "default2",
            "early2",
            "early1",
            "default1",
            "default3",
            "early3",
            "background",
            "cancel",
            "lower",
            "fee",
            "plus",
            "off",
            "flight",
            "out",
            "reload",
          ];
    for (const scene of scenes) {
      const since = req.length;
      const start = (Math.floor(Date.now() / 1000) + 5) * 1000,
        end = start + 4000;
      const set = (
        sale = 95000,
        stock = 7,
        fee = 5000,
        from = start,
        to = end,
      ) => ask("terms", from / 1000, to / 1000, sale, stock, fee);
      await ask("expose", scene !== "blind");
      await set();
      await scan();
      const before = Date.now();
      const extra = !scene.startsWith("default");
      if (extra) await panel.check("#early");
      await authorize(scene === "blind");
      const armed = Date.now();
      assert(armed < start - 1900);
      const row = { scene, start, end, before, armed, extra };
      console.error(scene, "armed", start - armed);
      if (scene === "postpone") await set(95000, 7, 5000, start + 2000, end);
      if (/^(default|early)[123]$/.test(scene)) {
        const from = start - Number(scene.at(-1)) * 1000;
        await set(95000, 7, 5000, from, from + 1000);
      }
      if (hidden) {
        await panel.evaluate(async () => {
          globalThis.changes = [];
          document.addEventListener(
            "visibilitychange",
            () => globalThis.changes.push([Date.now(), document.hidden]),
            { passive: true },
          );
          await chrome.tabs.update(Number(location.hash.slice(1)), {
            active: true,
          });
        });
        await wait(120);
        console.error(
          "checked hidden",
          await panel.evaluate(async () => [
            document.hidden,
            (await chrome.tabs.getCurrent()).active,
            document.hasFocus(),
          ]),
        );
        await panel.waitForFunction(() => document.hidden, null, {
          polling: 50,
          timeout: 1600,
        });
        row.hidden = await panel.evaluate(() => document.hidden);
      } else if (scene === "background") {
        await page.bringToFront();
        row.hidden = await panel.evaluate(() => document.hidden);
      }
      if (scene === "cancel") await set(null);
      if (scene === "lower") await set(94000);
      if (scene === "fee") await set(95000, 7, 5001);
      if (scene === "plus") await set(95001);
      if (scene === "off") await click("stop");
      if (scene === "flight") {
        await page.route(
          "**/wp-json/wc/store/v1/cart",
          async (r) => {
            await click("stop");
            row.revoked = Date.now();
            await r.continue();
          },
          { times: 1 },
        );
      }
      if (scene === "out") await set(95000, 0);
      if (scene === "reload") await page.reload();
      row.changed = Date.now();
      row.frames = await ask("observe", start, end + (hidden ? 1500 : 300));
      row.phase = await phase();
      if (hidden) {
        row.visibility = await panel.evaluate(() => [
          document.hidden,
          globalThis.changes,
        ]);
        await panel.bringToFront();
      } else if (scene === "background") await panel.bringToFront();
      row.card = await text("notice");
      row.error = await text("error");
      row.req = req.slice(since);
      data.cases.push(row);
      console.error(
        scene,
        row.phase,
        row.card,
        row.error,
        Array.from(new Set(row.frames.map((x) => x[1]))),
      );
      if (await panel.locator("#stop").isVisible()) await click("stop");
      await ask("cal", "blank");
    }
    assert.deepEqual(errors, []);
    console.log(JSON.stringify(["trace", data]));
  } finally {
    if (hidden) {
      await link.close();
      child.kill();
    } else await ctx.close();
    process.stdin.destroy();
  }
}
run().catch((e) => {
  console.error(e);
  process.exit(1);
});
