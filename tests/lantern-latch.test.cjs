"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const { createHash } = require("node:crypto");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const { pathToFileURL } = require("node:url");

const file = path.resolve(__dirname, "../docs/lantern-latch.ko.html");
const html = fs.readFileSync(file, "utf8");
const blocks = (tag) =>
  [...html.matchAll(new RegExp("<" + tag + ">(.*?)</" + tag + ">", "gs"))].map(
    (m) => m[1],
  );
const ids = new Set([...html.matchAll(/\sid="([^"]+)"/g)].map((m) => m[1]));
const [script] = blocks("script");
const modes = ["frozen", "global", "latest", "continuous"];
const cases = {
  one: [99000, null, 100000, null],
  back: [99000, null, 99000, null],
  other: [99000, null, 99000, 99000],
  down: [99000, null, 98000, 98000],
  up: [99000, null, 100000, 100000],
  inside: [99000, null, 99000, 99000],
  cancel: [99000, null, null, null],
  none: [99000, 99000, 99000, 99000],
};
const fmt = (p) => (p === null ? "보류" : p.toLocaleString("ko-KR") + "원");

test("only the pinned local styles and decision script may run", () => {
  const digest = (text) =>
    "'sha256-" + createHash("sha256").update(text).digest("base64") + "'";
  assert.equal(blocks("script").length, 1);
  assert.equal(blocks("style").length, 1);
  const policy = html.match(
    /http-equiv="Content-Security-Policy"\s+content="([^"]+)"/,
  )[1];
  assert.deepEqual(policy.split(/;\s*/), [
    "default-src 'none'",
    "style-src " + digest(blocks("style")[0]),
    "script-src " + digest(script),
    "connect-src 'none'",
    "base-uri 'none'",
    "form-action 'none'",
  ]);
  assert.doesNotMatch(
    html,
    /\s(?:src|href|onclick)="|localStorage|sessionStorage|indexedDB|document\.cookie|innerHTML|\bfetch\(/i,
  );
  assert.equal(ids.size, [...html.matchAll(/\sid="/g)].length);
  for (const match of html.matchAll(
    /aria-(?:describedby|labelledby)="([^"]+)"/g,
  )) {
    for (const id of match[1].split(" ")) assert.ok(ids.has(id));
  }
});
function model() {
  const element = () => ({
    dataset: {},
    setAttribute(k, v) {
      this[k] = v;
    },
    addEventListener(k, v) {
      this[k] = v;
    },
    append(...x) {
      this.children = x;
    },
    replaceChildren(...x) {
      this.children = x;
    },
  });
  const values = new Map([...ids].map((k) => [k, element()]));
  function get(k) {
    assert.ok(ids.has(k), k);
    return values.get(k);
  }
  for (const [, name, text] of html.matchAll(
    /<button type="button" id="([^"]+)">([^<]+)<\/button>/g,
  ))
    get(name).textContent = text;
  const ctx = vm.createContext({
    document: { getElementById: get, createElement: element },
  });
  vm.runInContext(script, ctx, { timeout: 2000 });
  const update = (name, value) => {
    get(name)[typeof value === "boolean" ? "checked" : "value"] = value;
    get(name).input();
  };
  return { get, update, decide: ctx.decide, recover: ctx.recover };
}
test("fixed original episode, exact cap, separate new episode and no duplicate", () => {
  const { get, update } = model();
  for (const [name, values] of Object.entries(cases)) {
    get(name).click();
    assert.equal(get(name)["aria-pressed"], "true");
    assert.deepEqual(
      modes.map((k) => get(k).textContent),
      values.map(fmt),
    );
    assert.equal(get("return").hidden, !["one", "back"].includes(name));
    assert.equal(get("example").textContent, get(name).textContent);
  }
  get("one").click();
  assert.equal(get("peak").textContent, "100,001원");
  assert.match(get("reason").textContent, /1원/);
  assert.match(get("return").textContent, /다음 기회를 따로/);
  assert.match(get("latestGrade").textContent, /끝난 기회/);
  update("cap", "100001");
  assert.equal(get("continuous").textContent, "100,000원");
  assert.equal(get("return").hidden, true);
  update("prior", "100001");
  assert.equal(get("continuous").textContent, "보류");
  for (const key of ["expired", "withdrawn", "sent"]) {
    get("none").click();
    update(key, true);
    assert.ok(modes.every((k) => get(k).textContent === "보류"));
    update(key, false);
    assert.ok(modes.every((k) => get(k).textContent === "99,000원"));
  }
});

