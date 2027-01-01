"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const { pathToFileURL } = require("node:url");
const file = path.resolve(__dirname, "../docs/renew-firstdesk.ko.html");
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
  html.match(/<script id="model">([\s\S]*?)<\/script>/)[1] +
    "\nthis.bounds=BOUNDS;",
  model,
  { timeout: 2000 },
);
const plain = (x) => JSON.parse(JSON.stringify(x));
const pages = plain(model.sample());
const boards = pages.map((r) => model.parseText(JSON.stringify(r)));
const intents = ["either", "discount", "restock"];
function cases() {
  const result = [];
  for (const item of pages[0]) {
    const trail = model.sequence(boards, item.sku);
    for (const limit of [1, 99999, 100000, 100001, 100002, 1999999999])
      for (const delay of [0, 1, 89, 90, 91])
        for (const intent of intents) {
          const view = model.inspect(trail, {
            ...model.defaults(),
            limit,
            delay,
            intent,
          });
          result.push([item.sku, limit, delay, intent, view.reason]);
        }
  }
  return result;
}
if (process.argv.includes("--sample")) {
  process.stdout.write(JSON.stringify(pages));
  return;
}
if (process.argv.includes("--cases")) {
  for (const row of cases()) console.log(JSON.stringify(row));
  return;
}

new vm.Script(html.match(/<script>([\s\S]*?)<\/script>/)[1]);
assert.equal(cases().length, 720);
assert.equal(JSON.stringify(model.sample()), JSON.stringify(pages));
const sku = "ITEM-3",
  S = model.defaults();
assert.deepEqual(plain(model.sequence(boards, sku).map((r) => r.stock)), [
  "in",
  "out",
  "in",
  "in",
]);
assert.deepEqual(plain(model.sequence(boards, "ITEM-2").map((r) => r.stock)), [
  "in",
  "unknown",
  "unknown",
  "in",
]);
assert.equal(model.inspect(model.sequence(boards, sku), S).reason, "both");
assert.equal(
  model.inspect(model.sequence(boards, "ITEM-1"), S).reason,
  "restock",
);
assert.equal(
  model.inspect(model.sequence(boards, "ITEM-0"), S).reason,
  "discount",
);
for (const i of [2, 4, 5, 6, 7])
  assert.equal(
    model.inspect(model.sequence(boards, "ITEM-" + i), S).reason,
    null,
  );
assert.equal(
  model.inspect(model.sequence(boards, "ITEM-0"), { ...S, limit: 100001 })
    .reason,
  null,
);
const bundle = model.importLists(JSON.stringify(pages), "sample", 7577);
assert.equal(bundle.length, 4);
assert.equal(bundle[0].file, bundle[3].file);
assert.equal(
  model.inspect(
    model.sequence(
      bundle.map((p) => p.data),
      sku,
    ),
    S,
  ).reason,
  "both",
);
const x = pages[0][3],
  y = pages[0][4];
