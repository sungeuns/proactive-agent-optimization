"use strict";
// NODE_PATH=<playwright node_modules> node tests/sift-browser.cjs
const assert = require("node:assert/strict");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const { chromium } = require("playwright");
const docs = path.resolve(__dirname, "../docs");
const base = "https://pages.invalid/proactive-agent-optimization/";
const file = "renew-sift.ko.html";
const local = pathToFileURL(path.join(docs, file)).href;
const assets = [
  file,
  "pulse.svg",
  "headset.svg",
  "renew-sift.js",
  "renew-sift.css",
];

async function layouts(page) {
  for (const language of ["ko", "en"]) {
    if ((await page.getAttribute("html", "lang")) !== language)
      await page.click("#language");
    assert.equal(await page.getAttribute("html", "lang"), language);
    for (const width of [
      320, 360, 390, 412, 520, 596, 768, 795, 796, 970, 971, 1024, 1280, 1440,
    ]) {
      await page.setViewportSize({ width, height: 850 });
      const ok = await page.evaluate(
        () =>
          document.documentElement.scrollWidth <= innerWidth &&
          [...document.images].every(
            (img) => img.complete && img.naturalWidth > 0,
          ) &&
          document.querySelector("#budget").scrollWidth <=
            document.querySelector("#budget").clientWidth + 1 &&
          [...document.querySelectorAll(".offer strong")].every(
            (e) => e.clientHeight < 36,
          ),
      );
      assert.ok(ok, language + " layout at " + width);
    }
  }
}

// Derive outcomes directly from the four clock positions, independently of the UI filter loop.
async function scenarios(page) {
  const scenarios = await page.evaluate(() => {
    const $ = (id) => document.getElementById(id);
    const results = [];
    for (const cap of [
      1, 98999, 99000, 99999, 100000, 100001, 100999, 101000, 124999,
    ]) {
      for (const price of [94000, 95000, 96000]) {
        for (let mask = 0; mask < 16; mask++) {
          const [other, early, swap, cancel] = [
            "other",
            "early",
            "swap",
            "cancel",
          ].map((id, i) => ($(id).checked = !!(mask & (1 << i))));
          $("budget").value = String(cap);
          $("price").value = String(price);
          $("price").dispatchEvent(new Event("input"));
          const rows = [...document.querySelectorAll(".decision")].map((r) => [
            r.dataset.trigger,
            r.dataset.state,
          ]);
          results.push({ cap, price, other, early, swap, cancel, rows });
        }
      }
    }
    return results;
  });
  for (const row of scenarios) {
    const { other, early, swap, cap, price, cancel } = row;
    const first = ["1000", "inactive"];
    const second = ["2000", swap ? "sku" : cap < 100001 ? "over" : "alert"];
    const finalState = cancel
      ? "inactive"
      : cap >= price + 5000
        ? "alert"
        : "over";
    const final = ["3000", finalState];
    const id = early ? second : final;
    const strict =
      early && !swap && cap >= 100001
        ? second
        : cap >= price + 5000
          ? final
          : ["timeout", finalState];
    assert.deepEqual(
      row.rows,
      [other ? first : id, id, strict],
      JSON.stringify(row),
    );
  }
  await page.click("#reset");
  return scenarios.length;
}
async function run() {
  const browser = await chromium.launch();
  try {
    const ctx = await browser.newContext({ reducedMotion: "reduce" });
    const errors = [];
    // Serve only known static files through a mock project prefix. Block all other requests.
    await ctx.route("**/*", (route) => {
      const request = route.request();
      const url = request.url().split("?")[0];
      for (const name of assets) {
        if (request.method() !== "GET") break;
        if (url === pathToFileURL(path.join(docs, name)).href)
          return route.continue();
        if (url === base + name)
          return route.fulfill({ path: path.join(docs, name) });
      }
      errors.push(request.url());
      return route.abort();
    });
    const page = await ctx.newPage();
    page.setDefaultTimeout(9000);
    page.on("pageerror", (e) => errors.push(e.message));
    page.on("console", (m) => {
      if (m.type() === "error") errors.push(m.text());
    });
    const states = () =>
      page
        .locator(".decision")
        .evaluateAll((rows) => rows.map((r) => r.dataset.state));
    await page.goto(local);
    await page.waitForSelector(".decision");
    assert.deepEqual(await states(), ["inactive", "over", "alert"]);
    assert((await page.innerText("#decisions")).includes("₩100,000"));
    await page.click("summary");
    await layouts(page);
    await page.click("#more");
    assert.deepEqual(await states(), ["inactive", "alert", "alert"]);
    await page.check("#swap");
    assert.deepEqual(await states(), ["inactive", "sku", "alert"]);
    await page.click("#less");
    await page.check("#cancel");
    assert.deepEqual(await states(), ["inactive", "sku", "inactive"]);
    assert(
      (await page.innerText("#decisions")).includes("3.25s CL-01 ₩125,000"),
    );
    await page.uncheck("#early");
    assert(await page.isDisabled("#swap"));
    await page.uncheck("#other");
    await page.uncheck("#cancel");
    assert.deepEqual(await states(), ["alert", "alert", "alert"]);
    await page.selectOption("#price", "96000");
    assert.deepEqual(await states(), ["over", "over", "over"]);
    assert.equal(
      await page.getAttribute(".decision:last-child", "data-trigger"),
      "timeout",
    );
    for (const invalid of [
      "",
      "-1",
      "0",
      "125000",
      "1.5",
      "1e5",
      "10,00",
      "abc",
    ]) {
      await page.fill("#budget", invalid);
      assert.deepEqual(await states(), ["invalid", "invalid", "invalid"]);
      assert(await page.isDisabled("#play"));
    }
    await page.click("#reset");
    assert.equal(await page.inputValue("#budget"), "100,000");
    await page.click("#play");
    await page.click("#more");
    assert.equal(await page.getAttribute("#play", "aria-pressed"), "false");
    await page.click("#reset");
    const count = await scenarios(page);
    await page.goto(base + file + "?lang=en");
    await page.waitForSelector(".decision");
    assert.equal(await page.getAttribute("html", "lang"), "en");
    assert.equal(
      await page.getAttribute("#lab", "href"),
      base + "index.html?lang=en#evidence",
    );
    await page.focus("#play");
    await page.keyboard.press("Enter");
    assert.equal(await page.getAttribute("#play", "aria-pressed"), "true");
    assert.deepEqual(await states(), ["waiting", "waiting", "waiting"]);
    await page.waitForSelector(
      '.decision[data-trigger="1000"][data-state="inactive"]',
    );
    await page.waitForSelector('#play[aria-pressed="false"]');
    assert.deepEqual(await states(), ["inactive", "over", "alert"]);
    await page.click("#language");
    assert.equal(await page.getAttribute("html", "lang"), "ko");
    assert.deepEqual(errors, []);
    console.log(
      "Sift verified",
      count,
      "offer and budget cases, 28 layouts, local files, simulated project prefix and replay.",
    );
  } finally {
    await browser.close();
  }
}
run().catch((err) => {
  console.error(err);
  process.exitCode = 1;
});