test("the running peak reproduces every intermediate eligibility check", () => {
  const { decide } = model();
  const amounts = [99999, 100000, 100001];
  for (const prior of amounts)
    for (const initial of amounts)
      for (const a of amounts)
        for (const b of amounts)
          for (const c of amounts)
            for (let mask = 0; mask < 8; mask++) {
              const changes = [a, b, c];
              const prices = decide({
                prior,
                initial,
                changes,
                cap: 100000,
                expired: mask & 1,
                withdrawn: mask & 2,
                sent: mask & 4,
              }).prices;
              const eligible =
                !mask &&
                prior > 100000 &&
                [initial, ...changes].every((p) => p <= 100000);
              assert.equal(prices.continuous, eligible ? c : null);
            }
});
test("a new episode may begin before the final price change", () => {
  const { get, update } = model();
  get("gap").click();
  assert.equal(get("gap")["aria-pressed"], "true");
  assert.equal(get("snapshot").dataset.state, "miss");
  assert.equal(get("pair").dataset.state, "miss");
  assert.equal(get("found").dataset.state, "hit");
  assert.equal(get("lastTwo").textContent, "99,000원 → 98,000원 → 100,000원");
  assert.equal(
    get("compressed").textContent,
    "변경 1 · 100,001원 → 변경 3 · 100,000원",
  );
  assert.match(
    get("next").textContent,
    /변경 2에서.+원본의 진입 금액은 98,000원.+지금 합계는 100,000원/,
  );
  assert.match(get("old").textContent, /닫습니다/);
  assert.equal(get("steps").children[3].dataset.entry, "true");
  assert.equal(get("steps").children[4].dataset.entry, "false");
  update("sent", true);
  assert.equal(get("found").dataset.state, "hit");
  assert.match(get("next").textContent, /다시 확인/);
  update("expired", true);
  assert.match(get("next").textContent, /보류/);
  assert.match(get("old").textContent, /기한/);
  assert.equal(get("return").hidden, true);
  update("withdrawn", true);
  assert.match(get("next").textContent, /알리지 않습니다/);
  assert.match(get("old").textContent, /철회/);
  assert.equal(get("return").hidden, true);
  get("back").click();
  assert.equal(get("pair").dataset.state, "hit");
  assert.match(get("old").textContent, /닫습니다/);
  get("inside").click();
  assert.match(get("old").textContent, /유지/);
  assert.equal(get("found").dataset.state, "none");
  update("cap", "99000");
  assert.match(get("old").textContent, /닫습니다/);
  assert.equal(get("found").dataset.state, "hit");
  get("down").click();
  assert.match(get("old").textContent, /달라졌으므로 닫습니다/);
  assert.equal(get("found").dataset.state, "none");
  update("initial", "100001");
  assert.equal(get("snapshot").dataset.state, "hit");
  assert.match(get("next").textContent, /변경 1에서.+98,000원/);
});
test("compressed peaks recover the last qualifying entry over all short paths", () => {
  const { recover } = model();
  for (let bits = 0; bits < 3 ** 6; bits++) {
    const path = Array.from(
      { length: 6 },
      (_, i) => 1 + (Math.floor(bits / 3 ** i) % 3),
    );
    const [initial, ...changes] = path;
    for (let cap = 1; cap <= 3; cap++) {
      let entry = null;
      const distinct = [initial];
      for (let i = 1; i < path.length; i++) {
        if (path[i] > cap) entry = null;
        else if (path[i - 1] > cap) entry = i;
        if (path[i] !== distinct.at(-1)) distinct.push(path[i]);
      }
      const x = recover({ cap, initial, changes });
      assert.equal(x.entry, entry);
      assert.equal(x.snapshot, initial > cap && path.at(-1) <= cap);
      assert.equal(
        x.pair,
        x.snapshot || (distinct.at(-2) > cap && path.at(-1) <= cap),
      );
      const expected = path.flatMap((price, index) =>
        price > Math.max(...path.slice(index + 1)) ? [[index, price]] : [],
      );
      assert.deepEqual(
        Array.from(x.peaks, (p) => [p.index, p.price]),
        expected,
      );
    }
  }
});
test("all 25 captured shop states at eight locations and twelve budgets", () => {
  const { decide, recover } = model();
  const rows = JSON.parse(
    fs.readFileSync(
      path.resolve(__dirname, "../results/measured/lantern-sprint-repeat.json"),
      "utf8",
    ),
  ).record.rows;
  const caps = [
    ...Array.from({ length: 10 }, (_, i) => 96000 + 1000 * i),
    99999,
    100001,
  ];
  assert.equal(rows.length, 25);
  const values = rows.map((r) =>
    Object.fromEntries(
      r.truth.map(([, v]) => [v.sample, Number(v.cart.totals.total_price)]),
    ),
  );
  const codes = Object.keys(values[0]);
  assert.equal(codes.length, 8);
  let total = 0,
    kept = 0;
  for (const code of codes)
    for (const cap of caps)
      for (let i = 1; i < values.length; i++) {
        const prior = values[i - 1][code],
          initial = values[i][code];
        const hit = prior > cap && initial <= cap;
        if (hit) total++;
        for (const steps of [0, 1, 2, 4, 8]) {
          if (i + steps >= values.length) continue;
          const changes = values
            .slice(i + 1, i + steps + 1)
            .map((x) => x[code]);
          const { prices } = decide({ cap, prior, initial, changes });
          const expected = hit && changes.every((amount) => amount <= cap);
          const history = [initial, ...changes];
          const over = history.findLastIndex((n) => n > cap);
          assert.equal(
            recover({ cap, initial, changes }).entry,
            over >= 0 && history.at(-1) <= cap ? over + 1 : null,
          );
          assert.equal(
            prices.continuous,
            expected ? values[i + steps][code] : null,
          );
          if (steps === 1 && expected) kept++;
        }
      }
  assert.deepEqual([total, kept], [250, 117]);
});
test("typos suppress previous results, bounded history and recovery", () => {
  const { get, update } = model();
  for (const k of ["prior", "initial", "cap", "changes"]) {
    const invalid = [
      "-1",
      "1e5",
      "01",
      "0",
      "０",
      "99,000",
      "1.2",
      "<x>",
      "1000000000000",
      "1 ".repeat(13),
      " ".repeat(1025),
    ];
    if (k !== "changes") invalid.push("");
    for (const x of invalid) {
      update(k, x);
      assert.equal(get(k)["aria-invalid"], "true");
      assert.ok(get("error").textContent);
      for (const id of ["compare", "history", "result", "recovery"])
        assert.equal(get(id).hidden, true);
      get("none").click();
      assert.equal(get(k)["aria-invalid"], "false");
      assert.equal(get("error").textContent, "");
      assert.equal(get("result").hidden, false);
    }
  }
  update("changes", "99000\n99999\t100000 ".repeat(4));
  assert.equal(get("steps").children.length, 14);
  assert.equal(get("continuous").textContent, "100,000원");
  update("changes", "999999999999");
  assert.equal(get("peak").textContent, "999,999,999,999원");
});

