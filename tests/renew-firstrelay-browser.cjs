"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const { pathToFileURL } = require("node:url");
const file = path.resolve(__dirname, "../docs/renew-firstrelay.ko.html");
const html = fs.readFileSync(file, "utf8");
assert.match(
  html,
  /default-src 'none';.*connect-src 'none';.*form-action 'none'/,
);
assert.doesNotMatch(
  html,
  /\b(?:fetch|WebSocket|sendBeacon|XMLHttpRequest|localStorage|eval|innerHTML|outerHTML|indexedDB|sessionStorage|EventSource|Notification|document\.write)\b|<iframe|<img |https?:\/\//i,
);
const model = {};
vm.runInNewContext(
  html.match(/<script id="model">([\s\S]*?)<\/script>/)[1],
  model,
  { timeout: 2000 },
);
new vm.Script(html.match(/<script>([\s\S]*?)<\/script>/)[1]);
const plain = (x) => JSON.parse(JSON.stringify(x));
const sample = plain(model.sample());
const str = JSON.stringify(sample);
const board = model.parse(str);
const intents = ["either", "discount", "restock"];
const defaults = { limit: 100000, delay: 0, intent: "either", register: 1 };
function trials() {
  const result = [];
  for (const sku of board.catalog.keys()) {
    const trail = model.sequence(board, sku);
    for (const limit of [1, 99999, 100000, 100001, 100002, 1999999999])
      for (const delay of [0, 1, 89, 90, 91])
        for (const intent of intents)
          for (const register of [1, 2, 3, 4]) {
            const view = model.inspect(trail, sample.until, {
              limit,
              delay,
              intent,
              register,
            });
            result.push([sku, limit, delay, intent, register, view.reason]);
          }
  }
  return result;
}
if (process.argv.includes("--sample")) {
  process.stdout.write(str);
  return;
}
if (process.argv.includes("--cases")) {
  for (const row of trials()) console.log(JSON.stringify(row));
  return;
}
assert.equal(
  str,
  fs.readFileSync(
    path.resolve(__dirname, "../examples/renew-firstrelay/board.json"),
    "utf8",
  ),
);
assert.equal(trials().length, 3240);
assert.equal(board.catalog.size, 9);
assert.equal(board.added, 1);
assert.equal(board.edits, 26);
assert.equal(board.full, 35);
function check(item, args = {}) {
  const trail = model.sequence(board, "ITEM-" + item);
  return model.inspect(trail, sample.until, { ...defaults, ...args });
}
assert.deepEqual(
  Array.from({ length: 9 }, (_, i) => check(i).reason),
  ["discount", "restock", null, "both", null, null, null, null, "both"],
);
assert.equal(check(8).anchor, 2);
assert.equal(check(8, { register: 3 }).reason, null);
assert.equal(check(3, { register: 3 }).reason, "discount");
assert.equal(check(3, { register: 3 }).ends, "discount");
assert.equal(check(3, { delay: 90 }).state, "expired");
assert.equal(check(3, { delay: 89 }).reason, "both");
assert.equal(check(3, { back: 2 }).state, "out");
assert.equal(check(3, { back: 3 }).state, "over");
assert.equal(check(2).reason, null);
assert.equal(check(3, { cancel: true }).reason, null);
assert.equal(check(3, { gap: 2 }).state, "gap");
assert.equal(check(3, { gap: 2 }).reason, null);
assert.equal(check(3, { gap: 1, register: 3 }).ends, "discount");
assert.equal(check(3, { limit: 100001 }).reason, "restock");
assert.equal(check(3, { intent: "discount", limit: 100001 }).reason, null);
let rejected = 0;
function reject(raw) {
  assert.throws(() => model.parse(raw), raw.slice(-100));
  rejected++;
}
for (const raw of [
  "",
  " ",
  "null",
  "[]",
  "{}",
  str.replace('"to":4', '"to":4.0'),
  str.replace('"to":4', '"to":4e0'),
  str.replace('"to":4', '"to":4,"to":4'),
  str.replace('"to":4', '"to":4,"t\\u006f":4'),
  str.repeat(2),
  str + " ".repeat(16 * 1024 * 1024 + 1),
  '{"x":' + "[".repeat(500) + "]".repeat(500) + "}",
  "{broken",
  str.replace("95000", "95000.00000000000000001"),
  str.replace("95000", '"95000"'),
  str.replace("1900000000", "true"),
])
  reject(raw);
