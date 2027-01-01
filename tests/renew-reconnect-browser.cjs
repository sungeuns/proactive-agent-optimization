"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const { inflateSync } = require("node:zlib");
const { chromium } = require("playwright");
const root = path.resolve(__dirname, "..");
const url = pathToFileURL(path.join(root, "docs/renew-reconnect.ko.html")).href;
const records = JSON.parse(
  fs.readFileSync(
    path.join(root, "results/measured/catch-renew-reconnect.json"),
  ),
);
const digits = (s) => s.match(/\d+/g).map(Number);
const unit = (doc, phase, sku) =>
  Number(JSON.parse(doc[phase].raw).find((r) => r.sku === sku).prices.price);
const price = (value) => value.toLocaleString("ko-KR");
const skus = ["WX-101", "WX-102"];
const methods = ["html", "date", "probe", "markup", "packet"];

function replay(doc) {
  const [early, hold, changed, first] = doc.connection;
  assert.equal(early.phase, "early");
  assert.deepEqual([hold.status, hold.stdout, hold.error], [2, 0, "hold\n"]);
  assert.equal(changed.mode, "old");
  assert.equal(first.mode, "new");
  assert.equal(first.cold, true);
  assert.equal(first.read.text, doc.packet);
  const targets = [
    ...new Set(
      [...doc.early_bills, ...doc.late_bills]
        .filter((bill) => !bill.on_sale)
        .map((bill) => bill.sku),
    ),
  ].sort();
  assert.deepEqual(targets, [...doc.selected.packet].sort());
  assert.equal(targets.length, 4);
  // For the hypothetical replay, a normal price either at the interrupted
  // read itself or recorded as its preceding observation qualifies on return.
  const rows = JSON.parse(changed.read.text)[2];
  const hypothetical = rows
    .filter(
      ([sku, normal, current, , , prior]) =>
        (normal === current || prior === normal) &&
        unit(doc, "first", sku) < normal,
    )
    .map((r) => r[0])
    .sort();
  const missed = targets.filter((n) => !hypothetical.includes(n));
  const extra = hypothetical.filter((n) => !targets.includes(n));
  assert.deepEqual([...missed, ...extra].sort(), skus);
  assert.equal(missed.length, 1);
  const graphs = skus.map((sku) => {
    const values = ["initial", "early", "late", "first"].map((k) =>
      unit(doc, k, sku),
    );
    const [, , now, from, to, prior] = rows.find((r) => r[0] === sku);
    if (prior) {
      assert.deepEqual([from, to], [doc.early.start, doc.early.end]);
    }
    assert.equal(now, values[2]);
    const edited = [values[0], prior ?? now, ...values.slice(2)];
    assert.notEqual(values[1], edited[1]);
    return { sku, values, edited };
  });
  const frames = JSON.parse(inflateSync(Buffer.from(doc.frames, "base64")));
  const scores = {},
    times = [];
  for (const method of methods) {
    const counts = [0, 0, 0, 0];
    for (const bill of doc.oracle) {
      const sku = bill.sku,
        frame = frames[sku][method];
      if (!doc.selected[method].includes(sku)) {
        assert.equal(frame.first, null);
        continue;
      }
      if (frame.unknown) {
        assert.equal(frame.unknown, 1);
        counts[3]++;
      } else if (frame.first === null) {
        assert.equal(doc.common[sku].status, "fare_changed");
        counts[2]++;
      } else {
        assert.equal(frame.wrong, 0);
        assert.equal(frame.runs, 1);
        assert.equal(frame.sends.length, 1);
        assert(
          frame.first - doc.t < 1000 &&
            frame.ms >= 3000 &&
            frame.clear - doc.t <= 5000,
        );
        const actual = (method === "packet" ? doc.armed : doc.common)[sku];
        assert.equal(actual.total, bill.total);
        counts[targets.includes(sku) ? 0 : 1]++;
        if (method === "packet") times.push(frame.first - doc.t);
      }
    }
    scores[method] = counts;
  }
  assert.deepEqual(scores.markup, scores.packet);
  assert.equal(scores.packet[0], doc.completed.confirmed);
  return {
    targets,
    hypothetical,
    graphs,
    missed,
    extra,
    scores,
    clock: [
      first.received - first.begin,
      doc.armed_ms - doc.t,
      Math.min(...times),
      Math.max(...times),
    ],
  };
}

