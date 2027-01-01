"use strict";

const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const { execFileSync } = require("node:child_process");
const trail = require("../tools/lantern_latch_pulse_gap_window_overlap.cjs");
const prior = require("../tools/lantern_latch_pulse_gap_window_witness.cjs");
const feed = require("../tools/lantern_latch_pulse_gap_window_witness_feed.js");
const file = path.resolve(
  __dirname,
  "../docs/lantern-latch-pulse-gap-window-priority.ko.html",
);

test("identical three-hour maximum, opposing correct answers after private read", () => {
  const times = [100, 200, 300, 400, 500],
    a = [99, 120, 99, 99, 99],
    b = [99, 120, 99, 101, 99];
  const old = (x) => prior.summarize("BOOK", times, x);
  assert.deepEqual(old(a), old(b));
  const last = (x, cursor, cap, clock) =>
    trail.lastAbove(
      times,
      JSON.parse(trail.publish("T", times, [["BOOK", x]]))[3][0][1],
      cursor,
      cap,
      clock,
    );
  assert.equal(last(a, 100, 100, 500), 200);
  assert.equal(last(a, 300, 100, 500), null);
  assert.equal(last(b, 300, 100, 500), 400);
  assert.equal(last(b, 300, 101, 500), null);
  assert.equal(last(b, 300, 100, 11200), 400);
  assert.equal(last(b, 300, 100, 11201), null);
  assert.throws(() => last(b, 230, 100, 500));
  assert.throws(() => last(a, 300, 100, 499));
  assert.deepEqual(
    JSON.parse(trail.publish("T", times, [["test", [8, 9, 8, 9, 7]]]))[3],
    [
      [
        "test",
        [
          [3, 9],
          [4, 7],
        ],
      ],
    ],
  );
});

test("real browser exporter shares a strict, private-cap independent packet", () => {
  const view = feed.inspect(feed.example());
  const packet = trail.fromReport("Trial", view);
  const { times } = view;
  assert.equal(JSON.parse(packet)[3].length, 3);
  assert.ok(!packet.includes("100000"));
  for (const s of ["", "=BAD", "A ", ".S", "한글", "A".repeat(49)])
    assert.throws(() => trail.fromReport(s, view));
  for (const d of [
    [1, 1],
    [1, 0],
    [22, 21],
    [1, 2.1],
    [1, 1e10],
    [1],
    [...Array(34)].map((_, i) => i + 1),
  ])
    assert.throws(() => trail.publish("Trial", d, [["A", d]]));
  for (const v of [
    [],
    [
      ["a", times],
      ["A", times],
    ],
    [["a", times.slice(1)]],
    [["a", [1, 2, 3, 1e12]]],
    [["A", Array(4)]],
    [["=x", times]],
  ])
    assert.throws(() => trail.publish("S", times, v));
});

test(
  "offline two-return controls, ZIP demonstration, export and validation",
  {
    skip: process.env.LANTERN_FEED_BROWSER !== "1",
    timeout: 60000,
  },
  async () => {
    const b = await require("playwright").chromium.launch();
    try {
      const p = await b.newPage({
        offline: true,
        locale: "ko-KR",
        serviceWorkers: "block",
      });
      const errors = [];
      p.setDefaultTimeout(4500);
      p.on("pageerror", (e) => errors.push(e.message));
      p.on("console", (e) => {
        if (e.type() === "error") errors.push(e.text());
      });
      p.on("request", (r) => {
        if (!r.url().startsWith("file:")) errors.push(r.url());
      });
      const find = (k) => p.locator("#trail" + k);
      const output = () =>
        Promise.all(["Any", "One", "Full"].map((k) => find(k).textContent()));
      await p.goto(pathToFileURL(file).href + "#trail");
      const yes = "검토",
        no = "보류";
      assert.ok(await find("Export").isDisabled());
      await find("Demo").press("Enter");
      assert.deepEqual(await output(), [yes, no, yes]);
      await find("Cursor").selectOption("4");
      assert.deepEqual(await output(), [yes, no, no]);
      await find("Cursor").selectOption("0");
      assert.deepEqual(await output(), [yes, yes, yes]);
      await find("Delay").selectOption("10800");
      assert.deepEqual(await output(), [no, no, no]);
      await find("Series").fill("wrong name");
      assert.ok(await find("Export").isDisabled());
      await find("Series").fill("Seoul");
      const download = async (id, name) => {
        const promise = p.waitForEvent("download");
        await find(id).press("Enter");
        const save = await promise;
        assert.equal(save.suggestedFilename(), name);
        const data = fs.readFileSync(await save.path());
        await save.delete();
        return data;
      };
      const first = await download("Export", "public.json");
      await p.locator("#snapCap").fill("100125");
      await find("Delay").selectOption("1");
      await find("Cursor").selectOption("1");
      assert.deepEqual(await download("Export", "public.json"), first);
      assert.equal(
        first.toString(),
        trail.publish(
          "Seoul",
          [100, 200, 300, 400, 500, 600].map((t) => 1700000000 + t),
          [["BOOK", [99000, 120000, 99000, 101000, 99000, 99000]]],
        ),
      );
      await p.locator("#snapCap").fill("x");
      assert.deepEqual(await output(), ["", "", ""]);
      await p.locator("#snapDemo").click();
      assert.ok(await find("Export").isDisabled());
      const kit = await download("Kit", "OfferWatch-Trail.zip");
      const result = execFileSync(
        "python3",
        [
          "-B",
          "-c",
          "from optional import lantern_latch_pulse_gap_window_overlap_agent as a; import sys; k=sys.stdin.buffer.read(); assert k==a.build();print(len(a.demo(k)['reviews']))",
        ],
        { cwd: path.resolve(__dirname, ".."), input: kit, timeout: 55000 },
      );
      assert.equal(result.toString().trim(), "3");
      for (const width of [320, 375, 540, 690, 970, 1280]) {
        await p.setViewportSize({ width, height: 950 });
        assert.ok(
          await p.evaluate(
            () => document.documentElement.scrollWidth <= innerWidth,
          ),
        );
      }
      await p.locator("#snapFiles").setInputFiles({
        name: "bad.csv",
        buffer: Buffer.from("bad"),
        mimeType: "text/csv",
      });
      assert.ok(await find("Cursor").isDisabled());
      assert.equal(await find("Full").textContent(), "");
      assert.deepEqual(errors, []);
    } finally {
      await b.close();
    }
  },
);
