"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const url = require("node:url");
const m = require("../docs/lantern-rescue.js");
const root = path.join(__dirname, "..");
const doc = JSON.parse(
  fs.readFileSync(
    path.join(root, "results/measured/lantern-rescue.json"),
    "utf8",
  ),
);
const paths = m.paths.slice(0, -1);
test("the shop, enrollment and local dispatches independently reconstruct each CSV value", () => {
  const rows = m.parse(m.sample);
  assert.equal(rows.length, 14);
  for (const [i, s] of doc.rows.entries()) {
    const first = (f) => s.rounds.findIndex(f) + 1;
    const r = rows[i];
    assert.equal(
      first((t) => t.probe),
      r.open,
    );
    assert.equal(
      first((t) => t.edit?.limit === 2),
      r.close,
    );
    assert.equal(
      first((t) => t.tick.direct),
      r.live,
    );
    assert.equal(
      first((t) => t.tick.replay),
      r.retry,
    );
    assert.equal(
      first((t) => !t.tick.permitted),
      r.stop,
    );
    assert.equal(
      r.hint ? s.origin + (r.hint - 1) * 6000 + 1200 : null,
      s.plan.at,
    );
  }
});
test("measured wake times, HTTP counts and screen samples agree for every format and method", () => {
  const s = m.audit(m.sample);
  assert.deepEqual([s.n, s.rows], [12, 14]);
  for (const [i, row] of doc.rows.entries()) {
    for (const p of paths)
      for (const fmt of ["html", "json"]) {
        const k = fmt + "_" + p,
          r = s.records[i][p];
        const wake = [],
          active = [];
        let n = row.baseline[k].reads.length;
        row.rounds.forEach((t, j) => {
          const arm = t.arms[k];
          if (arm.reads.length) wake.push(j + 1);
          n += arm.reads.length + (arm.cart ? 2 : 0);
          if (t.lanes?.[k]?.ms >= 500) active.push(j + 1);
        });
        assert.deepEqual(wake, r.checks);
        assert.deepEqual(active, r.hit ? [r.hit] : []);
        assert.equal(n, r.http);
      }
  }
  assert.deepEqual(
    [s.results.both.gain, s.results.both.loss],
    [[5, 6, 11], [8]],
  );
});
test("post hoc changes count unannounced offers, late, coincident and revoked dispatches", () => {
  const totals = [1, 2, 3, 4].map((c) => {
    const r = m.audit(m.sample, c).results;
    return [r.retry.hits, r.both.hits, r.both.http];
  });
  assert.deepEqual(totals, [
    [7, 9, 56],
    [9, 10, 59],
    [7, 9, 55],
    [7, 9, 55],
  ]);
  const h = m.sample.split("\n")[0];
  const s = m.audit(
    [h, "2,3,2,2,2,2", "0,0,2,3,4,0", "1,3,2,3,2,0", "7,11,8,2,8,0"].join("\n"),
    3,
  );
  assert.deepEqual(
    s.records.map((r) => r.both.checks),
    [[], [2, 3, 4], [2], [2, 8]],
  );
  assert.equal(s.n, 2);
  assert.equal(s.results.both.hits, 2);
});
test("bounded-error policy preserves all fixed hits under its timing assumption", () => {
  for (let c = 1; c < 10; c++)
    for (let d = 0; d <= 3; d++)
      for (let h = 1; h < 10; h++) {
        for (let t = Math.max(1, h - d); t <= h + d; t++)
          for (let w = 1; w <= 12; w++) {
            const q = m.guard(h, c, d);
            if (t <= c && c < t + w) assert(t <= q && q < t + w);
          }
      }
  assert.equal(m.guard(2, 3, 1), 3);
  assert.equal(m.guard(1, 3, 1), 2);
});
test("fit uses only previous rows with an incremental opportunity", () => {
  const h = m.sample.split("\n")[0];
  const prefix = [
    h,
    "1,9,0,1,0,0",
    "6,8,0,0,0,0",
    "6,8,0,0,0,6",
    "7,8,7,0,0,0",
    "1,5,2,0,3,0",
  ];
  for (const next of ["1,2,0,0,0,0", "8,9,9,0,0,0"]) {
    const s = m.audit([...prefix, next, next, next, next].join("\n"), 3, 1, 5);
    assert.equal(s.c, 7);
    assert.equal(s.n, 4);
    assert.equal(s.results.retry.hits, 0);
  }
  assert.equal(
    m.audit([h, "2,3,0,0,2,0", "2,4,0,0,0,0"].join("\n"), 9, 0, 1).c,
    9,
  );
});
test("numerical inputs only, short CSV, no partial or silently dropped rows", () => {
  for (const bad of [
    "",
    "open",
    m.sample + "\n\n",
    m.sample.replace(",2,0", ",1,0"),
    m.sample + "\n0,1,0,0,0,0",
    m.sample + "\n1,3,1,00,1,0",
    m.sample + "\n0,0,86401,0,0,0",
    m.sample + "\n1,2,3,4,0",
    m.sample + "\n1,2,0,0,0,=1",
    "x".repeat(500001),
  ])
    assert.throws(() => m.audit(bad));
  for (const [fixed, error, train] of [
    [0, 1, 0],
    [1.1, 0, 1],
    [3, -1, 1],
    [1, 0, 14],
    [3, 0, NaN],
  ])
    assert.throws(() => m.audit(m.sample, fixed, error, train));
  assert.deepEqual(
    m.audit("\uFEFF" + m.sample.replaceAll("\n", "\r\n") + "\r\n"),
    m.audit(m.sample),
  );
  const bulk = [
    m.sample.split("\n")[0],
    ...Array(10000).fill("1,86400,3,0,0,0"),
  ].join("\n");
  assert.equal(m.audit(bulk, 2, 1, 8000).results.retry.hits, 2000);
  assert.throws(() => m.audit(bulk + "\n0,0,0,0,0,0"));
});
const pre = require("../docs/lantern-rescue-merchant.js");
const sourceFiles = ["current", "unlimited-change", "unlimited-approval"].map(
  (k) =>
    fs.readFileSync(
      path.join(root, "examples/lantern/rescue-" + k + ".csv"),
      "utf8",
    ),
);
const now = pre.instant("2026-12-28T10:00:00Z");
test("browser preview matches the approved snippets and holds ambiguous imports", () => {
  assert.deepEqual(
    sourceFiles.map((s) => s.trimEnd()),
    pre.sample,
  );
  const x = pre.check(sourceFiles, now);
  assert.equal(
    x.html,
    "<p>다시 확인할 시각 1798455605000밀리초 (Unix) · 할인 미확정</p>",
  );
  assert.equal(x.json, '<pre>{"revisit_ms":1798455605000}</pre>');
  assert.equal(x.supported, true);
  assert.equal(
    pre.check(
      sourceFiles.map((s) => s.replace("unlimited", "3")),
      now,
    ).supported,
    false,
  );
  for (const v of [
    "2",
    "0",
    "null",
    "001",
    "",
    "1",
    "none",
    "9223372036854775808",
  ])
    assert.throws(() =>
      pre.check(
        sourceFiles.map((s) => s.replace("unlimited", v)),
        now,
      ),
    );
  assert.throws(() => pre.check(sourceFiles, x.start));
  assert.throws(() =>
    pre.check(
      sourceFiles.map((s) => s.replace("yes", "no")),
      now,
    ),
  );
  for (let i = 0; i < 3; i++) {
    for (const f of [
      (s) => s.replace("719", "720"),
      (s) => s + "\n",
      (s) => s.replace("tea-demo", "other"),
      (s) => s.replace("2026", "2027"),
      (s) => s + "x".repeat(4096),
      (s) => s.replace("ID", "secret"),
    ]) {
      const docs = sourceFiles.slice();
      docs[i] = f(docs[i]);
      assert.throws(() => pre.check(docs, now));
    }
  }
});
test("require a real date and a known UTC offset", () => {
  for (const t of [
    "2026-02-29T12:00:00Z",
    "2024-04-31T12:00:00Z",
    "2026-01-01T24:00:00Z",
    "2026-02-01T00:00:00-00:00",
    "2026-01-01T10:00:00+14:01",
    "2026-01-01T17:00:00",
  ])
    assert.throws(() => pre.instant(t));
  assert.equal(
    pre.instant("2024-02-29T16:30:01+14:00"),
    pre.instant("2024-02-29T02:30:01Z"),
  );
});
test("recovery calculator agrees with every month's conditional transmission counts", () => {
  const archive = JSON.parse(
    fs.readFileSync(path.join(root, "results/lantern-rescue-ack.json"), "utf8"),
  );
  for (const p of [0, 0.1, 0.5, 1])
    for (const pshare of [0, 0.03, 1])
      for (const w of [0, 0.3, 1]) {
        let count = 0,
          hit = 0;
        for (const part of Object.values(archive.parts)) {
          for (const [k, fraction] of [
            ["shared", pshare],
            ["two", 1 - pshare],
          ]) {
            const r = part[k];
            hit += fraction * r.first;
            for (let i = 0; i < 3; i++)
              count += fraction * p ** i * (r["t" + i] + r["r" + i] * w);
          }
        }
        const cost = count - 89689 + hit - 41502;
        const value = m.recovery(100 * p, w, 100 * pshare);
        assert(Math.abs(value.work - cost) < 1e-6);
        assert(Math.abs(value.gain - (hit - 41502)) < 1e-6);
        assert(
          Math.abs(value.total - (16811545 + 4088571) / (16811545 + cost)) <
            1e-6,
        );
      }
  for (const bad of [-1, 101, NaN, Infinity, null])
    assert.throws(() => m.recovery(bad, 1, 0));
});
if (process.env.LANTERN_RESCUE_BROWSER === "1")
  test("offline browser, matched and held-out results, CSV errors, widths and reset", async () => {
    const { chromium } = require("playwright");
    const browser = await chromium.launch();
    try {
      const page = await browser.newPage({
        offline: true,
        serviceWorkers: "block",
        locale: "ko-KR",
        hasTouch: true,
      });
      let requests = [],
        errors = [];
      page.on("request", (r) => requests.push(r.url()));
      page.on("pageerror", (e) => errors.push(e.message));
      page.on("console", (v) => {
        if (v.type() === "error") errors.push(v.text());
      });
      for (const file of process.env.RESCUE_SINGLE
        ? ["artifacts/OfferWatch-Rescue.ko.html"]
        : ["docs/lantern-rescue.ko.html"]) {
        const href = url.pathToFileURL(path.join(root, file)).href;
        await page.goto(href);
        assert.deepEqual(
          requests,
          file.startsWith("docs")
            ? [
                href,
                href.replace(".ko.html", ".js"),
                href.replace(".ko.html", "-merchant.js"),
              ]
            : [href],
        );
        assert.equal(await page.inputValue("#records"), m.sample);
        assert.equal(
          await page.textContent("#line-json"),
          pre.check(sourceFiles, now).json,
        );
        assert.equal(await page.isEditable("#state"), false);
        await page.tap("#use-local");
        assert.equal(await page.inputValue("#change"), "");
        assert.equal(await page.isVisible("#advice"), false);
        const ids = ["#state", "#change", "#approval"];
        for (const [i, k] of ids.entries())
          await page.fill(k, sourceFiles[i].replaceAll("2026", "2090"));
        await page.tap("#inspect");
        assert.equal(await page.isVisible("#advice"), true);
        assert(!(await page.textContent("#advice")).includes("tea-demo"));
        await page.fill("#approval", "invalid");
        assert.equal(await page.textContent("#line-json"), "");
        await page.tap("#inspect");
        assert.equal(await page.isVisible("#advice"), false);
        await page.tap("#use-example");
        assert.equal(await page.textContent("#ratio"), "36.15배");
        await page.fill("#ack-weight", "0");
        assert.equal(await page.textContent("#ratio"), "215.08배");
        await page.fill("#correlated", "100");
        assert.equal(await page.textContent("#net"), "-4,504건");
        await page.fill("#ack-loss", "101");
        assert.equal(await page.isVisible("#expense"), false);
        await page.tap("#restore-model");
        assert.equal(await page.textContent("#full-ratio"), "1.23배");
        for (const width of [
          320, 360, 390, 540, 541, 810, 850, 851, 1024, 1300,
        ]) {
          await page.setViewportSize({ width, height: 900 });
          await page.tap("#reset");
          assert.equal(await page.textContent("#delta"), "+2건");
          if (process.env.RESCUE_SINGLE && [390, 1300].includes(width))
            await page.screenshot({
              path: "/tmp/ow-rescue-154-" + width + ".png",
              fullPage: true,
            });
          await page.tap("#earlier");
          assert.equal(await page.textContent("#delta"), "+1건");
          await page.fill("#train", "6");
          assert.equal(
            await page.textContent("#both-hits"),
            String(m.audit(m.sample, 2, 1, 6).results.both.hits),
          );
          await page.tap("#clear");
          assert.equal(await page.isVisible("#report"), false);
          await page.fill("#records", "<img src=x>");
          assert.equal(await page.isVisible("#error"), true);
          await page.tap("#reset");
          const ok = await page.evaluate(() => {
            for (const d of document.querySelectorAll("details")) d.open = true;
            return document.documentElement.scrollWidth <= innerWidth;
          });
          assert(ok, "overflow at " + width);
        }
        assert.deepEqual(errors, []);
      }
    } finally {
      await browser.close();
    }
  });