for (const mutate of [
  (d) => {
    d.extra = 1;
  },
  (d) => {
    d.frames.pop();
  },
  (d) => {
    d.frames[2][0] = 4;
  },
  (d) => {
    (d.frames[1][1]--, (d.frames[2][1] = d.frames[0][1]));
  },
  (d) => {
    d.frames[0][3] = [];
  },
  (d) => {
    d.frames[2][3][0][0] = 99;
  },
  (d) => {
    d.frames[0][3].reverse();
  },
  (d) => {
    d.frames[0][3][0][1] = "ITEM-1";
  },
  (d) => {
    d.frames[0][3][0][2] = null;
  },
  (d) => {
    d.frames[1][3][0][2] = 95000;
  },
  (d) => {
    d.frames[1][3][0][1] = "new";
  },
  (d) => {
    d.frames[1][3].push([109, "ITEM-8", 95001]);
  },
  (d) => {
    d.frames[1][3].push([108, "ITEM-9", 999]);
  },
  (d) => {
    d.frames[0].push("extra");
  },
  (d) => {
    d.until = d.frames.at(-1)[1];
  },
  (d) => {
    d.frames[0][3][0].push(0);
  },
  (d) => {
    d.frames[0][3] = Array.from({ length: 1001 }, (_, i) => [
      i + 1,
      "X-" + i,
      5,
    ]);
  },
  (d) => {
    d.frames[0][3] = Array.from({ length: 1000 }, (_, i) => [
      i + 1,
      "X-" + i,
      5,
    ]);
    d.frames[1][3] = [[1001, "new", 0]];
  },
  (d) => {
    d.frames = Array.from({ length: 129 }, (_, i) => [
      i + 1,
      1,
      1,
      i ? [] : [[1, "s", 0]],
    ]);
    d.to = 129;
  },
]) {
  const d = plain(sample);
  mutate(d);
  reject(JSON.stringify(d));
}
for (const k of Object.keys(sample)) {
  const d = plain(sample);
  delete d[k];
  reject(JSON.stringify(d));
  for (const bad of [null, 0.1, {}, [], true, "", "x".repeat(49), -1]) {
    if (k === "from" && bad === 0) continue;
    reject(JSON.stringify({ ...sample, [k]: bad }));
  }
}
for (const pos of [0, 1, 2])
  for (const bad of [
    false,
    "",
    {},
    [],
    1.5,
    "/",
    "x".repeat(49),
    null,
    -1,
    2147483648,
  ]) {
    const d = plain(sample);
    d.frames[0][3][0][pos] = bad;
    reject(JSON.stringify(d));
  }
for (const v of [
  "100,000",
  " 1",
  "1 ",
  "-1",
  "1.0",
  "0",
  "01",
  "99999999999999",
  "1e3",
  "",
]) {
  assert.equal(model.whole(v, 1, 1999999999), null);
  rejected++;
}
const many = {
  ...sample,
  shop: "s".repeat(48),
  series: "a".repeat(48),
  frames: Array.from({ length: 128 }, (_, i) => [
    i + 1,
    1,
    999999999,
    i
      ? []
      : Array.from({ length: 1000 }, (_, k) => [
          k + 1,
          "K".repeat(44) + String(k).padStart(4, "0"),
          999999999,
        ]),
  ]),
  to: 128,
};
const max = model.parse(JSON.stringify(many));
assert.equal(max.full, 128000);
assert.equal(max.edits, 1000);
assert.equal(
  model.sequence(max, "K".repeat(44) + "0999")[127].total,
  1999999998,
);

