"use strict";
const { chromium } = require("playwright"),
  zip = require("jszip"),
  assert = require("node:assert/strict"),
  fs = require("node:fs"),
  path = require("node:path"),
  { pathToFileURL } = require("node:url");
const F = require("../tools/frontier.js"),
  { watch } = require("../tools/frontier_agent.cjs");
const url = pathToFileURL(path.resolve(__dirname, "../docs/aisle.ko.html")).href;
const t = 1800000000000;
const scope = { store: "shop", country: "KR", currency: "KRW", edition: "one" };
function agent(item, registeredAt) {
  return watch({
    scope,
    registeredStep: 0,
    registeredAt,
    item,
    price: "110000",
    unitLimit: "97000",
    ceiling: "100000",
    localId: "machine",
    depth: 2,
    approved: true,
    until: t + 30000,
    maxAge: 60000,
    reserve: 500,
  });
}
(async () => {
  const b = await chromium.launch();
  try {
    for (const width of [1280, 360, 800, 570]) {
      const p = await b.newPage({
        viewport: { width, height: 970 },
        offline: true,
        serviceWorkers: "block",
        timezoneId: "Asia/Seoul",
      });
      p.setDefaultTimeout(4800);
      const errors = [],
        requests = [];
      p.on("pageerror", (e) => errors.push(e.message));
      p.on("request", (r) => requests.push(r.url()));
      await p.clock.install({ time: new Date(t) });
      await p.clock.setFixedTime(new Date(t));
      await p.goto(url + "#frontier");
      const txt = (k) => p.textContent("#fr" + k);
      const fit = async () =>
        assert.ok(await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
      assert.equal(await txt("First"), "3일째");
      assert.equal(await txt("Either"), "없음 · 2회");
      assert.equal(await txt("Two"), "3일째 · 4회");
      await fit();
      if (width === 1280 && process.argv.includes("--preview"))
        await p.screenshot({ path: "artifacts/OfferWatch-frontier.ko.png", fullPage: true });
      await p.check("#frLost");
      assert.equal(await txt("First"), "4일째");
      assert.equal(await txt("One"), "없음 · 3회");
      await p.check("#frOnce");
      assert.equal(await txt("First"), "확인 기회 없음");
      await p.uncheck("#frLost");
      await p.selectOption("#frPrice", { index: 3 });
      assert.equal(await txt("First"), "1일째");
      await p.selectOption("#frTotal", { index: 0 });
      assert.equal(await txt("First"), "확인 기회 없음");
      async function download(k) {
        const [d] = await Promise.all([p.waitForEvent("download"), p.click("#fr" + k)]);
        return fs.readFileSync(await d.path());
      }
      const csv = (await download("Sample")).toString();
      const history = F.parse(csv);
      await p.fill("#frStore", "shop");
      await p.fill("#frEdition", "one");
      async function open(content) {
        await p.setInputFiles("#frFile", {
          name: "price.csv",
          mimeType: "text/csv",
          buffer: Buffer.from(content),
        });
        assert(await p.isDisabled("#frSave"));
        await p.click("#frBuild");
        await p.waitForFunction(
          () =>
            document.getElementById("frStatus").textContent ||
            !document.getElementById("frReview").hidden,
        );
      }
      await open(csv);
      assert.equal(await txt("Status"), "");
      await fit();
      assert.equal(await p.locator("#frSelected tr").count(), 1);
      assert(await p.isDisabled("#frSave"));
      await p.check("#frApprove");
      const text = (await download("Save")).toString();
      const auth = F.issue({ scope, depth: 2, history, approved: true });
      assert.equal(auth.text, text);
      const item = agent("A0", history[0].observedAt);
      const { task } = item.observe(text, history.at(-1), t);
      assert.equal(task.price, "97000");
      const quote = {
        ...scope,
        forTask: task,
        price: task.price,
        extra: "3000",
        total: "100000",
        available: true,
        quantity: 1,
        observedAt: t + 1,
        step: 3,
        item: "A0",
      };
      assert.equal(item.accepts(task, quote, t + 1), true);
      assert.equal(item.accepts(task, quote, t + 1), false);
      await p.selectOption("#frDepth", "1");
      assert(await p.isHidden("#frReview"));
      await p.selectOption("#frDepth", "2");
      await open(csv.replace("A0", "B0"));
      assert(await p.isHidden("#frReview"));
      await open(csv.replaceAll("A0", "<bad>"));
      assert(await p.isHidden("#frReview"));
      await open(csv.replace("97000,3000", "110000,0"));
      assert.match(await txt("Status"), /없습니다/);
      const rows = [F.header];
      for (const i of [0, 1])
        for (let j = 0; j < 180; j++)
          rows.push(
            [
              i,
              t - 2000 + i * 1500,
              t - 500 + i * 1500,
              "S" + j,
              i ? 97000 : 110000,
              i ? 3000 : 0,
              "in",
            ].join(","),
          );
      await open(rows.join("\n"));
      assert.equal(await txt("Status"), "");
      assert.equal(await p.locator("#frSelected tr").count(), 180);
      await fit();
      await p.check("#frApprove");
      const fallback = await zip.loadAsync(await download("Save"), { checkCRC32: true });
      assert.deepEqual(Object.keys(fallback.files).sort(), ["current.json", "notice.json"]);
      const full = JSON.parse(await fallback.file("current.json").async("text"));
      const route = await fallback.file("notice.json").async("text");
      const client = agent("S100", t - 2000);
      assert.equal(client.observe(route, full, t).state, "refresh");
      assert.equal(client.complete(full, t + 1).state, "check");
      await p.clock.setFixedTime(new Date(t + 1001));
      await p.clock.fastForward(1050);
      assert(await p.isDisabled("#frSave"));
      assert(await p.isHidden("#frReview"));
      await open(rows.join("\n"));
      assert.match(await txt("Status"), /현재/);
      await p.click("#mixedTab");
      await p.waitForSelector("#mixed");
      assert.equal(await p.inputValue("#frFile"), "");
      assert.equal(await p.inputValue("#frStore"), "");
      await p.click("#frontierTab");
      await p.waitForSelector("#frontier");
      assert.equal(await txt("First"), "3일째");
      assert.deepEqual(errors, []);
      assert.deepEqual(
        requests.map((x) => x.split("#")[0]),
        [url],
      );
      console.log(
        width,
        "offline limits and loss, CSV, fresh approval, agent, 180-row ZIP and expiry passed",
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
