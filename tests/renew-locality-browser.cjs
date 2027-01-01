"use strict";
const fs = require("node:fs"),
  path = require("node:path"),
  assert = require("node:assert/strict"),
  vm = require("node:vm");
const { pathToFileURL } = require("node:url");
const file = path.resolve(__dirname, "../docs/renew-locality.ko.html");
const pageURL = pathToFileURL(file).href;
const html = fs.readFileSync(file, "utf8");
const input = JSON.parse(
  fs.readFileSync(
    path.resolve(__dirname, "../results/measured/catch-renew-locality.json"),
    "utf8",
  ),
);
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
const data = JSON.parse(script("records"));
assert.deepEqual(data, input);
const { model, modes, shortcuts } = vm.runInNewContext(
  script("model") + "\n({model,modes,shortcuts})",
  Object.create(null),
  { timeout: 1000 },
);
const fmt = (n) => n.toLocaleString("ko-KR", { maximumFractionDigits: 0 });
const fixtures = [];
let count = 0;
for (const [place, p] of Object.entries(input.samples))
  for (const [focus, f] of Object.entries(p))
    for (const [size, g] of Object.entries(f))
      for (const [slots, r] of Object.entries(g))
        for (const fee of [0, 128, 512, 2048]) {
          const c = r.counts;
          const s = model(data, place, focus, size, slots, fee);
          assert.deepEqual(s.counts, c);
          assert.equal(c.agents, 12 * Number(size));
          const baseline = (fee + 16 + 67) * c.agents + 9 * c.target;
          assert.deepEqual(
            Object.keys(modes).sort(),
            Object.keys(r.cost).sort(),
          );
          assert.deepEqual(
            Object.keys(shortcuts).sort(),
            Object.keys(r.loss).sort(),
          );
          const totals = [];
          for (const k of Object.keys(shortcuts)) {
            const e = r.loss[k],
              a = s.losses[k];
            assert.equal(
              a.total,
              e.blank + e.other + e.price + e.proof + e.outside,
            );
            assert.deepEqual(
              [a.miss, a.extra, a.wrong, a.proof],
              [e.blank, e.outside, e.price + e.other, e.proof],
            );
            totals.push(fmt(a.total) + "건");
          }
          const cells = [];
          for (const k of Object.keys(modes)) {
            const [n, b, visits, d] = r.cost[k],
              a = s.bills[k];
            const origin = b + n * 16 + n * fee;
            const ratio = baseline / origin;
            const device =
              k === "union"
                ? null
                : (d + visits * 16 + visits * fee) / c.agents;
            assert.equal(a.n, n);
            assert.equal(a.origin, origin);
            assert.equal(a.device, device);
            assert.equal(a.ratio, ratio);
            assert.equal(
              a.factor,
              device === null ? null : device / (baseline / c.agents),
            );
            cells.push([
              fmt(n),
              ratio < 0.01 ? "<0.01" : ratio.toFixed(2),
              device === null ? "—" : fmt(device),
            ]);
            count++;
          }
          const method = Object.keys(modes)[fixtures.length % 10];
          const b = s.bills[method];
          fixtures.push({
            ids: { place, focus, size, slots, fee, method },
            summary: [
              fmt(baseline) + " → " + fmt(b.origin) + " B",
              b.device === null
                ? "내부 전달 제외"
                : fmt(baseline / c.agents) + " → " + fmt(b.device) + " B",
              "같이 쓸 수 있는 상품 조회 " +
                (100 * (1 - c.local / (16 * c.agents))).toFixed(2) +
                "%",
            ],
            cells,
            totals,
          });
        }
assert.equal(count, 3840);
console.log("PASS 3840 cost cross-checks and 1536 shortcut outcomes");
async function run() {
  if (process.argv.includes("--data-only")) return;
  const browser = await require("playwright").chromium.launch();
  try {
    for (const width of [320, 390, 768, 1080, 1360]) {
      const page = await browser.newPage({
        offline: true,
        locale: "ko-KR",
        viewport: { width, height: 900 },
        isMobile: width < 600,
        hasTouch: width < 600,
      });
      const errors = [],
        requests = [];
      page.on("pageerror", (e) => errors.push(e.message));
      page.on("request", (r) => requests.push(r.url()));
      page.setDefaultTimeout(4000);
      await page.goto(pageURL);
      assert.equal(await page.textContent("#ratio"), "81.26배 절감");
      await page.selectOption("#slots", "16");
      assert.equal(await page.textContent("#ratio"), "5.08배 절감");
      await page.click("#reset");
      await page.selectOption("#focus", "cheap");
      await page.click('[data-id="split"]');
      assert.equal(await page.textContent("#ratio"), "89.28배 절감");
      assert.match(await page.textContent("#note"), /453/);
      await page.selectOption("#method", "union");
      assert.equal(await page.textContent("#factor"), "미측정");
      await page.click("summary");
      const results = await page.evaluate(
        (cases) =>
          cases.map((options) => {
            for (const [k, v] of Object.entries(options))
              document.getElementById(k).value = v;
            document
              .getElementById("method")
              .dispatchEvent(new Event("change"));
            const q = (s) =>
              Array.from(document.querySelectorAll(s), (el) => el.textContent);
            return {
              fits: document.documentElement.scrollWidth <= innerWidth,
              summary: ["origin", "device", "reuse"].map(
                (k) => document.getElementById(k).textContent,
              ),
              cells: Array.from(document.querySelectorAll("tbody tr"), (r) =>
                Array.from(r.querySelectorAll("td"), (el) => el.textContent),
              ),
              totals: q("#losses b"),
            };
          }),
        fixtures.map((f) => f.ids),
      );
      for (const [i, v] of results.entries()) {
        const q = fixtures[i];
        assert.ok(v.fits, width + " " + JSON.stringify(q.ids));
        assert.deepEqual(v.totals, q.totals);
        assert.deepEqual(v.summary, q.summary);
        assert.deepEqual(v.cells, q.cells);
      }
      assert.deepEqual(requests, [pageURL]);
      assert.deepEqual(errors, []);
      await page.close();
    }
    console.log(
      "PASS 1920 configurations across 5 widths with no external requests",
    );
  } finally {
    await browser.close();
  }
}
run().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