const feeOnly = {
  ...sample,
  frames: [
    [1, 1, 5000, [[1, "ITEM-A", 95000]]],
    [2, 2, 5001, []],
    [3, 3, 5000, []],
  ],
  to: 3,
};
const feeTrail = model.sequence(model.parse(JSON.stringify(feeOnly)), "ITEM-A");
assert.equal(
  model.inspect(feeTrail, feeOnly.until, defaults).reason,
  "discount",
);
assert.equal(model.inspect(feeTrail, feeOnly.until, defaults).ends, null);
assert.equal(
  model.inspect(feeTrail, feeOnly.until, { ...defaults, register: 2 }).ends,
  "discount",
);
assert.equal(
  model.inspect(feeTrail, feeOnly.until, { ...defaults, gap: 2 }).reason,
  null,
);

// Enumerate raw store states independently. The page receives only signal changes.
// Quantity in won, 0 for explicit sold out, null for unobserved.
const values = [null, 0, 94999, 95000, 95001];
const tally = {
  runs: 0,
  rows: 0,
  edits: 0,
  tests: 0,
  candidates: 0,
  ends: 0,
  partial: 0,
  missed: 0,
  discount: 0,
  restock: 0,
  both: 0,
};
for (let code = 0; code < values.length ** 4; code++) {
  const prices = Array.from(
    { length: 4 },
    (_, i) => values[Math.floor(code / values.length ** i) % values.length],
  );
  // A filler SKU keeps the first catalog nonempty before ITEM is discovered.
  for (const fees of [
    [5000, 5000, 5000, 5000],
    [5000, 5001, 4999, 5000],
  ]) {
    const first = prices.findIndex((p) => p !== null);
    if (first < 0) continue;
    const d = {
      ...sample,
      frames: prices.map((v, i) => {
        const edits = i ? [] : [[1, "FILLER", 1]];
        if (i === first || (i > first && prices[i - 1] !== v))
          edits.push([2, "ITEM", v]);
        return [i + 1, 10 + i, fees[i], edits];
      }),
      until: 15,
    };
    const record = model.parse(JSON.stringify(d)),
      trail = model.sequence(record, "ITEM");
    const totals = prices.map((p, i) => (p ? p + fees[i] : p));
    assert.deepEqual(
      plain(trail.map((r) => r.total)),
      totals.map((p) => p || null),
    );
    tally.runs++;
    tally.rows += record.full;
    tally.edits += record.edits;
    for (let from = 0; from < 4; from++)
      for (let to = from; to < 4; to++)
        for (const limit of [99999, 100000, 100001])
          for (const intent of intents)
            for (const delay of [0, 2, 5]) {
              const sums = totals.slice(from, to + 1);
              const active = sums.findIndex((v) => v > 0);
              const ready =
                active >= 0 &&
                sums.at(-1) > 0 &&
                sums.at(-1) <= limit &&
                10 + to + delay < 15;
              const above =
                ready && intent !== "restock" && sums.some((v) => v > limit);
              const restock =
                ready && intent !== "discount" && sums.includes(0, active);
              const expected =
                above && restock
                  ? "both"
                  : above
                    ? "discount"
                    : restock
                      ? "restock"
                      : null;
              const ends =
                ready && sums[0] > limit && intent !== "restock"
                  ? "discount"
                  : null;
              const q = model.inspect(trail, d.until, {
                register: from + 1,
                back: to + 1,
                limit,
                intent,
                delay,
              });
              assert.equal(q.reason, expected);
              assert.equal(q.ends, ends);
              tally.tests++;
              if (expected) {
                tally.candidates++;
                tally[expected]++;
                if (!ends) tally.missed++;
                else if (expected !== ends) tally.partial++;
              }
              if (ends) tally.ends++;
            }
  }
}
assert.equal(tally.tests, 336960);
assert.equal(tally.candidates, tally.ends + tally.missed);
console.log("FirstRelay", JSON.stringify({ rejected, ...tally }));
if (!process.argv.includes("--data-only"))
  live().catch((e) => {
    console.error(e);
    process.exitCode = 1;
  });
