"use strict";
// File-only Chromium exercise. The CLI must never publish a private trace.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const { chromium } = require("playwright");
const { recorder, project } = require("../tools/patrol.cjs");
const { parse } = require("../tools/patrol_feed.js");
const { modes } = require("../tools/rung.js");
const study = require("../tools/rung_study.js");
const lab = require("../results/rung.json");
const edges = require("../results/rung-edges.json");
const trials = require("../results/measured/rung-store.json");
const screens = require("../results/measured/rung-screen-held.json");
const panels = require("../results/rung-history.json");
const target = pathToFileURL(path.resolve(__dirname, "../docs/patrol.ko.html")).href;
const examples = [1, 2, 3].map((i) =>
  fs.readFileSync(path.resolve(__dirname, "../examples/patrol/us-" + i + ".jsonl"), "utf8"),
);
const fields = ["timely", "found", "checks"];
const historyOrder = [
  "price",
  "changed",
  "free",
  "stamp",
  "feeSafe",
  "feePossible",
  "totalSafe",
  "totalPossible",
  "exact",
];
const masks = ["all", "miss", "alternate", "sparse"];
const numbers = (policies, order = modes) => order.map((k) => fields.map((f) => policies[k][f]));

async function test(browser, width) {
  const page = await browser.newPage({
    offline: true,
    serviceWorkers: "block",
    viewport: { width, height: 940 },
  });
  const requests = [],
    errors = [];
  page.on("pageerror", (e) => errors.push(String(e)));
  page.on("request", (r) => requests.push(r.url().split("#")[0]));
  page.setDefaultTimeout(7000);
  const select = (id, value) =>
    page.selectOption("#" + id, typeof value === "object" ? value : String(value));
  const options = (id) =>
    page.locator("#" + id + " option").evaluateAll((opts) => opts.map((o) => o.value));
  const rows = (id) =>
    page.locator("#" + id + " tr").evaluateAll((lines) =>
      lines.map((r) =>
        Array.from(r.cells)
          .slice(1)
          .map((cell) => {
            const raw = cell.textContent.trim().replaceAll(",", "");
            if (!/^\d+$/.test(raw)) throw Error("Non-numeric table value: " + cell.textContent);
            return Number(raw);
          }),
      ),
    );
  const fits = async () => {
    assert(
      await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth),
      "page overflow at " + width,
    );
    assert.deepEqual(errors, []);
  };
  async function verifyLab(index, step, mask, budget) {
    const groups = ["special", "default"].map(
      (zone) => lab.stores[index][zone][step][mask][budget],
    );
    const expected = modes.map((m) =>
      fields.map((f) => groups.reduce((sum, g) => sum + g.policies[m][f], 0)),
    );
    assert.deepEqual(
      await rows("rTable"),
      expected,
      "lab " + [width, index, step, mask, budget].join("/"),
    );
    assert.equal(await page.locator("#endings .endOption").count(), 3);
  }
  async function verifySaved(frames, source, format, budgetMinor, step, pattern) {
    const bundle = study.build(frames, step, format === "usd" ? "USD" : "KRW");
    const seen = study.visible(frames.length, pattern);
    const totals = study.compare(bundle, seen, budgetMinor).totals;
    const endings = study.edges(bundle, seen, budgetMinor);
    assert.deepEqual(await rows("localTable"), [
      ...numbers(totals.policies),
      ...numbers(endings.policies, ["99", "both"]),
    ]);
    const pending = page.waitForEvent("download");
    await page.click("#localSave");
    const download = await pending;
    assert.equal(download.suggestedFilename(), "offerwatch-once.json");
    const raw = fs.readFileSync(await download.path(), "utf8");
    assert.doesNotMatch(
      raw,
      /PRIVATE_TRACE|X(?:3[4-9]|4[01])|63122|04524|item_id|seller_name|P0[1-5]|shop\.example|\.jsonl|https?:/i,
    );
    assert.deepEqual(JSON.parse(raw), {
      version: "rung-report-1",
      source,
      format,
      budgetMinor,
      step,
      pattern,
      totals,
      edges: endings,
    });
    await fits();
  }
  async function cleared() {
    assert(await page.isHidden("#ownRung"));
    assert(await page.isDisabled("#localSave"));
    for (const id of ["localHead", "localRisk", "localTable", "budget", "files"]) {
      const value =
        id === "budget" || id === "files"
          ? await page.inputValue("#" + id)
          : await page.textContent("#" + id);
      assert.equal(value.trim(), "", "retained " + id);
    }
  }
  try {
    await page.goto(target + "#rung");
    await page.waitForSelector("#rungLab");
    await page.waitForSelector("#rScreens section");
    assert.equal(await page.getAttribute('[data-mode="rung"]', "aria-pressed"), "true");
    assert.equal(await page.inputValue("#rBudget"), "10000");
    assert.equal(await page.inputValue("#rStep"), "500");
    assert.equal(await page.inputValue("#rMask"), "miss");
    assert.equal(await page.locator("#rStore").evaluate((el) => el.selectedIndex), 0);
    assert.deepEqual(await options("rBudget"), edges.budgets.map(String));
    await verifyLab(0, 500, "miss", 10000);
    await page.evaluate(() => document.fonts.ready.then(() => true));
    await fits();
    if (process.argv.includes("--preview") && [390, 1240].includes(width)) {
      await page.screenshot({
        path: path.resolve(__dirname, "../artifacts/OfferWatch-rung-" + width + ".png"),
        fullPage: true,
      });
    }
    for (const b of [9999, 10001, 10000]) {
      await page.click('[data-limit="' + b + '"]');
      assert.equal(await page.inputValue("#rBudget"), String(b));
      await verifyLab(0, 500, "miss", b);
    }
    await page
      .locator("#rungLab details")
      .filter({ has: page.locator("#rTable") })
      .locator("summary")
      .click();
    for (const [index, shop] of screens.stores.entries()) {
      await select("rTrial", { index });
      for (const trial of shop.cases) {
        await select("rCase", trial.role);
        const cards = page.locator("#rScreens section");
        assert.equal(await cards.count(), modes.length);
        const wanted = modes.map((m) => {
          const j = trial.methods.indexOf(m);
          const runs = [...trial.firstScreens[j].runs, ...trial.screens[j].runs];
          assert(runs.length <= 1);
          return runs[0]?.[1] ?? null;
        });
        const actual = await cards.evaluateAll((list) =>
          list.map((el) => ({ pass: el.classList.contains("pass"), text: el.textContent })),
        );
        assert.deepEqual(
          actual.map((x) => x.pass),
          wanted.map(Boolean),
          trial.role,
        );
        for (const [i, amount] of wanted.entries())
          if (amount) assert(actual[i].text.includes(amount), trial.role + " " + modes[i]);
        await fits();
      }
      await select("rStore", { index });
      for (const g of [100, 500, 1000]) {
        await select("rStep", g);
        for (const mask of masks) {
          await select("rMask", mask);
          for (const budget of width === 1240 ? edges.budgets : [9999, 10000]) {
            await select("rBudget", budget);
            await verifyLab(index, g, mask, budget);
          }
          await fits();
        }
      }
    }
    for (const [index, { full }] of Object.values(panels.files).entries()) {
      await select("rYear", { index });
      for (const key of ["cent", "dollar"]) {
        await select("rTarget", key);
        for (const interval of ["always", "gap8", "every4"]) {
          await select("rConnect", interval);
          const sample = full[key][interval];
          for (const step of [10, 100, 500]) {
            await select("rUS", step);
            assert.deepEqual(
              await rows("rHistory"),
              numbers({ ...sample, ...sample.steps[step] }, historyOrder),
            );
          }
          await fits();
        }
      }
    }
    await page.click('[data-mode="input"]');
    await page.click("#mock");
    await page.click("#ownRung summary");
    await page.waitForSelector("#localTable tr");
    assert.deepEqual(await options("localStep"), ["10", "100", "500"]);
    assert.equal(await page.inputValue("#localStep"), "10");
    assert.equal(await page.inputValue("#localMask"), "all");
    const feed = parse(examples).frames;
    await verifySaved(feed, "가상 예시", "usd", 2000, 10, "all");
    await page.fill("#budget", "1.2");
    assert(await page.isDisabled("#localSave"));
    await page.fill("#budget", "19.99");
    await select("localStep", 100);
    await select("localMask", "miss");
    await verifySaved(feed, "가상 예시", "usd", 1999, 100, "miss");
    await page.click("#clear");
    await cleared();
    await select("format", "trace");
    const record = recorder();
    trials.stores[0].samples.forEach(record.push);
    const trace = record.finish();
    await page.setInputFiles("#files", {
      name: "PRIVATE_TRACE.json",
      mimeType: "application/json",
      buffer: Buffer.from(JSON.stringify(trace)),
    });
    await page.click("#read");
    await page.click("#ownRung summary");
    await page.waitForSelector("#localTable tr");
    assert.deepEqual(await options("localStep"), ["100", "500", "1000"]);
    assert.equal(await page.inputValue("#localStep"), "500");
    assert.equal(await page.inputValue("#localMask"), "all");
    for (const zone of ["special", "default"]) {
      await select("area", zone);
      const pattern = zone === "special" ? "alternate" : "sparse";
      const step = zone === "special" ? 500 : 1000;
      await select("localStep", step);
      await select("localMask", pattern);
      await verifySaved(project(trace, zone), "내 관측", zone, 10000, step, pattern);
    }
    await page.click('[data-mode="rung"]');
    await cleared();
    assert(await page.isVisible("#rungLab"));
    assert.deepEqual(requests, [target]);
    await fits();
    console.log("Rung offline", width, "OK");
  } finally {
    await page.close();
    if (errors.length) console.error(errors);
  }
}

(async () => {
  const browser = await chromium.launch();
  try {
    for (const w of [1240, 390, 320, 768]) await test(browser, w);
  } finally {
    await browser.close();
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
