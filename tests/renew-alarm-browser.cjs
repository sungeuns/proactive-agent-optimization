"use strict";
// Compare every displayed case to the timer callbacks, MCP text, carts and screen traces.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const { inflateSync } = require("node:zlib");
const root = path.resolve(__dirname, "..");
const html = path.join(root, "docs/renew-alarm.ko.html");
const raw = fs.readFileSync(html, "utf8");
const embedded = JSON.parse(
  raw.match(
    /<script type="application\/json" id="records">([\s\S]*?)<\/script>/,
  )[1],
);
const docs = JSON.parse(
  fs.readFileSync(path.join(root, "results/measured/catch-renew-alarm.json")),
);
const modes = ["html", "date", "probe", "markup", "packet"];
const fmt = (n) => n.toLocaleString("ko-KR");
function verify(doc) {
  const events = Object.fromEntries(
    doc.timer.events.map(([, e]) => [e.kind, e]),
  );
  const {
    book,
    resumed,
    ready,
    wake,
    first,
    last,
    reopen,
    run,
    audit,
    shutdown,
  } = events;
  assert.equal(wake.due, doc.t);
  assert.deepEqual(resumed.before, ["ow-keep", "ow-stop"]);
  assert.deepEqual(resumed.pending, [wake.id]);
  assert.equal(wake.id, "ow-keep");
  assert.equal(new Set([book.pid, run.pid, audit.pid]).size, 3);
  assert.deepEqual([book.fired, run.fired, audit.fired], [0, 1, 0]);
  assert.deepEqual(audit.events, []);
  const remaining = new Set();
  for (const [job, action] of [...book.events, ...run.events]) {
    if (action === "added") remaining.add(job);
    if (action === "removed") assert(remaining.delete(job));
    if (action === "started") assert.equal(job, wake.id);
  }
  assert.equal(remaining.size, 0);
  assert.equal(shutdown.sqlite, true);
  assert.deepEqual([ready.resources, ready.tools], [1, 0]);
  assert.equal(first.text, doc.packet);
  assert.equal(last.text, doc.packet2);
  const target = new Set();
  for (const [name, reply] of [
    ["first", first],
    ["last", last],
    ["reopen", reopen],
  ]) {
    const [start, end, rows] = JSON.parse(reply.text);
    assert.deepEqual([start, end], [doc[name].start, doc[name].end]);
    assert(end <= reply.start && reply.start <= reply.at);
    const units = JSON.parse(doc[name].raw);
    assert.equal(rows.length, 8);
    for (const [sku, regular, price, from, to, previous] of rows) {
      const item = units.find((u) => u.sku === sku);
      assert.equal(price, Number(item.prices.price));
      assert.equal(regular, Number(item.prices.regular_price));
      if (previous !== undefined) {
        assert.equal(previous, regular);
        assert(from <= to && to < start && price < previous);
        target.add(sku);
      }
    }
  }
  const targets = [...target].sort();
  assert.equal(targets.length, 4);
  assert.deepEqual(
    targets,
    [
      ...new Set(
        [...doc.early_bills, ...doc.late_bills]
          .filter((x) => !x.on_sale)
          .map((x) => x.sku),
      ),
    ].sort(),
  );
  const frames = JSON.parse(inflateSync(Buffer.from(doc.frames, "base64")));
  const unknown = [],
    rows = [];
  let fees = null;
  const scores = modes.map((method, i) => {
    const counts = [0, 0, 0, 0];
    for (const bill of doc.oracle) {
      const sku = bill.sku;
      const frame = frames[sku][method];
      const packet = method === "packet";
      const chosen = doc.selected[method].includes(sku);
      assert.equal(frame.wrong, 0);
      if (!chosen) {
        assert.equal(frame.first, null);
        assert.equal(frame.sends.length, 0);
        continue;
      }
      const decision = (packet ? doc.armed : doc.common)[sku];
      if (frame.unknown) {
        assert(frame.trace.some(([, kind]) => kind === "unknown"));
        counts[3]++;
        unknown.push([i, sku, frame.unknown]);
        continue;
      }
      if (decision.status !== "matched") {
        assert.equal(doc.case, "fare");
        assert.equal(sku, "WX-101");
        assert.equal(frame.first, null);
        assert.equal(frame.sends.length, 0);
        counts[2]++;
        if (packet) {
          const original = doc.bills.find((x) => x.sku === sku);
          assert.notEqual(original.total, bill.total);
          fees = [original.fee, bill.fee, original.total, bill.total];
          rows.push([sku, null, null, null, null, "보류"]);
        }
        continue;
      }
      assert.equal(frame.runs, 1);
      assert.equal(frame.sends.length, 1);
      assert.deepEqual(
        frame.trace.map((s) => s[1]),
        ["blank", "exact", "blank"],
      );
      assert.equal(frame.ms, frame.last - frame.first);
      assert.equal(decision.total, bill.total);
      assert.equal(bill.unit + bill.fee, bill.total);
      const [begin, , end] = frame.sends[0];
      assert(
        doc.armed_ms <= begin &&
          begin < decision.start_before_ms &&
          end <= bill.start,
      );
      const offset = frame.first - doc.t,
        clear = frame.clear - doc.t;
      assert(
        offset >= 0 &&
          offset < 1000 &&
          frame.ms >= 3000 &&
          frame.last <= frame.clear &&
          clear <= 5000,
      );
      counts[target.has(sku) ? 0 : 1]++;
      if (packet) {
        assert.deepEqual(doc.receipts[sku], {
          first_ms: frame.first,
          last_ms: frame.last,
          clear_ms: frame.clear,
          total: bill.total,
        });
        rows.push([sku, offset, frame.ms, clear, bill.total, "유효"]);
      }
    }
    return counts;
  });
  assert.equal(scores[4][0], doc.completed.confirmed);
  const valid = rows.filter((x) => x[5] === "유효");
  const starts = valid.map((x) => x[1]);
  const latest = (xs) => Math.max(...xs.map((x) => x.end));
  const point = (e) => [e, e];
  const spans = [
    point(wake.at),
    [first.start, first.at],
    [Math.min(...doc.bills.map((b) => b.start)), latest(doc.bills)],
    [last.start, last.at],
    point(doc.armed_ms),
  ].map((pair) => pair.map((t) => t - doc.t));
  spans.push([Math.min(...starts), Math.max(...starts)]);
  const history = [
    book.at,
    resumed.at,
    ready.at,
    wake.at,
    doc.first.start,
    first.at,
    latest(doc.bills),
    last.at,
    doc.armed_ms,
    latest(doc.oracle),
    Math.max(...valid.map((x) => x[3])) + doc.t,
    doc.completed_ms,
    reopen.at,
    run.events.find((r) => r[1] === "finished")[3],
    audit.at,
  ].map((t) => t - doc.t);
  return {
    key: doc.case,
    targets,
    rows,
    fees,
    scores,
    unknown,
    jobs: [
      resumed.before.length,
      resumed.before.length - resumed.pending.length,
      run.fired,
      remaining.size,
    ],
    spans,
    history,
  };
}