async function live() {
  const { chromium } = require("playwright");
  const browser = await chromium.launch({ args: ["--disable-gpu"] });
  try {
    const context = await browser.newContext({
      offline: true,
      serviceWorkers: "block",
      locale: "ko-KR",
      timezoneId: "America/Los_Angeles",
    });
    const url = pathToFileURL(file).href,
      errors = [];
    context.on("request", (r) => {
      if (r.url() !== url) errors.push(r.url());
    });
    await context.route("**/*", (r) =>
      r.request().url() === url ? r.continue() : r.abort(),
    );
    const p = await context.newPage();
    p.on("pageerror", (e) => errors.push(e.message));
    p.on("console", (m) => {
      if (m.type() === "error") errors.push(m.text());
    });
    p.on("dialog", (d) => {
      errors.push(d.message());
      void d.dismiss();
    });
    p.setDefaultTimeout(4000);
    await p.goto(url);
    const state = async (expected) =>
      assert.equal(await p.getAttribute("#result", "data-state"), expected);
    const txt = (id) => p.textContent("#" + id);
    const active = () => p.evaluate(() => document.activeElement.id);
    const choose = (id, value) => p.selectOption("#" + id, String(value));
    let count = 0;
    async function layout() {
      const stats = await p.evaluate(() => ({
        width: innerWidth,
        overflow: document.documentElement.scrollWidth - innerWidth,
        clipped: [
          ...document.querySelectorAll(
            "button,summary,p,dt,dd,#result>*,h1,h2,.panel,li,label,.small",
          ),
        ]
          .filter((n) => n.clientWidth && n.scrollWidth > n.clientWidth + 2)
          .map((n) => [
            n.tagName,
            n.className,
            n.id,
            n.textContent.trim().slice(0, 26),
            n.scrollWidth,
            n.clientWidth,
          ]),
        tiny: [
          ...document.querySelectorAll(
            "button,summary,select,input:not([type=checkbox])",
          ),
        ]
          .filter((n) => n.offsetWidth && n.offsetHeight < 44)
          .map((n) => [n.id, n.offsetHeight]),
      }));
      assert.deepEqual(
        stats,
        { width: stats.width, overflow: 0, clipped: [], tiny: [] },
        JSON.stringify(stats),
      );
      count++;
    }
    async function suite() {
      for (const width of [
        320, 350, 360, 375, 390, 412, 480, 540, 654, 760, 761, 810, 920, 960,
        1024, 1180, 1440,
      ]) {
        await p.setViewportSize({ width, height: 780 });
        await layout();
      }
    }
    await state("candidate");
    assert.equal(await txt("kept"), "재입고와 재할인");
    assert.equal(await txt("ends"), "후보 없음");
    assert.match(await txt("dates"), /2030-03-18 02:48:40/);
    assert.equal(await txt("full"), "35행");
    assert.equal(await txt("diff"), "26행");
    await suite();
    assert.match(
      await txt("groupStatus"),
      /9개 비교 · 후보 4개 · 등록 후 등장한 후보 1개/,
    );
    await p.fill("#prefix", "ITEM-8");
    assert.equal(await p.locator("#matches button").count(), 1);
    await p.focus("#matches button");
    await p.keyboard.press("Enter");
    assert.equal(await active(), "headline");
    assert.equal(await p.inputValue("#sku"), "ITEM-8");
    assert.equal(await txt("kept"), "재입고와 재할인");
    await p.fill("#prefix", "*");
    assert.equal(await p.locator("#matches button").count(), 0);
    assert.match(await txt("groupStatus"), /영문/);
    await p.click("#reset");
    await p.focus("#advance");
    await p.keyboard.press("Enter");
    await state("wait");
    await p.keyboard.press("Enter");
    await state("out");
    await p.keyboard.press("Enter");
    await state("over");
    await p.keyboard.press("Enter");
    await state("candidate");
    await p.click("#recover");
    await state("gap");
    assert.equal(await active(), "headline");
    assert.equal(await p.locator("li.missing").count(), 1);
    assert.equal(await txt("kept"), "복구 필요");
    assert.equal(await p.locator("#matches button").count(), 0);
    assert.equal(await p.locator("#trail li.pending").count(), 2);
    await suite();
    await p.click("#recover");
    await state("candidate");
    await choose("register", 3);
    assert.equal(await txt("ends"), "재할인");
    assert.equal(await txt("kept"), "재할인");
    await choose("intent", "restock");
    await state("other");
    await choose("register", 1);
    await state("candidate");
    await p.check("#cancel");
    await state("cancelled");
    await p.uncheck("#cancel");
    await p.click("#reset");
    await p.click("#expire");
    await state("expired");
    assert.equal(await txt("time"), "마감 시각");
    await p.fill("#delay", "89");
    await state("candidate");
    assert.equal(await txt("time"), "마감 1초 전");
    await p.fill("#delay", "91");
    await state("expired");
    await p.click("#expire");
    await state("candidate");
    assert.equal(await p.inputValue("#delay"), "0");
    await p.fill("#limit", "100001");
    assert.equal(await txt("kept"), "재입고");
    await p.fill("#limit", "99,999");
    await state("invalid");
    await p.click("#jump");
    assert.equal(await active(), "limit");
    await p.fill("#limit", "99999");
    await state("over");
    await p.fill("#limit", "100000");
    await choose("sku", "ITEM-8");
    await state("candidate");
    assert.match(await txt("detail"), /2판의 판매가/);
    await choose("return", 1);
    await state("new");
    await choose("register", 3);
    assert.equal(await p.inputValue("#return"), "3");
    await choose("return", 4);
    await state("wait");
    await p.click("#reset");
    await choose("sku", "ITEM-2");
    await state("quiet");
    await choose("return", 2);
    await state("unknown");
    await p.focus("#open");
    await p.keyboard.press("Enter");
    assert.equal(await active(), "file");
    await p.keyboard.press("Escape");
    assert.equal(await active(), "open");
    await p.click("#open");
    await p.fill("#paste", str.replace('"from":0', '"from":1'));
    await p.click("#load");
    assert.match(await txt("importError"), /첫 판/);
    await state("unknown");
    await suite();
    await p.fill("#paste", JSON.stringify(feeOnly));
    await p.click("#load");
    await state("candidate");
    assert.equal(await txt("kept"), "재할인");
    assert.equal(await txt("diff"), "1행");
    assert.equal(await active(), "headline");
    await p.click("#open");
    const setFile = (buffer) =>
      p.setInputFiles("#file", {
        name: "example.json",
        mimeType: "application/json",
        buffer,
      });
    await setFile(Buffer.from([255, 254, 254]));
    await p.waitForFunction(() =>
      document.getElementById("importError").textContent.includes("UTF-8"),
    );
    assert.equal(await txt("diff"), "1행");
    await setFile(Buffer.from(JSON.stringify(many)));
    await p.waitForSelector("#upload", { state: "hidden" });
    assert.equal(await txt("full"), "128,000행");
    assert.equal(await p.locator("#trail li").count(), 128);
    await state("over");
    await suite();
    await p.click("#open");
    await p.locator("#upload").evaluate((el, body) => {
      const dataTransfer = new DataTransfer();
      dataTransfer.items.add(
        new File([body], "record.json", { type: "application/json" }),
      );
      el.dispatchEvent(
        new DragEvent("drop", {
          dataTransfer,
          bubbles: true,
          cancelable: true,
        }),
      );
    }, str);
    await p.waitForSelector("#upload", { state: "hidden" });
    assert.equal(await txt("kept"), "재할인");
    assert.equal(await p.inputValue("#sku"), "ITEM-0");
    await p.click("#open");
    await p.click("#sample");
    assert.equal(await p.inputValue("#sku"), "ITEM-3");
    await p.fill("#limit", "99999");
    await p.reload();
    await state("candidate");
    assert.equal(await p.inputValue("#limit"), "100000");
    assert.deepEqual(errors, []);
    console.log(
      "Chromium",
      browser.version(),
      count,
      "layouts, keyboard, selection, replay, gap recovery, cancel, expiry, file, drop, paste, reload and no external requests.",
    );
  } finally {
    await browser.close();
  }
}
