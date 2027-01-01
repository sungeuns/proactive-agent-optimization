"use strict";
// Local, synthetic wall clock. Two merchant exports and a resuming reader.
const { chromium } = require("playwright"),
  fs = require("node:fs"),
  assert = require("node:assert/strict"),
  path = require("node:path");
const { pathToFileURL } = require("node:url"),
  { timer } = require("../tools/when_agent.cjs"),
  a = require("../tools/aisle_agent.cjs"),
  A = require("../tools/aisle.js");
(async () => {
  const browser = await chromium.launch();
  try {
    const p = await browser.newPage({
      viewport: { width: 360, height: 900 },
      serviceWorkers: "block",
      offline: true,
      timezoneId: "Asia/Seoul",
    });
    const requests = [],
      errors = [];
    p.on("request", (r) => requests.push(r.url()));
    p.on("pageerror", (e) => errors.push(e.message));
    p.setDefaultTimeout(6500);
    const root = path.join(__dirname, "../docs/aisle.ko.html");
    const url = pathToFileURL(path.resolve(root)).href;
    await p.clock.install({ time: new Date("2030-05-31T23:45:00Z") });
    await p.goto(url + "#when");
    const read = async (id) => {
      const [dl] = await Promise.all([p.waitForEvent("download"), p.click(id)]);
      const buf = fs.readFileSync(await dl.path());
      await dl.delete();
      return buf.toString("utf8");
    };
    await p.fill("#whenStore", "demo-shop");
    const csv =
      "id,sale_price_effective_date\nLAMP,2030-06-01T09:00+0900/2030-06-01T13:00+0900\nBAG,2030-06-01T12:00+0900/2030-06-01T15:00+0900\n";
    await p.setInputFiles("#whenFile", {
      name: "times.csv",
      mimeType: "text/csv",
      buffer: Buffer.from(csv),
    });
    await p.click("#readDates");
    await p.check("#allowDates");
    const text = await read("#exportDates");
    const scope = { store: "demo-shop", country: "KR", currency: "KRW", edition: "one" };
    const at = Date.parse("2030-06-01T00:00:00Z") / 1000;
    const grant = {
      created: JSON.parse(text).created,
      scope,
      items: ["LAMP", "BAG"],
      registeredAt: at - 3600,
      until: at + 7 * 3600,
      slots: [0, 1, 2, 3, 4, 5].map((i) => at + 3600 * i),
      budget: 1,
      reserve: 60,
      slack: 8,
      strategy: "announced",
      localId: "scheduled",
      approved: true,
    };
    await p.clock.fastForward(17 * 60 * 1000);
    await p.check("#amend");
    await p.setInputFiles("#originalFile", {
      name: "prior.json",
      mimeType: "application/json",
      buffer: Buffer.from(text),
    });
    await p.setInputFiles("#whenFile", {
      name: "revised.csv",
      mimeType: "text/csv",
      buffer: Buffer.from(csv.split("\n").slice(0, 2).join("\n").replace("13:00", "11:00")),
    });
    await p.click("#readDates");
    await p.waitForSelector("#confirmLine");
    assert.match(await p.textContent("#reviewChange"), /철회 1개.*BAG.*마감 단축 LAMP/);
    await p.check("#allowDates");
    assert.ok(await p.isDisabled("#exportDates"));
    await p.check("#confirmDrop");
    const change = await read("#exportDates");
    assert.deepEqual(JSON.parse(change).withdrawn, ["BAG"]);
    const { open } = require("../tools/mend_agent.cjs");
    const limited = { ...grant, replacements: 2 };
    const revised = open(text, limited);
    assert.equal(revised.replace(change, at + 5 * 60), "replanned");
    assert.deepEqual(revised.status().times, [at + 3600]);
    await p.clock.fastForward(3000);
    await p.check("#withdrawAll");
    assert.ok(await p.isHidden("#scheduleReview"));
    assert.ok(await p.isDisabled("#whenFile"));
    await p.click("#readDates");
    await p.check("#allowDates");
    assert.ok(await p.isDisabled("#exportDates"));
    await p.check("#confirmDrop");
    const withdrawal = await read("#exportDates");
    assert.deepEqual(JSON.parse(withdrawal).withdrawn, ["LAMP", "BAG"]);
    const again = open(text, limited, revised.checkpoint());
    assert.equal(again.replace(withdrawal, at + 6 * 60), "replanned");
    assert.equal(again.replace(withdrawal, at + 6 * 60), "duplicate");
    assert.deepEqual(again.status().times, [at + 3 * 3600]);
    assert.throws(() => again.replace(change, at + 7 * 60));
    assert.equal(again.advance(at + 3 * 3600).state, "read");
    assert.equal(open(text, limited, again.checkpoint()).advance(at + 3 * 3600).state, "closed");
    const t = timer(text, grant),
      now = at + 3 * 3600;
    assert.equal(t.advance(at).due, now);
    await p.clock.fastForward((3 * 3600 - 120 - 3) * 1000);
    assert.equal(await p.isHidden("#scheduleReview"), true);
    const resumed = timer(text, grant, t.checkpoint());
    assert.equal(resumed.advance(now + 1).state, "read");
    const after = timer(text, grant, resumed.checkpoint());
    assert.equal(after.advance(now + 2).state, "closed");
    await p.click("#todayTab");
    await p.click("#openShop");
    await p.fill("#store", "demo-shop");
    await p.setInputFiles("#csv", path.resolve(__dirname, "../examples/twin/pricewindow-third.csv"));
    await p.fill("#observed", "2030-06-01T12:00");
    await p.check("#confirm");
    await p.click("#build");
    await p.check("#approve");
    const current = await read("#fixed"),
      { prices, ...spec } = A.read(current);
    assert.deepEqual(spec.scope, scope);
    assert.equal(spec.observedAt, now);
    const view = a.whole(spec, grant.items, current);
    assert.equal(view.matched, 2);
    const totals = [];
    for (const item of grant.items) {
      const cfg = {
        scope,
        item,
        registeredAt: at - 3600,
        registeredStep: at - 3600,
        localId: item,
        approved: true,
        priceOnly: true,
        reserve: 60,
        until: grant.until,
        maxAge: 300,
        ceiling: "100000",
        price: "110000",
      };
      const w = a.watch(cfg),
        { task } = w.observe(view, now + 2);
      const total = String(Number(task.price) + 2000);
      const response = {
        ...scope,
        step: spec.step,
        forTask: task,
        quantity: 1,
        available: true,
        item,
        price: task.price,
        observedAt: now + 3,
        extra: "2000",
        total,
      };
      assert.ok(w.accepts(task, response, now + 3));
      assert.ok(!w.accepts(task, response, now + 4));
      assert.equal(a.watch(cfg, w.checkpoint()).observe(view, now + 4).state, "closed");
      totals.push(total);
    }
    assert.deepEqual(totals, ["100000", "89000"]);
    assert.deepEqual(errors, []);
    assert.deepEqual(requests, [url]);
    console.log(
      "Schedule correction, withdrawals, separate seller exports, one timed read across restarts; deadlines, two synthetic quotes, deduplication and offline passed",
      totals,
      requests.length,
    );
  } finally {
    await browser.close();
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
