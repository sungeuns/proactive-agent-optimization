"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const { createHash } = require("node:crypto");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const { pathToFileURL } = require("node:url");

const root = path.resolve(__dirname, "..");
const file = path.join(root, "docs/lantern-sprint.ko.html");
const html = fs.readFileSync(file, "utf8");
const scripts = [...html.matchAll(/<script[^>]*>(.*?)<\/script>/gs)].map(
  (m) => m[1],
);
const recorded = JSON.parse(
  fs.readFileSync(
    path.join(root, "results/measured/lantern-flash-warm.json"),
    "utf8",
  ),
).record.rows.map((row) => row.full[1][0].receipts.length);

test("the offline page pins all code and includes only the 25 anonymous zone counts", () => {
  const digest = (s) =>
    "'sha256-" + createHash("sha256").update(s).digest("base64") + "'";
  const policy = html.match(
    /http-equiv="Content-Security-Policy"\s+content="([^"]+)"/,
  )[1];
  const styles = [...html.matchAll(/<style>(.*?)<\/style>/gs)].map((m) => m[1]);
  assert.equal(styles.length, 1);
  assert.equal(scripts.length, 2);
  assert.deepEqual(policy.split(/;\s*/), [
    "default-src 'none'",
    "style-src " + digest(styles[0]),
    "script-src " + scripts.map(digest).join(" "),
    "connect-src 'none'",
    "base-uri 'none'",
    "form-action 'none'",
  ]);
  assert.doesNotMatch(
    html,
    /\s(?:src|href)="(?!#)|localStorage|sessionStorage|indexedDB|document\.cookie|innerHTML|\bfetch\(/i,
  );
  assert.match(html, /<script type="application\/json" id="plan">/);
  assert.equal(recorded.length, 25);
  assert.deepEqual(JSON.parse(scripts[0]), recorded);
});

function model() {
  const elements = new Map();
  function get(id) {
    if (!elements.has(id)) {
      elements.set(id, {
        setAttribute(k, v) {
          this[k] = v;
        },
        addEventListener(k, fn) {
          this[k] = fn;
        },
        focus() {},
        querySelector(selector) {
          return get(id + selector);
        },
        querySelectorAll(selector) {
          return Array.from({ length: selector === "td" ? 3 : 4 }, (_, i) =>
            get(id + selector + i),
          );
        },
      });
    }
    return elements.get(id);
  }
  get("plan").textContent = scripts[0];
  const ctx = vm.createContext({
    document: { getElementById: get },
    location: { protocol: "https:" },
  });
  vm.runInContext(scripts[1], ctx, { timeout: 2000 });
  return {
    get,
    calculate: (raw) => JSON.parse(JSON.stringify(ctx.calculate(raw))),
  };
}

// Count each event separately, including the first state read when no quote follows.
function reference(events) {
  const hits = events.filter((n) => n > 0);
  const sum = (fn) => events.reduce((total, n) => total + fn(n), 0);
  return {
    events: events.length,
    drops: hits.length,
    buckets: [
      events.filter((n) => n === 0).length,
      events.filter((n) => n === 1).length,
      hits.filter((n) => 2 <= n && n <= 9).length,
      hits.filter((n) => 10 <= n).length,
    ],
    adds: [sum((n) => n), hits.length],
    calls: [sum((n) => 3 * n), sum((n) => (n ? n + 2 : 0))],
    boots: [sum((n) => (n ? n + 2 : 1)), sum((n) => (n ? 2 : 1))],
    reached: hits.length > 0 && sum((n) => n) / hits.length >= 10,
  };
}

test("recorded example, 12-zone best case, empty carts and every three-event combination", () => {
  const { get, calculate } = model();
  assert.equal(get("pilot").href, undefined);
  assert.equal(get("research").href, undefined);
  assert.deepEqual(calculate(get("counts").value), {
    events: 25,
    drops: 14,
    buckets: [11, 7, 7, 0],
    adds: [24, 14],
    calls: [72, 52],
    boots: [63, 39],
    reached: false,
  });
  assert.equal(get("saved").textContent, "10");
  get("wide").click();
  assert.deepEqual(calculate(get("counts").value), {
    events: 1,
    drops: 1,
    buckets: [0, 0, 0, 1],
    adds: [12, 1],
    calls: [36, 14],
    boots: [14, 2],
    reached: true,
  });
  get("sample").click();
  assert.equal(get("counts").value, recorded.join(", "));
  for (let a = 0; a <= 12; a++)
    for (let b = 0; b <= 12; b++)
      for (let c = 0; c <= 12; c++) {
        assert.deepEqual(
          calculate(" " + a + " , " + b + "\t\r\n" + c),
          reference([a, b, c]),
        );
      }
});

test("the 10× threshold uses unrounded totals and excludes zero-drop events", () => {
  const { get, calculate } = model();
  const input = get("counts");
  for (const counts of [
    [0, 0],
    [0, 1],
    [0, 8, 12],
    [0, 12, 7],
    [9, ...Array(9999).fill(10)],
    Array(10000).fill(12),
  ]) {
    input.value = counts.join("\n");
    input.input();
    const want = reference(counts);
    assert.deepEqual(calculate(input.value), want);
    const label = get("threshold").textContent;
    assert.match(
      label,
      !want.drops ? /계산하지/ : want.reached ? /충족/ : /미달/,
    );
    if (!want.reached) assert.doesNotMatch(label, /10\.00구역/);
  }
});