let rejected = 0;
const badText = [
  "",
  " ",
  "null",
  "true",
  "{}",
  "7",
  "[1",
  "][",
  '{"a":1}',
  "[".repeat(50) + "]".repeat(50),
  '[{"A":"x","A":1}]',
  '[{"id":6,"\\u0069d":9}]',
  JSON.stringify(Array(1001).fill(x)),
  " ".repeat(model.bounds.size + 1),
];
for (const raw of badText) {
  assert.throws(() => model.parseText(raw));
  rejected++;
}
const unsupported = [];
for (const field of [
  "sku",
  "type",
  "is_in_stock",
  "id",
  "prices",
  "is_password_protected",
  "is_purchasable",
  "has_options",
  "is_on_backorder",
]) {
  const keys = { ...x };
  delete keys[field];
  unsupported.push(keys);
  for (const value of [null, {}, [], "", "1", 1])
    unsupported.push({ ...x, [field]: value });
}
unsupported.push(
  null,
  false,
  [],
  {},
  1,
  { ...x, sku: " " },
  { ...x, sku: "ITEM-99" },
  { ...x, id: 105 },
  { ...x, sku: "a".repeat(49) },
  ...[
    "0",
    "1.0",
    "01",
    "-1",
    "001",
    "₩100",
    "1000000000",
    null,
    {},
    95,
    ["95000"],
  ].map((price) => ({ ...x, prices: { ...x.prices, price } })),
  { ...x, prices: { ...x.prices, currency_code: "USD" } },
  { ...x, prices: { ...x.prices, currency_minor_unit: "0" } },
);
for (const row of unsupported) {
  const doc = model.build([row, y]);
  assert.equal(
    model.entry(doc, x.sku, x.id).stock,
    "unknown",
    JSON.stringify(row),
  );
  assert.equal(model.entry(doc, y.sku, y.id).stock, "in");
  rejected++;
}
for (const peer of [
  x,
  { ...x, id: 102 },
  { ...x, sku: "duplicate" },
  { ...x, id: 0 },
  { ...x, sku: null },
]) {
  const doc = model.build([peer, x, y]);
  assert.equal(model.entry(doc, x.sku, x.id).stock, "unknown");
  assert.equal(model.entry(doc, y.sku, y.id).stock, "in");
  rejected++;
}
const stockPaths = [
  { id: 103, sku, stock: "out", price: null },
  { id: 103, sku, stock: "unknown", price: null },
  ...[94999, 95000, 95001].map((price) => ({
    id: 103,
    sku,
    stock: "in",
    price,
  })),
];
const tally = {
  tested: 0,
  discount: 0,
  restock: 0,
  both: 0,
  missingAsOut: 0,
  falseRestocks: 0,
};
for (let start = 2; start < 5; start++)
  for (let n = 0; n < 625; n++) {
    const values = [
      start,
      n % 5,
      Math.floor(n / 5) % 5,
      Math.floor(n / 25) % 5,
      Math.floor(n / 125),
    ];
    const trail = values.map((v) => stockPaths[v]);
    for (const fee of [0, 5000, 5001])
      for (const limit of [94999, 95000, 99999, 100000, 100001])
        for (const intent of intents)
          for (const mismatch of [true, false])
            for (const cancelled of [true, false])
              for (const delay of [79, 80]) {
                const actual = model.inspect(trail, {
                  ...S,
                  fee,
                  limit,
                  intent,
                  mismatch,
                  cancelled,
                  delay,
                });
                const prior = values.slice(0, -1),
                  now = values[4],
                  possible =
                    now >= 2 &&
                    94997 + now + fee <= limit &&
                    !cancelled &&
                    delay < 80;
                const high =
                  intent !== "restock" &&
                  prior.some((v) => v >= 2 && 94997 + v + fee > limit);
                const out = intent !== "discount" && prior.includes(0);
                const expected =
                  possible && !mismatch
                    ? high
                      ? out
                        ? "both"
                        : "discount"
                      : out
                        ? "restock"
                        : null
                    : null;
                assert.equal(actual.cart, possible && (high || out));
                assert.equal(actual.reason, expected);
                if (expected) tally[expected]++;
                if (
                  possible &&
                  intent === "restock" &&
                  !mismatch &&
                  (prior.includes(1) || out)
                ) {
                  tally.missingAsOut++;
                  if (!out) tally.falseRestocks++;
                }
                tally.tested++;
              }
  }
assert.equal(tally.tested, 675000);
assert(tally.falseRestocks > 0);
console.log("FirstDesk", JSON.stringify({ rejected, ...tally }));
if (!process.argv.includes("--data-only"))
  live().catch((error) => {
    console.error(error);
    process.exitCode = 1;
  });

