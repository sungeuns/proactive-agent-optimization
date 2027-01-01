"use strict";
const assert = require("node:assert/strict"),
  { chromium } = require("playwright");
const path = require("node:path"),
  { pathToFileURL } = require("node:url");
const fs = require("node:fs"),
  os = require("node:os");
const W = require("../tools/bounds_watch.cjs"),
  B = require("../tools/bounds.js"),
  { watch } = require("../tools/frontier_agent.cjs");
const series = require("../results/measured/bounds-store.json").scenes.A;
async function play(commands) {
  const root = fs.mkdtempSync(path.join(fs.realpathSync(os.tmpdir()), "seller-"));
  try {
    const lines = commands.split("\n").filter((x) => x.includes("node tools/"));
    const parse = (n) => {
      const raw = lines[n].split("node tools/bounds_watch.cjs ")[1].split(" ");
      assert.equal(raw[1], "./private/store-summer");
      raw[1] = path.join(root, "edition");
      return raw;
    };
    const grant = {
      scope: { store: "store", country: "KR", currency: "KRW", edition: "summer" },
      registeredStep: 0,
      registeredAt: series[0].observedAt,
      approved: true,
      price: "110000",
      unitLimit: "97000",
      ceiling: "100000",
      reserve: 20,
      maxAge: 2000,
      until: series[11].validUntil,
      depth: 2,
      localId: "device",
      item: "A1",
    };
    let agent = watch(grant),
      found = null;
    const attempts = [];
    for (const r of series) {
      const at = r.observedAt;
      const file = await W.run(
        parse(r.step ? 1 : 0),
        async (url, opts) => {
          const target = new URL(url);
          assert.equal(target.origin, "https://store.example");
          assert.equal(target.searchParams.get("include"), "10,11,12,13,14");
          assert.equal(opts.credentials, "omit");
          return new Response(JSON.stringify(r.products), {
            headers: {
              "X-WP-Total": String(r.total),
              "X-WP-TotalPages": String(r.pages),
              Date: new Date(at).toUTCString(),
              "Content-Type": "application/json",
            },
          });
        },
        () => at,
      );
      if (r.step === 3) agent = watch(grant, JSON.parse(JSON.stringify(agent.checkpoint())));
      if (!file) continue;
      const { stamp, text } = B.open(file, {
        ...grant,
        step: r.step,
        observedAt: at,
        validUntil: r.validUntil,
      });
      const { task } = agent.observe(text, stamp, at);
      if (!task) continue;
      const c = r.carts.A1;
      attempts.push([r.step, c.total]);
      if (
        agent.accepts(
          task,
          {
            ...grant.scope,
            forTask: task,
            item: c.sku,
            quantity: 1,
            available: true,
            step: r.step,
            price: String(c.total - c.shipping),
            total: String(c.total),
            extra: String(c.shipping),
            observedAt: r.cartMs,
          },
          r.cartMs,
        )
      )
        found = r.step;
    }
    assert.equal(found, 3);
    assert.deepEqual(attempts, [
      [2, 103000],
      [3, 100000],
    ]);
    await W.run(parse(2));
    assert(W.restore(path.join(root, "edition")).stopped);
  } finally {
    fs.rmSync(root, { recursive: true, force: true });
  }
}
(async () => {
  const b = await chromium.launch();
  try {
    for (const width of [1280, 360, 570, 800]) {
      const p = await b.newPage({
        viewport: { width, height: 920 },
        offline: true,
        serviceWorkers: "block",
      });
      p.setDefaultTimeout(4000);
      const calls = [],
        errors = [];
      p.on("pageerror", (e) => errors.push(e.message));
      p.on("request", (r) => calls.push(r.url()));
      const page = pathToFileURL(path.resolve(__dirname, "../docs/aisle.ko.html")).href;
      await p.goto(page + "#bounds");
      const txt = (k) => p.textContent("#bd" + k);
      const fit = async () =>
        assert(await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
      assert.equal(await txt("Outcome"), "둘째 날 알림 가능");
      await fit();
      await p.selectOption("#bdFloor", "0");
      assert.match(await txt("Outcome"), /놓쳤/);
      await p.selectOption("#bdLimit", "2");
      assert.equal(await txt("Checks"), "2회 / 2회");
      await p.selectOption("#bdFloor", "95000");
      assert.equal(await txt("Checks"), "0회 / 2회");
      await p.selectOption("#bdFloor", "89000");
      await p.selectOption("#bdLimit", "1");
      await p.click("#bdDemo");
      assert.equal(await p.locator("#bdProducts tr").count(), 2);
      assert(await p.isDisabled("#bdApprove"));
      await fit();
      if (width === 1280 && process.argv.includes("--preview"))
        await p.screenshot({ path: "artifacts/OfferWatch-bounds.ko.png", fullPage: true });
      const upload = async (data) => {
        await p.setInputFiles("#bdInput", {
          name: "store.json",
          mimeType: "application/json",
          buffer: Buffer.from(JSON.stringify(data)),
        });
        await p.click("#bdCheck");
      };
      for (const [k, v] of Object.entries({
        Origin: "https://store.example",
        Store: "store",
        Edition: "summer",
        IDs: "10,11,12,13,14",
        Max: "6000",
      }))
        await p.fill("#bd" + k, v);
      await p.selectOption("#bdKind", "max");
      const example = series[0].products;
      await upload(example.slice(1));
      await p.waitForFunction(() =>
        document.querySelector("#bdStatus").textContent.includes("확인하세요"),
      );
      assert(!(await p.isVisible("#bdPreview")));
      await upload(example);
      await p.waitForSelector("#bdPreview");
      assert.equal(await p.locator("#bdProducts tr").count(), 5);
      assert.equal(await txt("Script"), "");
      await p.check("#bdApprove");
      await fit();
      const script = await txt("Script");
      assert.match(script, /10=A0,11=A1,12=A2,13=A3,14=A4 store summer 6000 300 2 --approve/);
      // The replay is accelerated to 2s per capture.
      if (width === 1280) await play(script.replace(" 6000 300 2 ", " 6000 2 2 "));
      await p.selectOption("#bdKind", "auto");
      assert.equal(await txt("Script"), "");
      assert(await p.isVisible("#bdWP"));
      assert(!(await p.isVisible("#bdMaxField")));
      await upload(example);
      await p.waitForSelector("#bdPreview");
      assert(!(await p.isChecked("#bdApprove")));
      await p.check("#bdApprove");
      const cli = await txt("Script");
      assert(
        cli.includes(
          'node tools/meter_watch.cjs start ./private/store-summer "${WP_ROOT:?WP_ROOT}" store summer 10=A0,11=A1,12=A2,13=A3,14=A4 300 2 --approve',
        ),
      );
      for (const cmd of ["poll", "stop"])
        assert(cli.includes("node tools/meter_watch.cjs " + cmd + " ./private/store-summer"));
      assert(!cli.includes("6000"));
      await fit();
      if (width === 1280 && process.argv.includes("--preview"))
        await p.screenshot({ path: "artifacts/OfferWatch-meter.ko.png", fullPage: true });
      await p.selectOption("#bdKind", "max");
      assert(!(await p.isVisible("#bdWP")));
      await upload(example);
      await p.waitForSelector("#bdPreview");
      await p.check("#bdApprove");
      await p.fill("#bdMax", "4000");
      assert.equal(await txt("Script"), "");
      assert(!(await p.isVisible("#bdPreview")));
      await p.fill("#bdStore", "bad;name");
      await upload(example);
      await p.waitForFunction(() =>
        document.querySelector("#bdStatus").textContent.includes("확인하세요"),
      );
      assert.equal(await txt("Script"), "");
      await p.click("#frontierTab");
      await p.waitForSelector("#frontier");
      assert.equal(await p.inputValue("#bdOrigin"), "");
      assert.equal(await p.inputValue("#bdInput"), "");
      assert.deepEqual(errors, []);
      assert(calls.every((s) => s.startsWith("file:")));
      console.log(
        width,
        "offline budget, consent, WooCommerce response, invalidation and tab reset passed",
      );
      await p.close();
    }
  } finally {
    await b.close();
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
