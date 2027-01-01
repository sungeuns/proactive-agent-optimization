"use strict";
const { createInterface } = require("node:readline");
const assert = require("node:assert/strict");
const { chromium } = require("playwright");
const A = require("../tools/allowance.cjs");
const B = require("../tools/bookmark.cjs");
const send = (x) => process.stdout.write(JSON.stringify(x) + "\n");
const modes = ["unit", "shipping", "high", "table", "rule", "extension"];
// Measure the continuously visible period; break the run at a 100ms frame gap.
function start({ modes, end }) {
  const main = document.querySelector("main");
  main.replaceChildren();
  const lines = {},
    result = { frames: 0, late: 0, visible: {}, writes: [], first: {} };
  for (const k of modes) {
    const box = document.createElement("div"),
      label = document.createElement("span"),
      el = document.createElement("strong");
    label.textContent = k;
    box.append(label, el);
    main.append(box);
    lines[k] = { el, since: null, expected: "" };
    result.visible[k] = 0;
    result.first[k] = null;
  }
  window.record = (entries) => {
    for (const [mode, { sku, total }] of Object.entries(entries)) {
      const line = lines[mode];
      if (!line || line.expected || Date.now() >= end - 100)
        throw Error("unsupported write");
      line.el.textContent = line.expected =
        sku + " · " + total.toLocaleString("ko-KR") + "원";
      result.writes.push({ mode, sku, total });
    }
  };
  function clear() {
    if (Date.now() < end - 100)
      return setTimeout(clear, Math.max(0, end - 100 - Date.now()));
    for (const { el } of Object.values(lines)) el.textContent = "";
  }
  clear();
  window.ended = new Promise((resolve) => {
    let prev = 0;
    function tick() {
      const now = Date.now();
      result.frames++;
      for (const [k, line] of Object.entries(lines)) {
        const { el, expected } = line;
        if (now >= end && el.textContent) result.late++;
        const r = el.getBoundingClientRect(),
          css = getComputedStyle(el);
        if (
          !expected ||
          el.textContent !== expected ||
          document.hidden ||
          now >= end ||
          css.display === "none" ||
          css.visibility !== "visible" ||
          Number(css.opacity) !== 1 ||
          r.width <= 0 ||
          r.height <= 0 ||
          r.x < 0 ||
          r.y < 0 ||
          r.bottom > innerHeight ||
          r.right > innerWidth ||
          document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2) !==
            el
        ) {
          line.since = null;
          continue;
        }
        if (now - prev > 100 || now < prev) line.since = null;
        line.since ??= now;
        result.first[k] ??= now;
        result.visible[k] = Math.max(result.visible[k], now - line.since);
      }
      prev = now;
      if (now >= end) resolve(result);
      else requestAnimationFrame(tick);
    }
    requestAnimationFrame(tick);
  });
}
function parseTable(markup) {
  const doc = new DOMParser().parseFromString(markup, "text/html");
  const names = Array.from(
    doc.querySelectorAll("thead th"),
    (c) => c.textContent,
  );
  return [...doc.querySelectorAll("tbody tr")].map((tr) =>
    Object.fromEntries(
      [...tr.cells].map((c, i) => [
        names[i],
        ["profile", "sku", "check"].includes(names[i])
          ? c.textContent
          : Number(c.textContent),
      ]),
    ),
  );
}
const epoch = () => Math.floor(Date.now() / 1000);
async function main() {
  assert.deepEqual(process.argv.slice(2), ["--lab"]);
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({
      offline: true,
      serviceWorkers: "block",
    });
    await page.route("**/*", (r) => r.abort());
    const errors = [];
    page.on("pageerror", (e) => errors.push(e.message));
    await page.setContent(
      "<!doctype html><meta charset=utf-8><style>body{font:20px system-ui;color:#193e38}div{padding:12px}span{display:inline-block;width:160px}</style><main></main>",
    );
    await page.addScriptTag({ path: require.resolve("../tools/bookmark.cjs") });
    await page.evaluate(() => document.fonts.ready.then(() => true));
    send({ ready: browser.version() });
    let items, urls, check, rule, selection, inputs;
    for await (const line of createInterface({ input: process.stdin })) {
      const msg = JSON.parse(line);
      if (msg === null) break;
      if (msg.op === "capture") {
        const item = await page.evaluate(
          ({ html, url }) =>
            globalThis.OfferWatchBookmark.capture(
              new DOMParser().parseFromString(html, "text/html"),
              url,
            ),
          msg,
        );
        assert.ok(item);
        send(item);
      } else if (msg.op === "start") {
        ({ items, check, rule } = msg);
        const base = B.plan(items);
        urls = {
          unit: base,
          shipping:
            base + ",extensions.offerwatch-delivery&offerwatch_check=" + check,
          extension: A.plan(items, check),
        };
        assert.ok(urls.extension);
        await page.evaluate(start, { modes, end: msg.end });
        send(urls);
      } else if (msg.op === "select") {
        const { unit, shipping, extension, html, fees } = msg;
        const rows = B.review(items, unit);
        assert.ok(rows && rows.every((x) => x.state === "cart_needed"));
        const pub = shipping.rows.map(
          (r) => r.extensions["offerwatch-delivery"],
        );
        assert.equal(shipping.url, urls.shipping);
        assert.equal(shipping.status, 200);
        assert.ok(
          pub.every(
            (r, i) =>
              r.id === items[i].id &&
              r.sku === items[i].sku &&
              r.check === check &&
              r.unit === rows[i].unit &&
              r.read <= epoch() &&
              r.until > epoch(),
          ),
        );
        const parsed = await page.evaluate(parseTable, html);
        assert.deepEqual(
          parsed,
          extension.rows.map((r) => r.extensions["offerwatch-allowance"]),
        );
        const table = {
          ...extension,
          rows: unit.rows.map((r, i) => ({
            ...r,
            extensions: { "offerwatch-allowance": parsed[i] },
          })),
        };
        const control = rows.map(({ id, unit }) => ({
          id,
          unit,
          total:
            unit -
            rule.discount +
            ((fees.before ? unit : unit - rule.discount) >= fees.threshold
              ? 0
              : fees.fee),
        }));
        const best = control
          .filter((x) => x.total <= rule.budget)
          .sort((a, b) => a.total - b.total || a.id - b.id)[0];
        const sort = (fn) =>
          [...rows].sort((a, b) => fn(a) - fn(b) || a.id - b.id)[0].id;
        selection = {
          unit: sort((x) => x.unit),
          shipping: sort((x) => pub.find((r) => r.id === x.id).total),
          high: sort((x) => -x.unit),
          rule: best?.id ?? null,
        };
        inputs = {};
        for (const [k, reply] of Object.entries({ table, extension })) {
          const x = (inputs[k] = { items, reply, rule, check });
          const ans = A.next(x, epoch());
          assert.notEqual(ans.state, "hold");
          selection[k] = ans.id ?? null;
        }
        send(selection);
      } else if (msg.op === "show") {
        const entries = {};
        for (const mode of modes) {
          const id = selection[mode];
          if (!id) continue;
          const receipt = msg.receipts[mode];
          const { cart: q, checked } = receipt;
          assert.equal(receipt.id, id);
          const item = items.find((x) => x.id === id);
          if (inputs[mode]) {
            const candidate = A.confirm(inputs[mode], receipt, epoch());
            assert.ok(candidate);
            entries[mode] = candidate;
          } else if (
            q.status === "ready" &&
            q.sku === item.sku &&
            q.count === 1 &&
            q.currency === "KRW" &&
            q.decimals === 0 &&
            q.coupon_applied === true &&
            q.discount === rule.discount &&
            q.total <= rule.budget &&
            q.tax === 0 &&
            checked <= epoch() &&
            epoch() - checked <= 5 &&
            epoch() < rule.end
          ) {
            entries[mode] = { sku: q.sku, total: q.total };
          }
        }
        await page.evaluate((v) => window.record(v), entries);
        send({ ok: true });
      } else if (msg.op === "finish") {
        const result = await page.evaluate(() => window.ended);
        assert.deepEqual(errors, []);
        send(result);
      } else throw Error("unknown operation");
    }
  } finally {
    await browser.close();
  }
}
main().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
