"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const { pathToFileURL } = require("node:url");
const file = path.resolve(__dirname, "../docs/renew-firstbasket.ko.html");
const html = fs.readFileSync(file, "utf8");
assert.match(
  html,
  /default-src 'none';.*connect-src 'none';.*form-action 'none'/,
);
assert.doesNotMatch(
  html,
  /\b(?:fetch|WebSocket|sendBeacon|XMLHttpRequest|localStorage|eval|innerHTML|outerHTML|indexedDB|sessionStorage|EventSource|Notification|document\.write)\b|<iframe|<img |https?:\/\//i,
);
const model = { TextEncoder };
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

const defaults = { limit: 110000, delay: 0, intent: "either", register: 1 };
const chosen = (...ids) => ids.map((i) => "ITEM-" + i);
function trials() {
  const result = [];
  const packs = [];
  for (let i = 0; i < 9; i++)
    for (let j = i + 1; j < 10; j++) packs.push([i, j]);
  packs.push([6, 7, 8]);
  for (let n = 3; n <= 10; n++)
    packs.push(Array.from({ length: n }, (_, j) => j));
  for (const ids of packs) {
    const names = chosen(...ids);
    const trail = model.sequence(board, names);
    for (const limit of [1, 109999, 110000, 110001, 10999999999])
      for (const delay of [0, 89, 90])
        for (const intent of intents)
          for (const register of [1, 2, 3, 4]) {
            const view = model.inspect(trail, sample.until, {
              limit,
              delay,
              intent,
              register,
            });
            result.push([names, limit, delay, intent, register, view.reason]);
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
    path.resolve(__dirname, "../examples/renew-firstbasket/board.json"),
    "utf8",
  ),
);

assert.equal(trials().length, 9720);
assert.equal(board.catalog.size, 10);
assert.equal(board.full, 40);
assert.equal(board.edits, 23);
function check(ids, args = {}) {
  return model.inspect(model.sequence(board, chosen(...ids)), sample.until, {
    ...defaults,
    ...args,
  });
}
const receipt = plain(model.sequence(board, chosen(0, 1)));
assert.deepEqual(
  receipt.map((r) => r.total),
  [110000, 114999, null, 110000],
);
assert.deepEqual(
  receipt.map((r) => r.separate),
  [120000, 119999, null, 120000],
);
assert.equal(check([0, 1]).reason, "both");
assert.equal(check([0, 1], { limit: 114999 }).reason, "restock");
assert.equal(check([0, 1], { back: 2 }).state, "over");
assert.equal(check([0, 1], { back: 3 }).state, "out");
assert.equal(check([0, 1], { register: 3 }).state, "anchor");
assert.equal(check([0, 1], { register: 2 }).ends, "discount");
assert.equal(check([2, 3]).reason, "discount");
assert.equal(check([4, 5]).reason, "discount");
assert.equal(check([6, 7, 8]).reason, "discount");
assert.equal(check([6, 9]).reason, "restock");
assert.equal(check([6, 9], { intent: "discount" }).reason, null);
assert.equal(check([6, 9], { back: 2 }).state, "out");
assert.equal(check([6, 9], { register: 2 }).reason, null);
assert.equal(check([6, 7], { back: 2 }).state, "unknown");
assert.equal(check([6, 7]).reason, null);
assert.equal(check([0, 1], { delay: 90 }).state, "expired");
assert.equal(check([0, 1], { delay: 89 }).reason, "both");
for (const cart of ["higher", "other", "error"])
  assert.equal(check([0, 1], { cart }).state, "cart");
assert.equal(check([0, 1], { cancel: true }).reason, null);
for (const ids of [
  [],
  [0],
  [0, 0],
  [0, 10],
  [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10],
])
  assert.throws(() => check(ids));
for (const k of [
  { register: 5 },
  { intent: "all" },
  { delay: -1 },
  { limit: 11000000000 },
  { limit: 0 },
  { back: 0 },
  { back: 2, register: 4 },
])
  assert.throws(() => check([0, 1], k));
let rejected = 0;
function reject(raw) {
  assert.throws(() => model.parse(raw), raw.slice(-100));
  rejected++;
}
for (const raw of [
  "",
  " ",
  "null",
  "{}",
  str.replace('"to":4', '"to":4.0'),
  str.replace('"to":4', '"to":4e0'),
  str.replace('"to":4', '"to":4,"to":4'),
  str.replace('"to":4', '"to":4,"t\\u006f":4'),
  str.replace("110000", "110000.0000000000000000000000001"),
  str.repeat(2),
  str + " ".repeat(16 * 1024 * 1024 + 1),
  '{"x":' + "[".repeat(500) + "]".repeat(500) + "}",
  "{broken",
  str.replace("60000", '"60000"'),
  str.replace("1900000000", "true"),
])
  reject(raw);
for (const mutate of [
  (d) => {
    d.extra = 1;
  },
  (d) => {
    d.from = 2;
    d.base = "x";
  },
  (d) => {
    d.from = 1;
  },
  (d) => {
    d.frames.pop();
  },
  (d) => {
    d.frames[1][0] = 3;
  },
  (d) => {
    d.frames[1][1] = d.frames[0][1] - 1;
  },
  (d) => {
    d.frames[0][4] = [];
  },
  (d) => {
    d.frames[0][4].reverse();
  },
  (d) => {
    d.frames[0][4][0][1] = "ITEM-1";
  },
  (d) => {
    d.frames[0][4][1][0] = 100;
  },
  (d) => {
    d.frames[0][4][0][2] = null;
  },
  (d) => {
    d.frames[1][4][0][2] = 60000;
  },
  (d) => {
    d.frames[1][4][0][1] = "new";
  },
  (d) => {
    d.frames[1][4].push([110, "ITEM-9", 500]);
  },
  (d) => {
    d.frames[1][4].push([109, "ITEM-9", 500]);
  },
  (d) => {
    d.frames[0].push("extra");
  },
  (d) => {
    d.until = d.frames.at(-1)[1];
  },
  (d) => {
    d.frames[0][4][0].push("extra");
  },
  (d) => {
    d.frames[0][4] = Array.from({ length: 1001 }, (_, i) => [
      i + 1,
      "k" + i,
      99,
    ]);
  },
  (d) => {
    d.frames[0][4] = Array.from({ length: 1000 }, (_, i) => [
      i + 1,
      "k" + i,
      99,
    ]);
    d.frames[1][4] = [[1001, "new", 55]];
  },
  (d) => {
    d.frames = Array.from({ length: 129 }, (_, i) => [
      i + 1,
      1,
      0,
      1,
      i
        ? []
        : [
            [1, "s", 1],
            [2, "t", 1],
          ],
    ]);
    d.to = 129;
  },
  (d) => {
    d.frames = [[1, 1, 0, 1, [[1, "s", 1]]]];
    d.to = 1;
  },
]) {
  const doc = plain(sample);
  mutate(doc);
  reject(JSON.stringify(doc));
}
for (const k of Object.keys(sample)) {
  const d = plain(sample);
  delete d[k];
  reject(JSON.stringify(d));
  for (const bad of [null, 0.1, {}, [], true, "", "a".repeat(49), -1])
    reject(JSON.stringify({ ...sample, [k]: bad }));
}
for (const i of [0, 1, 2, 3]) {
  for (const bad of [
    "",
    false,
    null,
    0.1,
    {},
    [],
    i === 2 ? 1000000000 : i === 3 ? 10000000000 : 0,
  ]) {
    const d = plain(sample);
    d.frames[0][i] = bad;
    reject(JSON.stringify(d));
  }
}
for (const i of [0, 1, 2])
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
    d.frames[0][4][0][i] = bad;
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
  "11000000000",
  "1e3",
  "",
]) {
  assert.equal(model.whole(v, 1, 10999999999), null);
  rejected++;
}
assert.equal(model.whole("10999999999", 1, 10999999999), 10999999999);
const key = (k) => "K".repeat(44) + String(k).padStart(4, "0");
const many = {
  ...sample,
  shop: "s".repeat(48),
  series: "a".repeat(48),
  to: 128,
  frames: Array.from({ length: 128 }, (_, i) => [
    i + 1,
    1,
    999999999,
    9999999999,
    i ? [] : Array.from({ length: 1000 }, (_, k) => [k + 1, key(k), 999999999]),
  ]),
};
const max = model.parse(JSON.stringify(many));
assert.equal(max.full, 128000);
assert.equal(
  model.sequence(
    max,
    Array.from({ length: 10 }, (_, i) => key(i)),
  )[127].total,
  10999999989,
);
const feeOnly = {
  ...sample,
  to: 3,
  frames: [
    [
      1,
      1,
      5000,
      110000,
      [
        [1, "A", 60000],
        [2, "B", 50000],
      ],
    ],
    [2, 2, 5000, 110001, []],
    [3, 3, 5000, 110000, []],
  ],
};
const feeTrail = model.sequence(model.parse(JSON.stringify(feeOnly)), [
  "A",
  "B",
]);
assert.equal(
  model.inspect(feeTrail, feeOnly.until, defaults).reason,
  "discount",
);
assert.equal(model.inspect(feeTrail, feeOnly.until, defaults).ends, null);

