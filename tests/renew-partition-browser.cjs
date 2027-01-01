"use strict";
const fs = require("node:fs"),
  path = require("node:path"),
  assert = require("node:assert/strict"),
  vm = require("node:vm");
const { pathToFileURL } = require("node:url");
const file = path.resolve(__dirname, "../docs/renew-partition.ko.html"),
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
const doc = load("partition"),
  old = load("locality");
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
const digits = (i) => i.toLocaleString("ko-KR", { maximumFractionDigits: 0 });
const decimal = (i) =>
  i.toLocaleString("ko-KR", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
const fixtures = [],
  bases = ["delegate", "compact", "saved", "atlas", "public"];
let comparisons = 0;
for (const [focus, series] of Object.entries(doc.samples))
  for (const [size, row] of Object.entries(series))
    for (const slots of [1, 4, 16])
      for (const cache of ["warm", "reset", "full"])
        for (const fee of [0, 128, 512, 2048]) {
          const c = row.counts,
            n = c.n,
            h = 16 + fee;
          const oldCase = old.samples.four[focus][size][slots];
          const current = model(doc, focus, size, slots, fee, cache);
          assert.equal(n, 12 * size);
          assert.equal(c.target, oldCase.counts.target);
          let previous = new Set(),
            edge = 0,
            updates = 0,
            publicCost = 0;
          for (const [i, panel] of doc.panels.entries()) {
            const occupied = new Set();
            for (let j = 0; j < 16; j++)
              if (row.zones[i] & (1 << j)) occupied.add(j % slots);
            for (const s of occupied) {
              const use =
                cache !== "full" &&
                (cache !== "reset" || i % 4 !== 0) &&
                previous.has(s) &&
                panel.patch < panel.full;
              if (use) updates++;
              edge += h + (use ? panel.patch : panel.full);
            }
            previous = occupied;
            publicCost += size * (h + panel.full);
          }
          assert.equal(updates, current.updates);
          const expected = {};
          for (const k of ["delegate", "atlas", "union"]) {
            const [a, b, e, f] = oldCase.cost[k];
            expected[k] = [
              a * h + b,
              e ? e * h + f : null,
              k === "atlas" ? null : 16 * n,
            ];
          }
          const compact = (h + 43) * n + c.win_bytes,
            saved = h * n + c.win_bytes;
          Object.assign(expected, {
            compact: [compact, compact, 16 * n],
            saved: [saved, saved, 16 * n],
            public: [edge, publicCost, null],
            relay: [edge, compact, 16 * n],
            age: [edge, n * (h + 41) + c.age_bytes, 16 * n],
          });
          for (const [key, v] of Object.entries(row.body))
            expected[key] = [edge, v.query + v.reply + n * h, v.unique];
          assert.deepEqual(
            Object.keys(expected).sort(),
            Object.keys(current.chain).sort(),
          );
          const cells = [];
          for (const [k] of methods) {
            const [o, v, m] = expected[k],
              actual = current.chain[k];
            assert.equal(actual.o, o);
            assert.equal(actual.v, v === null ? null : v / n);
            assert.equal(actual.exposure, m);
            cells.push([
              digits(o / 1024),
              v === null ? "—" : decimal(v / n),
              m === null ? "—" : ((100 * m) / (n * 16)).toFixed(2) + "%",
            ]);
            comparisons++;
          }
          const method = methods[fixtures.length % methods.length][0],
            base = bases[fixtures.length % bases.length];
          const [o, v, m] = expected[method],
            origin = digits(expected[base][0]) + " → " + digits(o) + " B";
          const device =
            v === null
              ? "기기 전달 제외"
              : decimal(expected[base][1] / n) + " → " + decimal(v / n) + " B";
          const percent =
            m === null ? "조회 없음" : ((100 * m) / (n * 16)).toFixed(2) + "%";
          fixtures.push({
            controls: { focus, size, slots, cache, fee, method, base },
            fields: [origin, device, percent],
            cells,
          });
        }
assert.equal(comparisons, 7488);
assert.equal(fixtures.length, 576);
console.log("PASS 7488 paths across 576 settings");
async function run() {
  if (process.argv.includes("--data-only")) return;
  const browser = await require("playwright").chromium.launch();
  try {
    for (const width of [320, 390, 768, 1080, 1360]) {
      const page = await browser.newPage({
        offline: true,
        locale: "ko-KR",
        viewport: { width, height: 920 },
        isMobile: width < 600,
        hasTouch: width < 600,
      });
      const errors = [],
        requests = [];
      page.on("pageerror", (e) => errors.push(e.message));
      page.on("request", (r) => requests.push(r.url()));
      page.setDefaultTimeout(5000);
      await page.goto(url);
      assert.equal(await page.textContent("#origRatio"), "1/180.66");
      assert.equal(await page.textContent("#device"), "573.39 → 572.08 B");
      assert.match(await page.textContent("#loss"), /833/);
      await page.selectOption("#enroll", "0");
      assert.match(await page.textContent("#example"), /^A/);
      await page.selectOption("#enroll", "6");
      assert.match(await page.textContent("#example"), /보류/);
      await page.click('[data-key="8"]');
      assert.equal(await page.textContent("#percent"), "0.04%");
      await page.selectOption("#focus", "cheap");
      assert.equal(await page.textContent("#percent"), "64.51%");
      await page.click("#reset");
      assert.match(await page.textContent("#example"), /^C/);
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
              fields: ["origin", "device", "percent"].map(
                (k) => document.getElementById(k).textContent,
              ),
              cells: Array.from(document.querySelectorAll("tbody tr"), (r) =>
                Array.from(r.querySelectorAll("td"), (el) => el.textContent),
              ),
            };
          }),
        fixtures.map((f) => f.controls),
      );
      for (const [i, r] of result.entries()) {
        const f = fixtures[i];
        assert.ok(r.fits, width + " " + JSON.stringify(f.controls));
        assert.deepEqual(r.fields, f.fields);
        assert.deepEqual(r.cells, f.cells);
      }
      assert.deepEqual(requests, [url]);
      assert.deepEqual(errors, []);
      await page.close();
    }
    console.log(
      "PASS 2880 configurations across five widths, no external requests",
    );
  } finally {
    await browser.close();
  }
}
run().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