test("invalid text and missing counts hide prior results until corrected", () => {
  const { get, calculate } = model();
  const input = get("counts");
  for (const bad of [
    "",
    "  ",
    ",1",
    "0,",
    "1,,2",
    "1, \n,3",
    "-1",
    "13",
    "01",
    "1.0",
    "1e1",
    "０",
    "01000",
    "<a>",
    "1\u0000",
    "1 ".repeat(10001),
    " ".repeat(65536) + "1",
  ]) {
    assert.throws(() => calculate(bad));
    input.value = bad;
    input.input();
    assert.equal(input["aria-invalid"], "true");
    assert.equal(get("result").hidden, true);
    assert.equal(get("buckets").hidden, true);
    assert.ok(get("error").textContent);
    get("sample").click();
    assert.equal(input["aria-invalid"], "false");
    assert.equal(get("result").hidden, false);
    assert.equal(get("buckets").hidden, false);
    assert.equal(get("error").textContent, "");
  }
});

if (process.env.LANTERN_SPRINT_BROWSER === "1")
  test("offline controls, totals, distribution and document links on phone and desktop", async () => {
    const browser = await require("playwright").chromium.launch();
    try {
      const page = await browser.newPage({
        locale: "ko-KR",
        offline: true,
        hasTouch: true,
        serviceWorkers: "block",
      });
      const requests = [],
        errors = [];
      page.on("request", (r) => requests.push(r.url()));
      page.on("pageerror", (e) => errors.push(e.message));
      page.on("console", (m) => {
        if (m.type() === "error") errors.push(m.text());
      });
      const url = pathToFileURL(file).href;
      await page.goto(url);
      for (const folder of ["research", "pilot"]) {
        assert.equal(
          await page.locator("#" + folder).getAttribute("href"),
          "../" + folder + "/lantern-sprint.ko.md",
        );
      }
      const input = page.locator("#counts");
      const check = async (values) => {
        const want = reference(values);
        assert.equal(await input.getAttribute("aria-invalid"), "false");
        assert.equal(await page.locator("#result").isVisible(), true);
        const obs = await page.evaluate(() => ({
          values: Array.from(document.querySelectorAll("td"), (td) =>
            Number(td.textContent.replaceAll(",", "")),
          ),
          distribution: Array.from(
            document.querySelectorAll("progress"),
            (bar) => [bar.value, bar.max],
          ),
          counts: Array.from(
            document.querySelectorAll("#buckets b"),
            (b) => b.textContent,
          ),
          status: document.getElementById("threshold").textContent,
          number: document.getElementById("saved").textContent,
          overflow: document.documentElement.scrollWidth > innerWidth,
        }));
        assert.equal(obs.overflow, false);
        assert.equal(
          obs.number,
          (want.adds[0] - want.drops).toLocaleString("ko-KR"),
        );
        assert.deepEqual(
          obs.values,
          [want.adds, want.calls, want.boots].flatMap(([before, after]) => [
            before,
            after,
            before - after,
          ]),
        );
        assert.deepEqual(
          obs.distribution,
          want.buckets.map((n) => [n, want.events]),
        );
        assert.deepEqual(
          obs.counts,
          want.buckets.map((n) => n.toLocaleString("ko-KR") + "건"),
        );
        assert.match(
          obs.status,
          !want.drops ? /계산하지/ : want.reached ? /충족/ : /미달/,
        );
      };
      for (const width of [1120, 850, 781, 780, 375, 320]) {
        await page.setViewportSize({ width, height: 920 });
        const press = (selector) =>
          width === 1120
            ? page.locator(selector).click()
            : page.locator(selector).tap();
        await check(recorded);
        assert.ok(await input.evaluate((el) => el.scrollHeight <= el.clientHeight));
        await press("#wide");
        await check([12]);
        await press("#clear");
        assert.equal(
          await input.evaluate((el) => el === document.activeElement),
          true,
        );
        assert.equal(await input.inputValue(), "");
        for (const bad of ["13", "0,,1", "abc"]) {
          await input.fill(bad);
          assert.equal(await input.getAttribute("aria-invalid"), "true");
          assert.equal(await page.locator("#result").isVisible(), false);
          assert.equal(await page.locator("#buckets").isVisible(), false);
          assert.ok(await page.textContent("#error"));
        }
        await input.fill("0, 8\n12\t0");
        await check([0, 8, 12, 0]);
        await input.fill("0, 0");
        await check([0, 0]);
        await input.fill("12 ".repeat(10000));
        await check(Array(10000).fill(12));
        await page.locator("#sample").press("Space");
        await check(recorded);
      }
      assert.deepEqual(requests, [url]);
      assert.deepEqual(errors, []);
    } finally {
      await browser.close();
    }
  });