if (process.env.LANTERN_LATCH_BROWSER === "1")
  test("touch, keyboard, timeline and cutoff in offline Chromium", async () => {
    const browser = await require("playwright").chromium.launch();
    try {
      const page = await browser.newPage({
        locale: "ko-KR",
        offline: true,
        hasTouch: true,
        serviceWorkers: "block",
      });
      const errors = [],
        requests = [];
      page.on("request", (r) => requests.push(r.url()));
      page.on("pageerror", (e) => errors.push(e.message));
      page.on("console", (m) => {
        if (m.type() === "error") errors.push(m.text());
      });
      const url = pathToFileURL(file).href;
      await page.goto(url);
      const view = async () => {
        const result = await page.evaluate(() => ({
          wide: document.documentElement.scrollWidth > innerWidth,
          prices: Array.from(
            document.querySelectorAll("tbody tr td:first-of-type"),
            (el) => el.textContent,
          ),
          count: document.querySelectorAll("#steps li").length,
        }));
        assert.equal(result.wide, false);
        return result;
      };
      for (const width of [1140, 851, 850, 375, 320]) {
        await page.setViewportSize({ width, height: 920 });
        for (const [name, desired] of Object.entries(cases)) {
          const button = page.locator("#" + name);
          if (width >= 850) await button.click();
          else await button.tap();
          assert.deepEqual((await view()).prices, desired.map(fmt));
          assert.equal(
            await page.locator("#return").isVisible(),
            ["one", "back"].includes(name),
          );
        }
        for (const key of ["expired", "withdrawn", "sent"]) {
          const el = page.locator("#" + key);
          await el.press("Space");
          assert.deepEqual(
            (await view()).prices,
            modes.map(() => "보류"),
          );
          await el.press("Space");
        }
        await page.locator("#changes").fill("100001\n99000");
        assert.equal((await view()).count, 4);
        await page.locator("#cap").fill("100001");
        assert.equal(await page.textContent("#continuous"), "99,000원");
        await page.locator("#changes").fill("가");
        assert.equal(await page.locator("#compare").isVisible(), false);
        assert.equal(await page.locator("#result").isVisible(), false);
        assert.equal(await page.locator("#recovery").isVisible(), false);
        await page.locator("#gap").press("Enter");
        assert.equal((await view()).count, 5);
        assert.match(await page.textContent("#next"), /변경 2에서.+98,000원/);
        assert.equal(await page.locator("#steps [data-entry=true]").count(), 1);
        await page.locator("#withdrawn").press("Space");
        assert.match(await page.textContent("#next"), /알리지 않습니다/);
        await page.locator("#changes").fill("999999999999 ".repeat(12));
        assert.equal((await view()).count, 14);
        await page.locator("#one").press("Enter");
        assert.deepEqual((await view()).prices, cases.one.map(fmt));
      }
      assert.deepEqual(requests, [url]);
      assert.deepEqual(errors, []);
    } finally {
      await browser.close();
    }
  });