// Enumerate two real price slots and shipping terms, then compare the rendered
// model with an independent calculation over the full, uncompressed rows.
const tally = {
  runs: 0,
  tests: 0,
  candidates: 0,
  ends: 0,
  missed: 0,
  partial: 0,
  discount: 0,
  restock: 0,
  both: 0,
};
const pair = (x) => [
  [null, 0, 59999, 60000, 60001][x % 5],
  [null, 0, 49999, 50000, 50001][Math.floor(x / 5)],
];
for (let i = 0; i < 25; i++)
  for (let j = 0; j < 25; j++)
    for (const final of [
      [60000, 50000],
      [59999, 50000],
      [60001, 50000],
      [0, 50000],
      [null, 50000],
    ])
      for (const shift of [false, true]) {
        const prices = [[60000, 50000], pair(i), pair(j), final];
        const fees = shift ? [5000, 0, 5001, 5000] : [5000, 5000, 5000, 5000];
        const limits = shift
          ? [110000, 110001, 109999, 110000]
          : [110000, 110000, 110000, 110000];
        const doc = {
          ...sample,
          until: 14,
          frames: prices.map((row, p) => {
            const edits = [];
            for (let k = 0; k < 2; k++)
              if (!p || prices[p - 1][k] !== row[k])
                edits.push([k + 1, k ? "B" : "A", row[k]]);
            return [p + 1, 10 + p, fees[p], limits[p], edits];
          }),
        };
        const trail = model.sequence(model.validate(doc), ["A", "B"]);
        const totals = prices.map(([a, b], k) =>
          a === 0 || b === 0
            ? 0
            : a === null || b === null
              ? null
              : a + b + (a + b < limits[k] ? fees[k] : 0),
        );
        assert.deepEqual(
          plain(trail.map((t) => (t.state === "out" ? 0 : t.total))),
          totals,
        );
        tally.runs++;
        for (let from = 0; from < 4; from++)
          for (let to = from; to < 4; to++)
            for (const limit of [109999, 110000, 110001])
              for (const intent of intents)
                for (const delay of [0, 4]) {
                  const ready =
                    totals[from] > 0 &&
                    totals[to] > 0 &&
                    totals[to] <= limit &&
                    10 + to + delay < 14;
                  const window = totals.slice(from, to);
                  const high =
                    ready &&
                    intent !== "restock" &&
                    window.some((v) => v > limit);
                  const out =
                    ready && intent !== "discount" && window.includes(0);
                  const expected =
                    high && out
                      ? "both"
                      : high
                        ? "discount"
                        : out
                          ? "restock"
                          : null;
                  const ends =
                    ready && intent !== "restock" && totals[from] > limit
                      ? "discount"
                      : null;
                  const v = model.inspect(trail, doc.until, {
                    limit,
                    intent,
                    delay,
                    register: from + 1,
                    back: to + 1,
                  });
                  assert.equal(v.reason, expected);
                  assert.equal(v.ends, ends);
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
assert.equal(tally.tests, 1125000);
assert.equal(tally.candidates, tally.ends + tally.missed);
console.log("FirstBasket", JSON.stringify({ rejected, ...tally }));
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
    assert.equal(await txt("subtotal"), "110,000원");
    assert.equal(await txt("price"), "110,000원");
    assert.equal(await txt("delivery"), "0원");
    assert.match(await txt("savings"), /10,000원/);
    assert.match(await txt("reversal"), /1원.*4,999원/);
    assert.equal(await p.locator("#items input:checked").count(), 2);
    assert.equal(await p.locator("#trail li").count(), 4);
    await suite();
    await p.focus("#recover");
    await p.keyboard.press("Enter");
    await state("over");
    assert.equal(await txt("price"), "114,999원");
    assert.equal(await txt("delivery"), "5,000원");
    assert.match(await txt("why"), /4,999원/);
    assert.equal(await active(), "headline");
    await p.click("#recover");
    await state("candidate");
    await p.focus("#advance");
    await p.keyboard.press("Enter");
    await state("wait");
    await p.keyboard.press("Enter");
    await state("over");
    await p.keyboard.press("Enter");
    await state("out");
    await p.keyboard.press("Enter");
    await state("candidate");
    await choose("register", 2);
    assert.equal(await txt("ends"), "재할인");
    await choose("register", 3);
    await state("anchor");
    await choose("register", 4);
    await state("wait");
    await choose("register", 1);
    await state("candidate");
    await choose("intent", "restock");
    assert.equal(await txt("kept"), "재입고");
    await choose("intent", "discount");
    assert.equal(await txt("kept"), "재할인");
    await choose("intent", "either");
    await p.check("#cancel");
    await state("cancelled");
    await p.uncheck("#cancel");
    for (const name of ["higher", "other", "error"]) {
      await choose("cart", name);
      await state("cart");
      assert.equal(await txt("kept"), "후보 없음");
    }
    await choose("cart", "ok");
    await state("candidate");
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
    await p.fill("#limit", "114999");
    assert.equal(await txt("kept"), "재입고");
    await p.fill("#limit", "109999");
    await state("over");
    await p.fill("#limit", "1e6");
    await state("invalid");
    await p.click("#jump");
    assert.equal(await active(), "limit");
    await p.click("#reset");
    await p.focus("#items input");
    await p.keyboard.press("Space");
    await state("invalid");
    await p.click("#jump");
    assert.equal(
      await p.evaluate(() => document.activeElement.value),
      "ITEM-0",
    );
    await p.keyboard.press("Space");
    await state("candidate");
    await p.check("#cancel");
    await p.click('#examples button[data-pair="4,5"]');
    await state("cancelled");
    await p.click("#reset");
    await p.focus('#examples button[data-pair="4,5"]');
    await p.keyboard.press("Enter");
    await state("candidate");
    assert.equal(await txt("kept"), "재할인");
    assert.equal(await txt("delivery"), "5,000원");
    await p.click('#examples button[data-pair="6,9"]');
    await state("candidate");
    assert.equal(await txt("kept"), "재입고");
    assert.match(
      await p.locator("#trail li").nth(1).textContent(),
      /다른 상품도 미상/,
    );
    await p.check('#items input[value="ITEM-7"]');
    await p.uncheck('#items input[value="ITEM-9"]');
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
    assert.equal(await txt("full"), "2개");
    assert.equal(await active(), "headline");
    await p.click("#open");
    const setFile = (buffer) =>
      p.setInputFiles("#file", {
        name: "basket.json",
        mimeType: "application/json",
        buffer,
      });
    await setFile(Buffer.from([255, 254, 254]));
    await p.waitForFunction(() =>
      document.getElementById("importError").textContent.includes("UTF-8"),
    );
    assert.equal(await txt("full"), "2개");
    await setFile(Buffer.from(JSON.stringify(many)));
    await p.waitForSelector("#upload", { state: "hidden" });
    assert.equal(await txt("full"), "1,000개");
    assert.equal(await p.locator("#trail li").count(), 128);
    await state("over");
    for (let i = 2; i < 10; i++) await p.locator("#items input").nth(i).check();
    assert.equal(await txt("price"), "10,999,999,989원");
    await p.fill("#limit", "10999999999");
    await state("quiet");
    await p.fill("#query", "0999");
    assert.equal(await p.locator("#items label:visible").count(), 11);
    await p.locator("#items input").nth(999).check();
    await state("invalid");
    await p.locator("#items input").nth(999).uncheck();
    await state("quiet");
    await suite();
    await p.click("#open");
    await p.locator("#upload").evaluate((el, body) => {
      const dt = new DataTransfer();
      dt.items.add(
        new File([body], "record.json", { type: "application/json" }),
      );
      el.dispatchEvent(
        new DragEvent("drop", {
          dataTransfer: dt,
          bubbles: true,
          cancelable: true,
        }),
      );
    }, str);
    await p.waitForSelector("#upload", { state: "hidden" });
    assert.equal(await txt("kept"), "재입고와 재할인");
    await p.click("#open");
    await p.click("#sample");
    assert.equal(await txt("chosen"), "2개 선택");
    await p.fill("#limit", "109999");
    await p.reload();
    await state("candidate");
    assert.equal(await p.inputValue("#limit"), "110000");
    await choose("cart", "higher");
    await suite();
    await p.setViewportSize({ width: 390, height: 780 });
    await p.click("#focusItems");
    assert.equal(
      await p.evaluate(() => document.activeElement.value),
      "ITEM-0",
    );
    assert.deepEqual(errors, []);
    console.log(
      "Chromium",
      browser.version(),
      count,
      "layouts, free-shipping edge, quantity limits, mixed availability, current-cart hold, deadline, cancellation, keyboard, file, paste, drop, invalid record retention, search and no external requests.",
    );
  } finally {
    await browser.close();
  }
}