async function live() {
  const { chromium } = require("playwright");
  const b = await chromium.launch({ args: ["--disable-gpu"] });
  try {
    const context = await b.newContext({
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
    p.setDefaultTimeout(4500);
    await p.goto(url);
    const state = async (expected) =>
      assert.equal(await p.getAttribute("#console", "data-state"), expected);
    const text = async (id) => p.textContent("#" + id);
    let count = 0;
    async function layout() {
      const info = await p.evaluate(() => ({
        width: innerWidth,
        overflow: document.documentElement.scrollWidth - innerWidth,
        clipped: [
          ...document.querySelectorAll(
            "button,summary,p,dt,dd,.console>*,h1,h2,h3,.panel,.plate,fieldset,.sourceline,label",
          ),
        ]
          .filter((n) => n.clientWidth && n.scrollWidth - n.clientWidth > 2)
          .map((n) => [
            n.tagName,
            n.id,
            n.className,
            n.textContent.trim().slice(0, 36),
            n.scrollWidth,
            n.clientWidth,
          ]),
        tiny: [
          ...document.querySelectorAll(
            "button,summary,select,.check,.intent span",
          ),
        ]
          .filter((n) => n.offsetWidth && n.offsetHeight < 44)
          .map((n) => [n.tagName, n.textContent, n.offsetHeight]),
      }));
      assert.deepEqual(
        info,
        { width: info.width, overflow: 0, clipped: [], tiny: [] },
        JSON.stringify(info),
      );
      count++;
    }
    async function submit() {
      await p.focus("#register");
      await p.keyboard.press("Enter");
    }
    const sizes = [
      320, 360, 375, 390, 412, 540, 610, 740, 790, 834, 900, 960, 1024, 1190,
      1440,
    ];
    async function suite() {
      for (const width of sizes) {
        await p.setViewportSize({ width, height: 780 });
        await layout();
      }
    }
    await suite();
    await p.focus("#register");
    await p.keyboard.press("Enter");
    await state("shown");
    assert.equal(
      await p.evaluate(() => document.activeElement.id),
      "previewTitle",
    );
    assert.match(await text("headline"), /재입고와 재할인/);
    assert.match(await text("timelineIntro"), /2030-03-18 02:47:10/);
    assert.equal(await p.locator(".plate[aria-pressed=true]").count(), 1);
    await suite();
    await p.click("#prev");
    await state("above");
    await p.click('[data-plate="1"]');
    await state("out");
    assert.equal(
      await p.evaluate(() => document.activeElement.dataset.plate),
      "1",
    );
    await p.click("#prev");
    await state("waiting");
    await p.click("#last");
    await state("shown");
    await p.click("#tooLate");
    await state("expired");
    await p.fill("#delay", "89");
    await state("shown");
    await p.check("#mismatch");
    await state("mismatch");
    await p.fill("#delay", "-");
    await state("invalid");
    await p.click("#cancel");
    await state("cancelled");
    assert.equal(await p.isVisible("#controls"), false);
    await p.click("#edit");
    assert.equal(await p.evaluate(() => document.activeElement.id), "select");
    await p.fill("#limit", "99,999");
    await submit();
    await state("setup");
    assert.match(await text("formError"), /한도/);
    await p.fill("#limit", "99999");
    await submit();
    await state("above");
    await p.click("#edit");
    await p.click("#timePanel summary");
    await p.fill("#until", "2030-03-18T02:46:40");
    await submit();
    assert.match(await text("formError"), /마감/);
    await p.click("#reset");
    await p.selectOption("#select", "ITEM-2");
    await p.check('input[value="restock"]');
    await submit();
    await state("quiet");
    await p.click("#prev");
    await state("unknown");
    assert.match(await text("explain"), /목록에 없음/);
    await p.click("#edit");
    await p.selectOption("#select", "ITEM-1");
    await submit();
    await state("shown");
    assert.match(await text("stamp"), /재입고/);
    await p.click("#edit");
    await p.selectOption("#select", "ITEM-0");
    await p.check('input[value="discount"]');
    await p.fill("#limit", "100001");
    await submit();
    await state("quiet");
    await p.click("#openImport");
    await suite();
    const files = pages.map((data, i) => ({
      name: "board-" + i + ".json",
      mimeType: "application/json",
      buffer: Buffer.from(JSON.stringify(data)),
    }));
    async function put(arr) {
      await p.setInputFiles("#files", arr);
      await p.waitForFunction(
        () =>
          !document.getElementById("pick").disabled &&
          (document.getElementById("loadError").textContent ||
            document.querySelector("#queue li")),
      );
    }
    await put([files[0], { ...files[1], buffer: Buffer.from("[") }]);
    assert.equal(await p.locator("#queue li").count(), 0);
    await state("quiet");
    await put([files[0], files[2], files[1], files[3]]);
    await p.click('button[aria-label="2번째 파일 아래로"]');
    assert.match(
      await text("queue"),
      /1\. board-0[\s\S]*2\. board-1[\s\S]*3\. board-2/,
    );
    await p.click('button[aria-label="4번째 파일 제거"]');
    await p.click('button[aria-label="3번째 파일 제거"]');
    await p.click('button[aria-label="2번째 파일 제거"]');
    await p.click("#replace");
    await state("setup");
    assert.equal(await p.isVisible("#start"), true);
    assert.equal(await p.locator("#select option").count(), 8);
    await p.selectOption("#select", "ITEM-3");
    await suite();
    await submit();
    await state("waiting");
    await p.click("#more");
    await put(files.slice(1));
    await p.click("#append");
    await state("shown");
    assert.match(await text("stamp"), /재입고와 재할인/);
    await p.click("#openImport");
    await p.click("#paste summary");
    await p.fill("#json", "[]");
    await p.click("#pasteBtn");
    await p.click("#replace");
    assert.match(await text("loadError"), /첫 목록/);
    await state("shown");
    await p.click("#append");
    await state("unknown");
    await p.click("#more");
    await p.fill("#json", '[{"id":1,"id":2}]');
    await p.click("#pasteBtn");
    assert.match(await text("loadError"), /필드/);
    const malicious = {
      ...x,
      name: "<img src=x onerror=alert(1)>" + "A".repeat(44),
      sku: "X".repeat(48),
    };
    const bad = { ...x, id: 100, sku: "-bad", type: "variable" };
    const list = [malicious, bad];
    await p.evaluate((str) => {
      const drop = new DataTransfer();
      drop.items.add(
        new File([str], "a-long-file-name-".repeat(7) + ".json", {
          type: "application/json",
        }),
      );
      document
        .getElementById("drop")
        .dispatchEvent(
          new DragEvent("drop", { dataTransfer: drop, bubbles: true }),
        );
    }, JSON.stringify(list));
    await p.waitForSelector("#queue li");
    await p.setViewportSize({ width: 320, height: 780 });
    await layout();
    await p.click("#replace");
    await layout();
    assert.equal(await p.locator("#select option").count(), 1);
    await submit();
    await state("waiting");
    assert.equal(await p.locator("img").count(), 0);
    await layout();
    await p.click("#more");
    await p.fill(
      "#json",
      JSON.stringify([malicious, { ...malicious, id: 12 }]),
    );
    await p.click("#pasteBtn");
    await p.click("#append");
    await state("unknown");
    assert.match(await text("explain"), /중복/);
    await p.click("#more");
    await p.fill(
      "#json",
      JSON.stringify([{ ...malicious, sku: "replacement" }]),
    );
    await p.click("#pasteBtn");
    await p.click("#append");
    await state("unknown");
    assert.match(await text("explain"), /불일치/);
    await p.click("#more");
    await put([{ ...files[0], buffer: Buffer.from([0xff, 0xff]) }]);
    assert.match(await text("loadError"), /UTF-8/);
    await put([
      { ...files[0], buffer: Buffer.from(JSON.stringify(Array(129).fill([]))) },
    ]);
    assert.match(await text("loadError"), /128판/);
    await put([{ ...files[0], buffer: Buffer.from(JSON.stringify(pages)) }]);
    assert.equal(await p.locator("#queue li").count(), 4);
    await p.click("#replace");
    await p.selectOption("#select", "ITEM-3");
    await submit();
    await state("shown");
    assert.match(await text("stamp"), /재입고와 재할인/);
    await p.reload();
    await state("setup");
    assert.equal(await text("source"), "예시 매장");
    assert.deepEqual(errors, []);
    console.log(
      "Chromium",
      b.version(),
      count,
      "layouts, keyboard, consent, deadline, pricing, data queue, file ordering, drop, paste, append, missing and ambiguous identity, unsupported sibling, UTF-8, reload and no external requests.",
    );
  } finally {
    await b.close();
  }
}
