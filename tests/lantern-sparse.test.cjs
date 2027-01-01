"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs"),
  path = require("node:path"),
  url = require("node:url");
const root = path.join(__dirname, "..");
const m = require("../docs/lantern-sparse.js");
const read = (name) => fs.readFileSync(path.join(root, name), "utf8");
const parse = (name) =>
  JSON.parse(read("results/measured/lantern-sparse" + name + ".json"));
const data = JSON.parse(
  read("docs/lantern-sparse-data.js").split(" = ")[1].trim().slice(0, -1),
);
test("136 network comparisons and winners require all price drops at the first tick", () => {
  const raw = parse("-wire").summary;
  assert.equal(Object.keys(m.scenarios).length, 17);
  for (const name of Object.keys(m.scenarios)) {
    const items = data.network[name];
    for (const mode of Object.keys(m.methods)) {
      const r = raw[name][mode];
      for (const [k, v] of Object.entries(items[mode])) assert.equal(v, r[k]);
      assert.equal(r.origin_bytes + r.edge_bytes, r.both_bytes);
    }
    const candidates = Object.values(raw[name]).filter(
      (r) => !r.missed && !r.late && !r.mismatch,
    );
    const key = m.pick(items);
    if (candidates.length === 0) assert.equal(key, null);
    else
      assert.equal(
        items[key].both_bytes,
        Math.min(...candidates.map((r) => r.both_bytes)),
      );
  }
  assert.equal(m.pick(data.network.mass), "ids");
  assert.equal(m.pick(data.network.gap_short), null);
  assert.equal(m.pick(data.network.omitted_short), "saved");
});
test("140 WooCommerce decisions match receipts, cart reads, and visible durations", () => {
  const doc = parse("");
  assert.equal(doc.rows.length, 14);
  for (const [i, r] of doc.rows.entries()) {
    assert.equal(r.kind, Object.keys(m.reasons)[i]);
    for (const name of Object.keys(m.labels))
      for (const fmt of ["html", "json"]) {
        const k = fmt + "_" + name;
        const http = r.rounds.reduce(
          (a, t) => a + t.arms[k].reads.length + (t.arms[k].cart ? 2 : 0),
          r.baseline[k].reads.length,
        );
        const shown = r.rounds.some((t) => t.lanes?.[k].ms >= 500);
        const contacts = name === "page" ? 0 : r.kind === "revoked" ? 2 : 3;
        assert.deepEqual(data.carts[r.kind][name], { shown, http, contacts });
      }
  }
});
test("seller preflight matches local fixture, covers out-of-order and withheld changes", () => {
  const [a, b] = data.sample;
  for (const [k, body] of [
    ["before", a],
    ["after", b],
  ])
    assert.equal(body, read("examples/lantern/sparse-" + k + ".csv").trimEnd());
  const x = m.compare(...data.sample);
  assert.deepEqual(x.repair, ["tea"]);
  assert.equal(x.was, false);
  assert.equal(x.now, true);
  assert.equal(
    x.json,
    '{"store":"demo","epoch":"one","head":2,"at":1798400000000,"tail":[[1,"lamp"],[2,"tea"]]}',
  );
  assert.equal(
    x.html,
    "<p>매장 demo · 기간 one · 순번 2 · 확인 1798400000000ms</p>\n<ul><li>1번 변경 lamp</li><li>2번 변경 tea</li></ul>",
  );
  const other = m.compare(a, b, "lamp", "soap", "2");
  assert.equal(x.html, other.html);
  assert.equal(other.now, false);
  assert.equal(m.compare(a, b, "tea,lamp", "soap", "1").now, true);
  assert.deepEqual(m.compare(a, b, "", "soap", "2").repair, ["lamp", "tea"]);
  assert.equal(m.compare(a, a, "", "tea", "2").now, false);
  assert.equal(m.compare(a, a, "lamp,lamp", "tea", "2").now, false);
});
test("bad rows, missing products and unknown aliases stop the whole preflight", () => {
  const [a, b] = data.sample;
  for (const s of [
    "",
    b + "\n\n",
    b.replace("all", "0"),
    b.replace("lamp", "tea"),
    b.replace("soap", "shot"),
    b.replace("5000", "-4"),
    b.replace("tea", "<img>"),
    b.replace("all", "001"),
    b.replace("5000", "5e3"),
    b.split("\n").slice(0, 3).join("\n"),
  ])
    assert.throws(() => m.compare(a, s, "", "tea", "2"));
  for (const k of ["00", "0", "0.1", "65", "1e1", true, 5])
    assert.throws(() => m.compare(a, b, "tea", "tea", k));
  for (const k of ["notapproved", "tea,", "lamp,,tea", "<script>"])
    assert.throws(() => m.compare(a, b, k, "tea", "2"));
});
if (process.env.LANTERN_SPARSE_BROWSER === "1")
  test("offline interactive comparisons, preflight and resizing", async () => {
    const { chromium } = require("playwright");
    const browser = await chromium.launch();
    try {
      const page = await browser.newPage({
        offline: true,
        serviceWorkers: "block",
        hasTouch: true,
        locale: "ko-KR",
      });
      const requests = [],
        errors = [];
      page.on("request", (r) => requests.push(r.url()));
      page.on("pageerror", (e) => errors.push(e.message));
      page.on("console", (e) => {
        if (e.type() === "error") errors.push(e.text());
      });
      const single = Boolean(process.env.SPARSE_SINGLE);
      const file = url.pathToFileURL(
        path.join(
          root,
          single
            ? "artifacts/OfferWatch-Sparse.ko.html"
            : "docs/lantern-sparse.ko.html",
        ),
      ).href;
      await page.goto(file);
      assert.deepEqual(
        requests.sort(),
        (single
          ? [file]
          : [
              file,
              file.replace(".ko.html", ".js"),
              file.replace(".ko.html", "-data.js"),
            ]
        ).sort(),
      );
      assert.deepEqual(await page.locator(".num").allTextContents(), [
        "171.71배",
        "0.70배",
        "1.38배",
      ]);
      for (const name of Object.keys(m.scenarios)) {
        await page.selectOption("#case", name);
        const best = m.pick(data.network[name]);
        const text = await page.textContent("#decision");
        assert.ok(text.includes(best ? m.methods[best] : "없습니다"));
      }
      for (const name of Object.keys(m.reasons)) {
        await page.selectOption("#event", name);
        assert.equal(await page.textContent("#explain"), m.reasons[name][1]);
      }
      await page.selectOption("#event", "partial");
      await page.selectOption("#case", "mass");
      assert.equal(
        await page.textContent("#html"),
        m.compare(...data.sample).html,
      );
      await page.fill("#watch", "soap");
      assert.ok(await page.isHidden("#checked"));
      await page.tap("#run");
      assert.equal(
        await page.textContent("#json"),
        m.compare(...data.sample).json,
      );
      await page.fill("#after", "<img src=x>");
      await page.tap("#run");
      assert.ok(await page.isVisible("#error"));
      assert.equal(await page.textContent("#html"), "");
      await page.tap("#clear");
      assert.equal(await page.inputValue("#before"), "");
      await page.tap("#restore");
      for (const width of [
        320, 360, 390, 540, 610, 611, 820, 860, 861, 1024, 1300,
      ]) {
        await page.setViewportSize({ width, height: 960 });
        await page.evaluate(() => {
          document.querySelector("details").open = true;
          window.scrollTo(0, 0);
        });
        if (single && [390, 1300].includes(width))
          await page.screenshot({
            path: "/tmp/ow-sparse-156-" + width + ".png",
            fullPage: true,
          });
        assert.ok(
          await page.evaluate(
            () => document.documentElement.scrollWidth <= innerWidth,
          ),
          "width " + width,
        );
      }
      assert.deepEqual(errors, []);
    } finally {
      await browser.close();
    }
  });
