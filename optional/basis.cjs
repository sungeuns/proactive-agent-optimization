"use strict";
const { chromium } = require("playwright");
const { createInterface } = require("node:readline");
const assert = require("node:assert/strict");
const { setup } = require("./fold.cjs");
const { group } = require("../tools/basis_groups.cjs");
const { publish, enroll } = require("../tools/gauge_caps.cjs");
const send = (v) => process.stdout.write(JSON.stringify(v) + "\n");
const modes = ["direct", "full", "group", "markup", "wide"];
const caps = [9999, 10000, 10001];
const even = Array.from({ length: 16 }, (_, i) => 9940 + Math.floor(((2 * i + 1) * 101) / 32));
function html(doc) {
  const [tag, scope, cuts, rev, at, end, rows] = JSON.parse(doc);
  return (
    "<table><caption>" +
    [tag, ...scope, cuts.join(","), rev, at, end].join(" ") +
    "</caption><tbody>" +
    rows.map(([k, v]) => "<tr><th>" + k + "</th><td>" + v + "</td></tr>").join("") +
    "</tbody></table>"
  );
}
async function decode(page, text) {
  return page.evaluate((value) => {
    const d = new DOMParser().parseFromString(value, "text/html");
    const [tag, a, b, c, cuts, rev, at, end] = d.querySelector("caption").textContent.split(" ");
    const rows = [...d.querySelectorAll("tr")].map((r) => [
      r.cells[0].textContent,
      +r.cells[1].textContent,
    ]);
    return JSON.stringify([tag, [a, b, c], cuts.split(",").map(Number), +rev, +at, +end, rows]);
  }, text);
}
async function main() {
  assert.equal(process.argv[2], "--lab");
  const rl = createInterface({ input: process.stdin }),
    it = rl[Symbol.asyncIterator]();
  const read = async () => JSON.parse((await it.next()).value);
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({
      offline: true,
      serviceWorkers: "block",
      viewport: { width: 2048, height: 1600 },
    });
    const errors = [];
    page.on("request", () => errors.push("network"));
    page.on("pageerror", (e) => errors.push(e.message));
    await page.setContent(
      `<!doctype html><html lang="ko"><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'"><title>배송비 확인</title><style>body{font:14px/20px monospace}main{display:grid;grid-template-columns:repeat(12,minmax(0,1fr));gap:7px}article{background:#f1f3f6;padding:5px}strong{display:block;font:19px/29px system-ui;min-height:29px}</style><main></main></html>`,
    );
    send({ ready: { node: process.version, chromium: browser.version() } });
    const { items: keys, shop, duration } = await read(),
      scope = [shop, "sale", "region"];
    const labels = [],
      grants = new Map(),
      watches = new Map(),
      direct = new Set();
    const from = Date.now();
    for (const m of modes)
      for (const k of keys) {
        const id = m + "." + k;
        labels.push(id);
        if (m === "direct") continue;
        const g = {
          id,
          item: k,
          from,
          until: from + 600000,
          budget: 10000,
          approved: true,
          caps: m === "wide" ? even : caps,
          scope,
        };
        grants.set(id, g);
        watches.set(id, enroll(g));
      }
    send({ count: labels.length });
    let n = 0;
    for (;;) {
      const cmd = await read();
      if (!cmd) break;
      const rev = ++n;
      assert.equal(cmd.begin, rev);
      const start = Date.now(),
        end = start + duration;
      await page.evaluate(setup, { items: labels, start, duration });
      assert(
        await page.evaluate(() =>
          [...document.querySelectorAll("article")].every((el) => {
            const r = el.getBoundingClientRect();
            return (
              r.x >= 0 &&
              r.y >= 0 &&
              r.right <= innerWidth &&
              r.bottom <= innerHeight &&
              el.scrollWidth <= el.clientWidth
            );
          }),
        ),
      );
      send({ start });
      const terms = await read();
      const units = await page.evaluate(
        (list) =>
          list.map((s) => {
            const d = new DOMParser().parseFromString(s, "text/html");
            const el = d.querySelectorAll("ins .woocommerce-Price-amount");
            if (el.length !== 1) throw Error("sale amount");
            return Number(el[0].textContent.replace(/[^0-9]/g, ""));
          }),
        terms.html,
      );
      assert.deepEqual(
        terms.items.map((r) => r.slice(0, 2)),
        keys.map((k, i) => [k, units[i]]),
      );
      const unit = Object.fromEntries(keys.map((k, i) => [k, units[i]]));
      const config = {
        scope,
        revision: rev,
        approved: true,
        until: end,
        items: terms.items,
        now: Date.now(),
      };
      const plans = {
        all: group({ ...config, complete: false }),
        select: group({ ...config, complete: true }),
      };
      const confirmations = new Map(),
        requests = {};
      const issue = (jobs, path, items) => {
        if (items.length) {
          requests[path] = items;
          jobs[path] = items;
        }
      };
      const jobs = {};
      for (const p of ["all", "select"]) issue(jobs, p, plans[p].select);
      issue(
        jobs,
        "direct",
        keys.filter((k) => unit[k] <= 10000 && !direct.has(k)),
      );
      send({ jobs, at: Date.now(), bytes: Buffer.byteLength(terms.html.join("")) });
      for (;;) {
        const msg = await read();
        if (msg.done) break;
        const { path, rows } = msg;
        const received = Date.now(),
          jobs = {},
          sizes = {};
        assert.deepEqual(Object.keys(rows), requests[path]);
        if (Object.hasOwn(plans, path)) {
          const totals = plans[path].expand({
            scope,
            revision: rev,
            approved: true,
            now: received,
            rows: Object.entries(rows).map(([id, [shipping, fee, amount]]) => {
              assert.equal(unit[id] + shipping + fee, amount);
              return [id, unit[id], amount];
            }),
          });
          const at = Date.now();
          for (const m of path === "all" ? ["full"] : ["group", "markup", "wide"]) {
            const p = {
              scope,
              caps: m === "wide" ? even : caps,
              approved: true,
              allowInference: true,
            };
            const doc = publish(p, { rev, at, end, rows: totals });
            const body = m === "markup" ? html(doc) : doc;
            const text = m === "markup" ? await decode(page, body) : body;
            assert.equal(text, doc);
            sizes[m] = Buffer.byteLength(body);
            const targets = [];
            for (const k of keys) {
              const id = m + "." + k;
              const confirm = watches.get(id)({
                current: grants.get(id),
                head: rev,
                now: Date.now(),
                text,
              });
              if (confirm) {
                confirmations.set(id, confirm);
                targets.push(k);
              }
            }
            issue(jobs, m, targets);
          }
        } else {
          const put = [];
          for (const [k, [shipping, fee, total]] of Object.entries(rows)) {
            const id = path + "." + k;
            assert.equal(total, unit[k] + shipping + fee);
            if (path === "direct") {
              if (total > 10000) continue;
              direct.add(k);
            } else {
              const now = Date.now();
              const ok = confirmations.get(id)({
                current: grants.get(id),
                now,
                head: rev,
                cart: { item: k, scope, rev, checked: received, total, available: true },
              });
              if (ok === null) continue;
              assert.equal(ok, total);
            }
            put.push([id, total]);
          }
          if (put.length) await page.evaluate((rows) => window.put(rows), put);
        }
        send({ jobs, path, received, at: Date.now(), sizes });
      }
      const screen = await page.evaluate(() => window.result);
      assert.deepEqual(errors, []);
      send(screen);
    }
  } finally {
    rl.close();
    await browser.close();
  }
}
main().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
