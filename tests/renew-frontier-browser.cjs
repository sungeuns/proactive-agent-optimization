"use strict";
const fs = require("node:fs"),
  path = require("node:path"),
  assert = require("node:assert/strict"),
  vm = require("node:vm");
const { pathToFileURL } = require("node:url");
const file = path.resolve(__dirname, "../docs/renew-frontier.ko.html"),
  url = pathToFileURL(file).href;
const html = fs.readFileSync(file, "utf8");
const load = (name) =>
  JSON.parse(
    fs.readFileSync(
      path.resolve(
        __dirname,
        "../results/measured/catch-renew-" + name + ".json",
      ),
      "utf8",
    ),
  );
const doc = load("frontier"),
  old = load("partition");
const script = (id) =>
  html.match(
    new RegExp('<script[^>]*id="' + id + '"[^>]*>([^]*?)</script>'),
  )[1];
assert.match(html, /connect-src 'none'/);
assert.match(html, /CC0/);
assert.doesNotMatch(
  html,
  /<(?:a|img|link|iframe)\s|<script[^>]*\ssrc=|localStorage|navigator\.|fetch\(|WebSocket|XMLHttpRequest/i,
);
assert.deepEqual(JSON.parse(script("records")), doc);
const { methods, model } = vm.runInNewContext(
  script("model") + "\n({methods,model})",
  Object.create(null),
  { timeout: 1000 },
);
const fmt = (i) => i.toLocaleString("ko-KR");
const pct = (v, n) => (n ? ((100 * v) / n).toFixed(2) + "%" : "기회 없음");
const widths = {
  price: 0,
  pair: 0,
  gross: 0,
  private: 0,
  reserve: 0,
  all: 0,
  age: 1,
  mode: 1,
  both: 1,
  coupon: 2,
  delegate: 4,
  direct: 4,
};
const fixtures = [];
let count = 0;
for (const [focus, series] of Object.entries(doc.samples))
  for (const [size, row] of Object.entries(series))
    for (const [way, deals] of Object.entries(row.cases))
      for (const [deal, c] of Object.entries(deals))
        for (const slots of [1, 4, 16])
          for (const fee of [0, 128, 512, 2048]) {
            const meta = row.meta,
              n = meta.n,
              h = 16 + fee,
              goal = c.counts.target;
            const previous = old.samples[focus][size],
              state = model(doc, way, deal, focus, size, slots, fee);
            assert.equal(n, 12 * Number(size));
            assert.equal(c.counts.nominal, previous.counts.target);
            assert.equal(
              goal,
              previous.counts.target - c.counts.outside + c.counts.extra,
            );
            assert.equal(c.routes.all.sent, previous.body["20"].sent);
            assert.equal(c.routes.price.sent, previous.body.front.sent);
            assert.deepEqual(state.counts, c.counts);
            assert.deepEqual(state.meta, meta);
            assert.deepEqual(state.stress, c.stress);
            let last = new Set(),
              origin = 0;
            for (const [i, p] of doc.panels.entries()) {
              const here = new Set();
              for (let j = 0; j < 16; j++)
                if (previous.zones[i] & (1 << j)) here.add(j % slots);
              for (const zone of here)
                origin +=
                  h + (last.has(zone) ? Math.min(p.patch, p.full) : p.full);
              last = here;
            }
            assert.deepEqual(
              Object.keys(state.amounts).sort(),
              Object.keys(widths).sort(),
            );
            const k =
              methods[
                (fixtures.length + Math.floor(fixtures.length / 12)) %
                  methods.length
              ][0];
            const stress = fixtures.length % 2 ? "random" : "first";
            const fields = [],
              cells = [];
            for (const [name] of methods) {
              const v = state.amounts[name],
                measured = c.routes[name === "direct" ? "delegate" : name];
              const cost = n * (h + 40 + widths[name]) + measured.reply,
                device = cost / n,
                server = name === "direct" ? cost : origin;
              const correct = goal - measured.miss - measured.other;
              assert.equal(v.hit, correct);
              assert.equal(v.origin, server);
              assert.equal(v.device, device);
              assert.equal(v.excess, measured.excess);
              assert.equal(v.tie, measured.tie);
              assert.equal(v.sent, measured.sent);
              cells.push(
                [correct, measured.miss, measured.other]
                  .map(fmt)
                  .concat(device.toFixed(2)),
              );
              if (name === k)
                fields.push(
                  pct(correct, goal),
                  fmt(server) + " B",
                  device.toFixed(2) + " B",
                  fmt(measured.sent) + "개",
                  pct(measured.sent, c.routes.all.sent),
                );
              count++;
            }
            const e = c.stress[stress];
            fields.push(
              "제외 후 남은 기회 " +
                fmt(e.target) +
                "건 중 ‘쿠폰까지 대비’는 " +
                fmt(e.miss) +
                "건을 놓치고 " +
                fmt(e.other) +
                "건에서 다른 상품을 고릅니다.",
            );
            fixtures.push({
              ids: { focus, size, way, deal, slots, fee, method: k, stress },
              fields,
              cells,
            });
          }
assert.equal(count, 9216);
assert.equal(fixtures.length, 768);
console.log("PASS 9216 paths, 768 aggregate settings");
async function run() {
  if (process.argv.includes("--data-only")) return;
  const browser = await require("playwright").chromium.launch();
  try {
    for (const width of [320, 390, 768, 1080, 1360]) {
      const page = await browser.newPage({
        offline: true,
        locale: "ko-KR",
        viewport: { width, height: 880 },
        isMobile: width < 600,
        hasTouch: width < 600,
      });
      const errors = [],
        requests = [];
      page.on("pageerror", (e) => errors.push(e.message));
      page.on("request", (r) => requests.push(r.url()));
      page.setDefaultTimeout(5000);
      await page.goto(url);
      assert.equal(await page.textContent("#old"), "74.55%");
      assert.equal(await page.textContent("#hit"), "100.00%");
      assert.equal(await page.textContent("#device"), "579.59 B");
      assert.match(await page.textContent("#info"), /99\.85%/);
      assert.match(await page.textContent("#invalid"), /6,971/);
      assert.match(await page.textContent("#example"), /^B/);
      await page.check("#discount");
      assert.match(await page.textContent("#example"), /^쿠폰/);
      assert.equal(await page.textContent("#amountA"), "1,100원");
      await page.uncheck("#ship");
      assert.equal(await page.textContent("#amountA"), "800원");
      await page.click('[data-id="pair"]');
      assert.match(await page.textContent("#newLoss"), /566/);
      await page.selectOption("#method", "direct");
      assert.equal(await page.textContent("#origin"), "28,227,134 B");
      await page.selectOption("#way", "visit");
      await page.selectOption("#deal", "none");
      assert.equal(await page.textContent("#old"), "100.00%");
      await page.click("#reset");
      assert.equal(await page.textContent("#origin"), "190,293 B");
      await page.click("summary");
      const result = await page.evaluate(
        (items) =>
          items.map((options) => {
            for (const [k, v] of Object.entries(options))
              document.getElementById(k).value = v;
            document
              .getElementById("method")
              .dispatchEvent(new Event("change"));
            return {
              fits: document.documentElement.scrollWidth <= innerWidth,
              fields: [
                "hit",
                "origin",
                "device",
                "sent",
                "portion",
                "blocked",
              ].map((k) => document.getElementById(k).textContent),
              cells: Array.from(document.querySelectorAll("tbody tr"), (r) =>
                Array.from(r.querySelectorAll("td"), (el) => el.textContent),
              ),
            };
          }),
        fixtures.map((f) => f.ids),
      );
      for (const [i, r] of result.entries()) {
        const f = fixtures[i];
        assert.ok(r.fits, width + " " + JSON.stringify(f.ids));
        assert.deepEqual(r.fields, f.fields);
        assert.deepEqual(r.cells, f.cells);
      }
      assert.deepEqual(requests, [url]);
      assert.deepEqual(errors, []);
      await page.close();
    }
    console.log(
      "PASS 3840 configurations across five widths with no external requests",
    );
  } finally {
    await browser.close();
  }
}
run().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
