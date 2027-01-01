"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const { createHash } = require("node:crypto");
const fs = require("node:fs");
const vm = require("node:vm");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const root = path.resolve(__dirname, "..");
const file = path.join(root, "docs/lantern-guest.ko.html");
const html = fs.readFileSync(file, "utf8");
const scripts = [...html.matchAll(/<script[^>]*>(.*?)<\/script>/gs)].map(
  (m) => m[1],
);
const data = JSON.parse(scripts[0]);
const result = (name) =>
  JSON.parse(
    fs.readFileSync(path.join(root, "results", name + ".json"), "utf8"),
  );
test("self-contained panel, inline hashes and both rounds of store measurements", () => {
  assert.deepEqual(data, result("lantern-guest-panel"));
  for (const part of [...scripts, html.match(/<style>(.*?)<\/style>/s)[1]]) {
    const digest = createHash("sha256").update(part).digest("base64");
    assert.ok(html.includes("'sha256-" + digest + "'"));
  }
  const times = (name) =>
    result("measured/lantern-guest-" + name).runs.map((r) => ({
      mode: r.mode,
      timely: r.attempts.reduce(
        (n, a) => n + (a.stop < r.fall[0] + 5000 ? a.report.ready.length : 0),
        0,
      ),
      lasted: Math.max(...r.attempts.map((a) => a.stop)) - r.fall[0],
      sql:
        r.queries.reduce((a, b) => a + b) +
        r.attempts
          .flatMap((a) => a.proofs)
          .reduce((n, p) => n + p[1].queries, 0),
    }));
  const runs = times("burst");
  const numbers = [
    ...html
      .match(/<div class="race".*?<\/div>/s)[0]
      .matchAll(/<b(?: class="winner")?>(\d+)<\/b>/g),
  ].map((m) => +m[1]);
  assert.deepEqual(
    numbers,
    ["solo", "pool", "public"].flatMap((k) =>
      runs.filter((r) => r.mode === k).map((r) => r.timely),
    ),
  );
  for (const r of runs.filter((r) => r.mode === "public"))
    assert.ok(html.includes(r.lasted + "ms"));
  for (const r of times("complete").slice(0, 8)) {
    assert.ok(html.includes(r.lasted.toLocaleString("en-US") + "ms"));
    if (r.mode === "individual")
      assert.ok(html.includes(r.sql.toLocaleString("en-US") + "회"));
  }
});
test("the full selector matrix agrees with the historical histogram", () => {
  const nodes = {};
  function node(key) {
    if (!nodes[key])
      nodes[key] = {
        setAttribute() {},
        addEventListener() {},
        classList: { toggle() {} },
        querySelector(n) {
          return node(key + n);
        },
      };
    return nodes[key];
  }
  const opts = {};
  for (const match of html.matchAll(/<select id="(\w+)">(.*?)<\/select>/gs)) {
    const [, id, body] = match;
    opts[id] = [
      ...body.matchAll(/<option(?: value="([^"]+)")?(?: selected)?>([^<]+)/g),
    ].map((m) => m[1] || m[2].trim());
    node(id).value = opts[id][0];
  }
  node("panel").textContent = scripts[0];
  const ctx = vm.createContext({
    document: {
      getElementById: node,
      querySelectorAll() {
        return [];
      },
    },
  });
  vm.runInContext(scripts[1], ctx);
  let checked = 0;
  function walk([key, ...rest]) {
    if (key) {
      for (const opt of opts[key]) {
        node(key).value = opt;
        walk(rest);
      }
      return;
    }
    ctx.update();
    const { year, size, coverage, scope, join, seller, work } =
      Object.fromEntries(Object.keys(opts).map((k) => [k, node(k).value]));
    const sample = data.results[year];
    const main = sample.models[join][coverage].starts[size][work];
    const hist =
      join === "first"
        ? [0, sample.history.target]
        : data.source[year].eligible_dates;
    const baseline = main.every - sample.history.drops;
    const buckets = Array(+scope).fill(0);
    for (let i = 0; i < size; i++) buckets[i % buckets.length]++;
    let grouped = 0;
    for (const count of buckets)
      for (const [i, n] of hist.entries())
        grouped += n * (1 - (1 - i / (hist.length - 1)) ** count);
    grouped = baseline + (grouped * coverage) / 100;
    for (const [id, expected] of Object.entries({
      individual: main.individual,
      shop: main[seller],
      host: grouped,
    })) {
      const printed = Number(
        node(id + "strong").textContent.replace(/[회,]/g, ""),
      );
      assert.ok(
        Math.abs(expected - printed) < 0.0051,
        id + " " + expected + " / " + printed,
      );
    }
    checked++;
  }
  walk(Object.keys(opts));
  assert.equal(checked, 1944);
});
if (process.env.LANTERN_GUEST_BROWSER === "1")
  test("offline desktop and touch layouts", async () => {
    const browser = await require("playwright").chromium.launch();
    try {
      const errors = [],
        requests = [];
      const page = await browser.newPage({
        locale: "ko-KR",
        offline: true,
        hasTouch: true,
      });
      page.on("pageerror", (e) => errors.push(e.message));
      page.on("console", (e) => {
        if (e.type() === "error") errors.push(e.text());
      });
      page.on("request", (r) => requests.push(r.url()));
      const url = pathToFileURL(file).href;
      await page.goto(url);
      assert.deepEqual(requests, [url]);
      for (const width of [1120, 375, 320]) {
        await page.setViewportSize({ width, height: 900 });
        const check = async () =>
          assert.equal(
            await page.evaluate(() => document.documentElement.scrollWidth),
            width,
          );
        const click = (selector) =>
          width === 1120
            ? page.locator(selector).click()
            : page.locator(selector).tap();
        for (const [preset, winner] of [
          ["one", "host"],
          ["four", "shop"],
          ["rare", "host"],
        ]) {
          await click('[data-example="' + preset + '"]');
          assert.ok(await page.locator("#" + winner + ".best").isVisible());
          await check();
        }
        for (const id of [
          "year",
          "coverage",
          "scope",
          "join",
          "seller",
          "size",
          "work",
        ]) {
          const select = page.locator("#" + id);
          await select.selectOption({ index: 0 });
          await check();
          await select.selectOption({
            index: (await select.locator("option").count()) - 1,
          });
          await check();
        }
        for (const summary of await page.locator("summary").all()) {
          await summary.click();
          await check();
          await summary.click();
        }
        await page.selectOption("#year", "1");
      }
      assert.deepEqual(errors, []);
      assert.deepEqual(requests, [url]);
    } finally {
      await browser.close();
    }
  });