(async () => {
  assert.deepEqual(
    records.map((d) => d.case),
    ["A", "B", "fare"],
  );
  const replayed = records.map(replay);
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({ offline: true, locale: "ko-KR" });
    const errors = [],
      requests = [];
    page.on("pageerror", (e) => errors.push(e.message));
    page.on("request", (req) => requests.push(req.url()));
    page.setDefaultTimeout(4000);
    await page.goto(url);
    const id = (k) => page.locator("#" + k);
    assert.equal(await id("A").getAttribute("aria-pressed"), "true");
    await id("edit").focus();
    await page.keyboard.press("Enter");
    assert.equal(await id("edit").getAttribute("aria-pressed"), "true");
    await id("source").click();
    for (const width of [1200, 390, 320]) {
      await page.setViewportSize({ width, height: 860 });
      for (const [i, doc] of records.entries()) {
        const exp = replayed[i];
        await id(doc.case).click();
        assert.equal(await id(doc.case).getAttribute("aria-pressed"), "true");
        assert.equal(await id("fee").isVisible(), doc.case === "fare");
        assert.equal(
          await id("uncertain").isVisible(),
          Boolean(exp.scores.date[3]),
        );
        if (doc.case === "fare") {
          const a = doc.bills.find((b) => b.sku === "WX-101");
          const b = doc.oracle.find((b) => b.sku === "WX-101");
          const note = await id("fee").textContent();
          for (const n of [a.fee, b.fee, a.total, b.total])
            assert(note.includes(price(n) + "원"));
          assert.deepEqual(doc.restart.check, ["WX-101"]);
        }
        for (const state of ["source", "edit"]) {
          await id(state).click();
          const guess = state === "edit";
          assert.equal(await id(state).getAttribute("aria-pressed"), "true");
          const description = await id("description").textContent();
          if (guess) {
            assert(
              description.includes("가정") &&
                description.indexOf(exp.missed[0]) <
                  description.indexOf(exp.extra[0]),
            );
          }
          const output = await id("outcome").textContent();
          assert(output.startsWith(guess ? "가상" : "복구"));
          assert.deepEqual(
            digits(output),
            (guess ? exp.hypothetical : exp.targets).map((s) =>
              Number(s.slice(3)),
            ),
          );
          for (const row of exp.graphs) {
            const graph = id("sku-" + row.sku.slice(3));
            const text = await graph.locator(".point b").allTextContents();
            assert.deepEqual(
              text,
              (guess ? row.edited : row.values).map(price),
            );
            assert.equal(
              await graph.locator(".point.change").count(),
              Number(guess),
            );
          }
          // Changing the hypothetical panel must never alter measured outcomes.
          const actual = await page.evaluate(() => ({
            scores: [...document.querySelectorAll("#methods tr")].map((row) => [
              row.id,
              [...row.querySelectorAll("td")].map((cell) =>
                Number(cell.textContent),
              ),
            ]),
            verified: [...document.querySelectorAll("#verified li")].map(
              (row) => [
                row.firstElementChild.textContent,
                row.lastElementChild.textContent,
              ],
            ),
            width: document.documentElement.scrollWidth,
            clock: document.getElementById("clock").textContent,
          }));
          assert.deepEqual(
            actual.scores,
            methods.map((m) => ["method-" + m, exp.scores[m]]),
          );
          assert.deepEqual(
            actual.verified,
            exp.targets.map((sku) => [
              sku,
              doc.armed[sku].status === "hold"
                ? "합계 변경 · 보류"
                : price(doc.armed[sku].total) + "원 표시",
            ]),
          );
          assert.deepEqual(digits(actual.clock), exp.clock);
          assert(actual.width <= width, `Horizontal overflow at ${width}px`);
        }
      }
    }
    await page.locator("summary").click();
    assert(await page.locator("details p").first().isVisible());
    assert.deepEqual(errors, []);
    assert.deepEqual(requests, [url]);
    console.log(
      "Reconnect • 3 records × 2 histories × 3 widths, 5 display methods verified offline",
    );
  } finally {
    await browser.close();
  }
})().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
