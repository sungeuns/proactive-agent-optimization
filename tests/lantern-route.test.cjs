"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const { createHash } = require("node:crypto");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const { pathToFileURL } = require("node:url");
const root = path.resolve(__dirname, "..");
const file = path.join(root, "docs/lantern-route.ko.html");
const html = fs.readFileSync(file, "utf8");
const scripts = [...html.matchAll(/<script[^>]*>(.*?)<\/script>/gs)].map(
  (m) => m[1],
);
const plan = JSON.parse(scripts[0]);
const { rows, native } = JSON.parse(
  fs.readFileSync(
    path.join(root, "results/measured/lantern-route.json"),
    "utf8",
  ),
);
const number = (n) => n.toLocaleString("ko-KR");
const truth = rows.map((row) =>
  row.truth.map(([, sample]) => ({
    code: sample.sample,
    zone: sample.zone,
    amount: Number(sample.cart.totals.total_price),
  })),
);
const entry = (i, j, cap) =>
  i === 0
    ? "baseline"
    : truth[i - 1][j].amount > cap && truth[i][j].amount <= cap
      ? "yes"
      : "no";

test("page pins the offline code, style and price plan", () => {
  const policy = html.match(
    /http-equiv="Content-Security-Policy"\s+content="([^"]+)"/,
  )[1];
  const hash = (s) =>
    "'sha256-" + createHash("sha256").update(s).digest("base64") + "'";
  const styles = [...html.matchAll(/<style>(.*?)<\/style>/gs)].map((m) => m[1]);
  assert.equal(styles.length, 1);
  assert.equal(scripts.length, 2);
  assert.deepEqual(policy.split(/;\s*/), [
    "default-src 'none'",
    "style-src " + hash(styles[0]),
    "script-src " + scripts.map(hash).join(" "),
    "connect-src 'none'",
    "base-uri 'none'",
    "form-action 'none'",
  ]);
  assert.doesNotMatch(html, /\s(?:src|href)="(?!#)/i);
  assert.match(html, /<script type="application\/json" id="plan">/);
  assert.equal(plan.schedule.length, 25);
  assert.equal(rows.length, 25);
  assert.deepEqual(plan.samples, [
    "04524",
    "63119",
    "63120",
    "63122",
    "63125",
    "63126",
    "63999",
    "64000",
  ]);
  for (const [i, row] of rows.entries()) {
    const [unit, ...config] = plan.schedule[i];
    const event = row.public[1][0];
    const zones = config
      .map(([order, patterns, rate, min], idx) => {
        const id = idx + 1;
        const free = unit >= min;
        return {
          id,
          order,
          patterns,
          fee: free ? 0 : rate,
          method: free
            ? "free_shipping:" + (id * 2 - 1)
            : "flat_rate:" + id * 2,
        };
      })
      .sort((a, b) => a.order - b.order || a.id - b.id);
    assert.equal(event.seq, i + 1);
    assert.equal(event.state.unit, unit);
    assert.deepEqual(zones, event.state.zones);
    assert.deepEqual(
      truth[i].map((t) => t.code),
      plan.samples,
    );
    for (const [j, { amount, zone }] of truth[i].entries()) {
      const cart = row.truth[j][1].cart;
      const winner = zones.find((r) => r.id === zone);
      assert.equal(cart.unit, String(unit));
      assert.equal(cart.totals.total_shipping, String(winner.fee));
      assert.equal(cart.packages[0].rates[0].rate_id, winner.method);
      assert.equal(amount, unit + winner.fee);
    }
  }
});

// Only the DOM operations needed by the initial render. Run the actual page script.
function model() {
  function node() {
    return {
      cells: [],
      children: [],
      dataset: {},
      addEventListener() {},
      setAttribute() {},
      append(...items) {
        this.children.push(...items);
      },
      replaceChildren() {
        this.children = [];
      },
      insertRow() {
        const tr = node();
        this.children.push(tr);
        return tr;
      },
      insertCell() {
        const td = node();
        this.cells.push(td);
        return td;
      },
      querySelector() {
        return this.children[0];
      },
    };
  }
  const nodes = new Map();
  const get = (id) => {
    if (!nodes.has(id)) nodes.set(id, node());
    return nodes.get(id);
  };
  get("plan").textContent = scripts[0];
  get("cap").value = "100000";
  get("code").value = "04524";
  get("step").value = "3";
  const ctx = vm.createContext({
    document: {
      createElement: node,
      getElementById: get,
      querySelectorAll: () => [],
    },
  });
  vm.runInContext(scripts[1], ctx, { timeout: 2000 });
  return Object.assign(ctx.decide, { compare: ctx.comparePrices });
}
test("replay all guest receipts and budget edges, including native postcode boundaries", () => {
  const decide = model();
  const caps = [
    96000, 97000, 98000, 99000, 100000, 100001, 101000, 102000, 103000, 104000,
    105000, 99999,
  ];
  let simple = 0,
    missed = 0;
  for (const code of plan.samples)
    for (const cap of caps) {
      const item = decide.compare(code, cap);
      simple += item.simple;
      missed += item.missed.length;
    }
  assert.deepEqual([simple, missed], [117, 133]);
  for (const [i, row] of rows.entries()) {
    const { zones } = row.public[1][0].state;
    const topology = JSON.stringify(
      zones.map((z) => [z.id, z.order, z.patterns]),
    );
    for (const [postcode, zid] of native[topology].pairs) {
      assert.equal(
        decide(i, String(postcode).padStart(5, "0"), 100000).after.zone,
        zid,
      );
    }
    for (const [j, { code, amount, zone }] of truth[i].entries()) {
      for (const cap of new Set([...caps, amount - 1, amount, amount + 1])) {
        const d = decide(i, code, cap);
        assert.equal(d.before?.total, i ? truth[i - 1][j].amount : undefined);
        assert.equal(d.after.total, amount);
        assert.equal(d.after.zone, zone);
        assert.equal(d.entry, entry(i, j, cap));
      }
    }
  }
});