async function test() {
  assert.deepEqual(
    docs.map((d) => d.case),
    ["A", "B", "fare"],
  );
  const expected = docs.map(verify);
  assert.deepEqual(embedded, expected);
  if (process.argv.includes("--data-only")) return;
  const { chromium } = require("playwright");
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({ offline: true, locale: "ko-KR" });
    const url = pathToFileURL(html).href;
    const errors = [],
      requests = [];
    page.on("pageerror", (e) => errors.push(e.message));
    page.on("request", (r) => requests.push(r.url()));
    page.setDefaultTimeout(4000);
    await page.goto(url);
    const id = (k) => page.locator("#" + k);
    assert.equal(await id("A").getAttribute("aria-pressed"), "true");
    await id("B").focus();
    await page.keyboard.press("Enter");
    assert.equal(await id("B").getAttribute("aria-pressed"), "true");
    await page.locator("summary").first().click();
    await page.locator("summary").last().click();
    for (const width of [1220, 870, 390, 320]) {
      await page.setViewportSize({ width, height: 900 });
      for (const doc of expected) {
        await id(doc.key).click();
        assert.equal(await id(doc.key).getAttribute("aria-pressed"), "true");
        const n = doc.scores[4][0];
        const measured = n + " / 4건";
        assert.equal(await id("hits").innerText(), measured);
        assert.deepEqual(
          await id("jobs").locator("b").allTextContents(),
          doc.jobs.map(String),
        );
        assert.deepEqual(
          await id("history").locator("dd").allTextContents(),
          doc.history.map((v) => fmt(v) + " ms"),
        );
        assert.deepEqual(
          await id("timeline").locator("b").allTextContents(),
          doc.spans.map(([a, b]) => (a === b ? String(a) : a + "–" + b)),
        );
        assert.deepEqual(
          await id("modes").locator("td").allTextContents(),
          doc.scores.flat().map(String),
        );
        assert.deepEqual(
          await id("screens").locator("td").allTextContents(),
          doc.rows.flatMap(([, a, b, c, , result]) =>
            [a, b, c].map((x) => (x == null ? "—" : fmt(x))).concat(result),
          ),
        );
        assert.equal(
          await id("alert").isVisible(),
          Boolean(doc.fees || doc.unknown.length),
        );
        const note = await id("alert").innerText();
        if (doc.unknown.length)
          assert(note.includes("WX-108") && note.includes("판독 불가"));
        if (doc.fees)
          for (const value of doc.fees)
            assert(note.includes(fmt(value) + "원"));
        const valid = doc.rows.filter((r) => r[5] === "유효");
        const limit = 999 - Math.max(...valid.map((r) => r[1]));
        for (const delay of [0, limit, limit + 1, 1500]) {
          await id("delay").fill(String(delay));
          const count = valid.filter(
            ([, start, , clear]) =>
              start + delay < 1000 && clear + delay <= 5000,
          ).length;
          assert.equal(
            await id("projected").innerText(),
            "가정상 시간 기준 충족 " + count + " / " + n + "건",
          );
          assert.equal(await id("hits").innerText(), measured);
        }
        await id("reset").click();
        assert.equal(await id("delay").inputValue(), "0");
        await id("delay").focus();
        await page.keyboard.press("ArrowRight");
        assert.equal(await id("delay").inputValue(), "1");
        assert(
          await page.evaluate(
            () => document.documentElement.scrollWidth <= innerWidth,
          ),
        );
        assert(
          await page.evaluate(() =>
            Array.from(
              document.querySelectorAll("article,section,table,button"),
            ).every((el) => el.scrollWidth <= el.clientWidth + 1),
          ),
        );
      }
    }
    assert.deepEqual(errors, []);
    assert.deepEqual(requests, [url]);
  } finally {
    await browser.close();
  }
}
test()
  .then(() => console.log("OfferWatch alarm replay OK"))
  .catch((e) => {
    console.error(e);
    process.exitCode = 1;
  });
