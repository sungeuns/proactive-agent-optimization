"use strict";
const assert = require("node:assert/strict"),
  fs = require("node:fs"),
  path = require("node:path"),
  vm = require("node:vm");
const { pathToFileURL } = require("node:url");
const file = path.resolve(__dirname, "../docs/renew-stockflags.ko.html");
const html = fs.readFileSync(file, "utf8");
const data = JSON.parse(
  fs.readFileSync(
    path.resolve(__dirname, "../results/measured/catch-renew-stockflags.json"),
    "utf8",
  ),
);
const source = (id) =>
  html.match(
    new RegExp('<script[^>]*id="' + id + '"[^>]*>([^]*?)</script>'),
  )[1];
assert.deepEqual(JSON.parse(source("records")), data);
assert.match(html, /connect-src 'none'/);
assert.doesNotMatch(
  html,
  /<(?:a|img|link|iframe)\s|<script[^>]*\ssrc=|localStorage|navigator\.|fetch\(|WebSocket|XMLHttpRequest/i,
);
const summarize = vm.runInNewContext(
  source("model") + "\nsummarize",
  Object.create(null),
  { timeout: 1000 },
);
const tests = [];
const f = (n) => n.toLocaleString("ko-KR");
for (const [store, sample] of Object.entries(data.samples)) {
  for (const flag of ["stock", "available"])
    for (const [id, group] of Object.entries(sample.scores))
      for (const [proxy, row] of Object.entries(group.proxies)) {
        const history = id.startsWith("price") ? "price" : "standard",
          clean = id.endsWith("complete");
        const model = summarize(data, store, flag, history, clean, proxy);
        assert.deepEqual(model.record, row);
        assert.equal(
          model.shares.reduce((a, b) => a + b, 0),
          sample.raw.priced[flag].n,
        );
        assert.equal(
          model.shares[0],
          sample.raw.follow[flag].same + sample.raw.follow[flag].changed,
        );
        const cells = [];
        for (const [name, values] of model.policies) {
          const z = row.arms[name];
          const expected = [
            z.issued,
            z.hit,
            z.issued - z.hit,
            row.target - z.hit,
          ];
          assert.deepEqual([...values], expected);
          cells.push(...expected.map(f));
        }
        for (const [name, values] of model.focus) {
          const z = sample.explore.single[name];
          const expected = [z.hit, z.extra, z.miss, z.seconds.n];
          assert.deepEqual([...values], expected);
          cells.push(...expected.map(f));
        }
        const p = sample.raw.priced[flag];
        tests.push({
          store,
          flag,
          proxy,
          clean,
          history,
          cells,
          fields: [
            f(p.n) + "행",
            ...[
              p.normal,
              p.discount,
              group.items,
              group.events,
              row.target,
            ].map((n) => f(n) + "건"),
          ],
        });
      }
}
assert.equal(tests.length, 96);
console.log("PASS 96 offline settings");
async function main() {
  if (process.argv.includes("--data-only")) return;
  const browser = await require("playwright").chromium.launch();
  try {
    for (const width of [320, 390, 768, 1080, 1360]) {
      const page = await browser.newPage({
        offline: true,
        viewport: { width, height: 860 },
        locale: "ko-KR",
        isMobile: width < 600,
        hasTouch: width < 600,
      });
      const errors = [],
        requests = [];
      page.on("pageerror", (e) => errors.push(e.message));
      page.on("request", (r) => requests.push(r.url()));
      await page.goto(pathToFileURL(file).href);
      assert.equal(await page.textContent("#conflict"), "5,240행");
      await page.click('[data-flag="available"]');
      assert.equal(await page.textContent("#conflict"), "250행");
      await page.selectOption("#history", "price");
      await page.check("#clean");
      assert.equal(await page.textContent("#target"), "9,053건");
      await page.click("summary");
      const actual = await page.evaluate(
        (cases) =>
          cases.map(({ store, flag, proxy, clean, history }) => {
            const by = (id) => document.getElementById(id);
            by("store").value = store;
            by("history").value = history;
            by("proxy").value = proxy;
            by("clean").checked = clean;
            document.querySelector('[data-flag="' + flag + '"]').click();
            return {
              cells: [...document.querySelectorAll("tbody td")].map(
                (el) => el.textContent,
              ),
              fields: [
                "conflict",
                "normal",
                "discount",
                "items",
                "events",
                "target",
              ].map((k) => by(k).textContent),
              fits:
                document.documentElement.scrollWidth <= innerWidth &&
                document.querySelectorAll("tr.active").length === 2,
            };
          }),
        tests,
      );
      for (const [i, row] of actual.entries()) {
        assert.ok(row.fits, width + " / " + i);
        assert.deepEqual(row.fields, tests[i].fields);
        assert.deepEqual(row.cells, tests[i].cells);
      }
      assert.deepEqual(requests, [pathToFileURL(file).href]);
      assert.deepEqual(errors, []);
      await page.close();
    }
    console.log("PASS 480 browser settings, 5 widths, no external requests");
  } finally {
    await browser.close();
  }
}
main().catch((err) => {
  console.error(err);
  process.exitCode = 1;
});