if (process.env.LANTERN_ROUTE_BROWSER === "1")
  test("offline desktop and touch controls use the same 200 carts as the store", async () => {
    const browser = await require("playwright").chromium.launch();
    const requests = [],
      errors = [];
    try {
      const page = await browser.newPage({
        offline: true,
        serviceWorkers: "block",
        locale: "ko-KR",
        hasTouch: true,
      });
      page.on("pageerror", (error) => errors.push(error.message));
      page.on("console", (message) => {
        if (message.type() === "error") errors.push(message.text());
      });
      page.on("request", (r) => requests.push(r.url()));
      const url = pathToFileURL(file).href;
      await page.goto(url);
      assert.deepEqual(requests, [url]);
      async function check(i, j, cap = 100000) {
        const state = await page.evaluate(() => {
          const sel = (s) => document.querySelector(s);
          return {
            width: document.documentElement.scrollWidth,
            viewport: innerWidth,
            active: sel("#steps [aria-pressed=true]").dataset.step,
            matching: sel("#rules [data-active=true]").dataset.zone,
            zone: sel("#result").dataset.zone,
            entry: sel("#result").dataset.entry,
            before: sel("#before").textContent,
            after: sel("#after").textContent,
            code: sel("#code").value,
            hits: [...document.querySelectorAll("#steps [data-hit=yes]")].map(
              (b) => +b.dataset.step,
            ),
            examples: [...document.querySelectorAll("#examples tr")].map(
              (tr) => [
                tr.dataset.code,
                tr.dataset.before,
                tr.dataset.after,
                tr.dataset.zone,
                tr.dataset.entry,
                tr.cells[1].textContent,
                tr.cells[2].textContent,
              ],
            ),
          };
        });
        const current = truth[i][j];
        assert.equal(state.width, state.viewport);
        assert.equal(state.code, current.code);
        assert.equal(+state.active, i + 1);
        assert.equal(+state.zone, current.zone);
        assert.equal(+state.matching, current.zone);
        assert.equal(state.entry, entry(i, j, cap));
        assert.equal(
          state.before,
          i ? number(truth[i - 1][j].amount) + "원" : "—",
        );
        assert.equal(state.after, number(current.amount) + "원");
        assert.deepEqual(
          state.hits,
          rows.flatMap((_, k) => (entry(k, j, cap) === "yes" ? [k + 1] : [])),
        );
        assert.deepEqual(
          state.examples,
          truth[i].map(({ code, amount, zone }, k) => [
            code,
            i ? String(truth[i - 1][k].amount) : "",
            String(amount),
            String(zone),
            entry(i, k, cap),
            i ? number(truth[i - 1][k].amount) : "—",
            number(amount),
          ]),
        );
      }
      for (const width of [1120, 375, 320]) {
        await page.setViewportSize({ width, height: 920 });
        const press = (selector) =>
          width === 1120
            ? page.locator(selector).click()
            : page.locator(selector).tap();
        await check(2, 0);
        assert.equal(await page.textContent("#simpleHits"), "4회");
        assert.equal(await page.textContent("#fullHits"), "6회");
        await press("#findMiss");
        await check(12, 0);
        await press("#findMiss");
        await check(17, 0);
        await press("#reset");
        await press('button[data-code="63122"]');
        await check(2, 3);
        await press("#prev");
        await check(1, 3);
        await press("#next");
        await check(2, 3);
        await press('button[data-code="04524"]');
        await page.fill("#cap", "99999");
        await check(2, 0, 99999);
        await page.fill("#cap", "100000");
        await page.locator("#step").press("Home");
        await check(0, 0);
        assert.ok(await page.isDisabled("#prev"));
        for (let i = 0; i < 25; i++) {
          await press('#steps [data-step="' + (i + 1) + '"]');
          await check(i, 0);
        }
        assert.ok(await page.isDisabled("#next"));
        for (let j = 0; j < 8; j++) {
          await press(
            '#examples tr[data-code="' + plan.samples[j] + '"] button',
          );
          await check(24, j);
        }
        await page.fill("#code", "63121");
        assert.equal(await page.getAttribute("#result", "data-zone"), "3");
        assert.match(await page.textContent("#coverage"), /미확인/);
        for (const [selector, value] of [
          ["#code", "1234"],
          ["#code", "045240"],
          ["#code", "63*"],
          ["#cap", "0"],
          ["#cap", "100,000"],
          ["#cap", "1000000000000"],
        ]) {
          await page.fill(selector, value);
          assert.equal(
            await page.getAttribute(selector, "aria-invalid"),
            "true",
          );
          assert.equal(
            await page.getAttribute("#result", "data-entry"),
            "invalid",
          );
          assert.equal(await page.textContent("#after"), "—");
          assert.ok(await page.isVisible("#error"));
          await press("#reset");
          await check(2, 0);
        }
      }
      assert.deepEqual(errors, []);
      assert.deepEqual(requests, [url]);
    } finally {
      await browser.close();
    }
  });
