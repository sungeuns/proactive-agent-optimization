"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const { pathToFileURL } = require("node:url");
const file = path.resolve(__dirname, "../docs/renew-firststock.ko.html");
const html = fs.readFileSync(file, "utf8");
assert.match(
  html,
  /default-src 'none';.*connect-src 'none';.*form-action 'none'/,
);
assert.doesNotMatch(
  html,
  /\b(?:fetch|WebSocket|sendBeacon|XMLHttpRequest|localStorage|eval|innerHTML|outerHTML|indexedDB|sessionStorage|EventSource|Notification|document\.write)\b|<iframe|<img |https?:\/\//i,
);
const m = {};
vm.runInNewContext(
  html.match(/<script id="model">([\s\S]*?)<\/script>/)[1] +
    "\nthis.bounds=SETTINGS;",
  m,
  { timeout: 2000 },
);
const csv = m.sample();
if (process.argv.includes("--sample")) {
  process.stdout.write(csv);
  return;
}

new vm.Script(html.match(/<script>([\s\S]*?)<\/script>/)[1]);
const plain = (x) => JSON.parse(JSON.stringify(x)),
  fixture = m.parseCSV(csv),
  modes = ["discount", "restock", "either"],
  methods = ["blocked", "current", "partial", "history"];
function decision(d, mode) {
  if (!d.shown) return null;
  if (mode !== "either") return mode;
  return d.out ? (d.high ? "both" : "restock") : "discount";
}
function cases() {
  const result = [];
  for (const sku of fixture.skus)
    for (const limit of [1, 99999, 100000, 100001, 100002, 1999999999])
      for (const delay of [0, 1, 89, 90, 91])
        for (const intent of modes) {
          const out = methods.map((method) =>
            decision(
              m.inspect(
                fixture.records.get(sku),
                { ...m.defaults(), limit },
                intent,
                delay,
                method,
                fixture.blocked,
              ),
              intent,
            ),
          );
          result.push([sku, limit, delay, intent, ...out]);
        }
  return result;
}
if (process.argv.includes("--cases")) {
  for (const row of cases()) console.log(JSON.stringify(row));
  return;
}

const header = "seq,at,sku,price,shipping,until,stock\n";
assert.equal(Buffer.byteLength(csv), 1434);
assert.equal(cases().length, 720);
assert.equal(m.exportCSV(fixture), csv);
assert.equal(fixture.board, 4);
assert.equal(fixture.skus.length, 8);
assert.deepEqual(plain(fixture.blocked), [false, true, true, true]);
const shape = ["========", "+o?o=++=", "==?+=+=o", "=====+o?"];
for (let seq = 0; seq < 4; seq++)
  for (let k = 0; k < 8; k++) {
    const c = shape[seq][k],
      price = c === "=" ? 95000 : c === "+" ? 95001 : null,
      stock = c === "o" ? "out" : c === "?" ? "unknown" : "in";
    assert.deepEqual(plain(fixture.records.get("ITEM-" + k)[seq]), {
      seq: seq + 1,
      at: 1900000000 + seq * 10,
      price,
      shipping: price ? 5000 : null,
      total: price ? 5000 + price : null,
      stock,
      until: 1900000120,
    });
  }
const checks = (mode = "either", overrides = {}, delay = 0) => {
  const settings = new Map(
    fixture.skus.map((s) => [s, { ...m.defaults(), ...overrides[s] }]),
  );
  const model = m.compare(fixture, settings, mode, delay);
  return plain(model.summary).map((x) => [x.cart, x.shown]);
};
assert.deepEqual(checks(), [
  [0, 0],
  [0, 0],
  [2, 2],
  [3, 3],
]);
assert.deepEqual(checks("discount"), [
  [0, 0],
  [0, 0],
  [2, 2],
  [2, 2],
]);
assert.deepEqual(checks("restock"), [
  [0, 0],
  [0, 0],
  [0, 0],
  [2, 2],
]);
assert.deepEqual(
  checks("either", {
    "ITEM-1": { mismatch: true },
    "ITEM-0": { consent: false },
  }),
  [
    [0, 0],
    [0, 0],
    [1, 1],
    [2, 1],
  ],
);
assert.deepEqual(checks("either", {}, 90), [
  [0, 0],
  [0, 0],
  [0, 0],
  [0, 0],
]);
const edge =
  header +
  "1,1,__proto__,,,30,out\n1,1,constructor,2,3,30,in\n2,2,constructor,1,1,5,in\n2,2,__proto__,1,0,30,in";
const parsed = m.parseCSV("\uFEFF" + edge.replaceAll("\n", "\r\n"));
assert.deepEqual(plain(parsed.skus), ["__proto__", "constructor"]);
assert.deepEqual(plain(parsed.blocked), [true, false]);
for (const method of methods) {
  for (const [key, desired] of [
    ["constructor", "discount"],
    ["__proto__", "restock"],
  ]) {
    const event = m.inspect(
      parsed.records.get(key),
      { ...m.defaults(), limit: 2 },
      "either",
      0,
      method,
      parsed.blocked,
    );
    assert.equal(decision(event, "either"), desired);
  }
}
const sku48 = "X".repeat(48);
const maxCSV =
  header +
  "1,1," +
  sku48 +
  ",999999999,999999999,4102444800,in\n2,2," +
  sku48 +
  ",1,0,4102444800,in";
assert.equal(m.parseCSV(maxCSV).records.get(sku48)[0].total, 1999999998);
const gen = (n, b) =>
  header +
  Array.from({ length: b }, (_, s) =>
    Array.from({ length: n }, (_, k) =>
      [s + 1, s + 1, "x" + k, 1, 0, s + 2, "in"].join(","),
    ).join("\n"),
  ).join("\n");
const widest = gen(1000, 50),
  longest = gen(1, 128);
assert.equal(m.parseCSV(widest).records.size, 1000);
assert.equal(m.parseCSV(longest).records.get("x0").length, 128);
const malformed = [
  "",
  header,
  "\uFEFF\uFEFF" + csv,
  csv.replace("shipping,until", "until,shipping"),
  csv.replace("sku", "SKU"),
  csv + "\n",
  header + "\n1,2,d,2,0,4,in",
  csv.replace("ITEM-1", "ITEM-0"),
  edge.replace("2,2,constructor", "2,2,x"),
  edge.split("\n").slice(0, -1).join("\n"),
  edge.replace("2,2,constructor", "3,2,constructor"),
  edge.replaceAll("1,1,", "1,3,"),
  edge.replace("1,1,constructor", "1,2,constructor"),
  edge.replace("2,2,constructor", "2,2,__proto__"),
  gen(1001, 1),
  gen(1, 129),
  widest + "\n51,51,x0,1,0,52,in",
  "a".repeat(m.bounds.bytes + 1),
  header + "1,1,x,,,9,in",
  header + "1,1,x,,,9,",
  header + "1,1,x,0,0,9,out",
  header + "1,1,x,,0,9,unknown",
  header + "1,1,x,1,,9,out",
  header + "1,1,x,,,9,unknown,",
  header + "1,1,z,,,2,out\n1,1,y,,,2,out\n2,2,z,,,3,out\n3,3,z,,,4,unknown",
];
for (const [i, values] of [
  [0, ["", "01", "0", "1.2", "2", "129", "1e0"]],
  [1, ["", "01", "0", "3", "+1", "-1", "1.0", " 1", "1 ", "1e0"]],
  [
    2,
    [
      "",
      "a,b",
      "a\rb",
      "한글",
      "<details>",
      "=A",
      "a.b",
      " /",
      '"a"',
      "a b",
      "z".repeat(49),
    ],
  ],
  [3, ["", "-1", "0", "10.0", "01", "1e1", "1000000000", "NaN"]],
  [4, ["", "1.1", "-1", "00", "1000000000"]],
  [5, ["", "1", "0", "4102444801", "3\r", "2,", "2\t", "2\u0000"]],
  [6, ["in\r", "OUT", "IN", "iN", "backorder", " out", "unknown", "out", ""]],
]) {
  for (const value of values) {
    const cols = ["1", "1", "Ab_1-a", "1", "0", "2", "in"];
    cols[i] = value;
    malformed.push(header + cols.join(","));
  }
}
for (const raw of malformed)
  assert.throws(() => m.parseCSV(raw), undefined, raw.slice(-95));
for (const v of [
  undefined,
  NaN,
  Infinity,
  -1,
  1.2,
  1999999999 + 1,
  {},
  false,
  "99",
]) {
  const trail = fixture.records.get("ITEM-3");
  const inspect = (patch, mode = "either", delay = 0, method = "history") =>
    m.inspect(
      trail,
      { ...m.defaults(), ...patch },
      mode,
      delay,
      method,
      fixture.blocked,
    );
  assert.throws(() => inspect({ limit: v }));
  if (v !== false) {
    assert.throws(() => inspect({ consent: v }));
    assert.throws(() => inspect({ mismatch: v }));
  }
  if (v !== undefined) {
    assert.throws(() => inspect({}, v));
    assert.throws(() => inspect({}, "either", 0, v));
    if (v !== 2000000000) assert.throws(() => inspect({}, "either", v));
  }
}
const totals = { blocked: 0, current: 0, partial: 0, history: 0 };
let trials = 0,
  both = 0,
  missingRestock = 0,
  ambiguity = 0;
const byMode = Object.fromEntries(
  modes.map((k) => [k, { truth: 0, selected: 0, false: 0, miss: 0 }]),
);
for (let n = 0; n < 5 ** 6; n++) {
  // Unavailable, unknown, and three different in-stock totals on each edition.
  const path = Array.from({ length: 6 }, (_, i) => Math.floor(n / 5 ** i) % 5);
  const trail = path.map((v, i) => ({
    seq: i + 1,
    at: i + 1,
    stock: v === 0 ? "out" : v === 1 ? "unknown" : "in",
    total: v > 1 ? v : null,
    until: 8,
  }));
  const base = path[0],
    now = path[5];
  for (const limit of [2, 3, 4])
    for (const intent of modes)
      for (const siblingMissing of [false, true]) {
        const absent = path.map((v, i) => v < 2 || (i === 5 && siblingMissing));
        const match = (prior) => {
          if (now < 2 || now > limit) return null;
          const d = intent !== "restock" && Math.max(...prior) > limit;
          const r = intent !== "discount" && prior.includes(0);
          return d && r ? "both" : d ? "discount" : r ? "restock" : null;
        };
        const full = match(path.slice(0, -1));
        const expected = [
          absent[5] ? null : full,
          match([base]),
          match([base, ...path.slice(1, -1).filter((v) => v >= 2)]),
          full,
        ];
        for (const [i, method] of methods.entries()) {
          const r = m.inspect(
            trail,
            { ...m.defaults(), limit },
            intent,
            0,
            method,
            absent,
          );
          assert.equal(decision(r, intent), expected[i]);
          assert.equal(r.cart, r.shown);
          totals[method] += r.shown;
          trials++;
        }
        if (!siblingMissing) {
          const measure = byMode[intent],
            naive = match([
              base,
              ...path.slice(1, -1).map((v) => (v === 1 ? 0 : v)),
            ]);
          measure.truth += Number(!!full);
          measure.selected += Number(!!naive);
          measure.false += Number(!!naive && !full);
          measure.miss += Number(!naive && !!full);
        }
        if (!siblingMissing && intent === "either") {
          if (full === "both") both++;
          if (full === "restock" && !expected[2]) missingRestock++;
          if (!full && now >= 2 && now <= limit && path.includes(1))
            ambiguity++;
        }
      }
}
let boundaries = 0;
for (const intent of modes)
  for (const consent of [true, false])
    for (const mismatch of [true, false])
      for (const delay of [0, 89, 90, 91, 4102444800])
        for (const limit of [99999, 100000, 100001]) {
          const r = m.inspect(
            fixture.records.get("ITEM-3"),
            { consent, mismatch, limit },
            intent,
            delay,
            "history",
            fixture.blocked,
          );
          const cart =
            consent &&
            delay < 90 &&
            limit >= 100000 &&
            (intent !== "discount" || limit < 100001);
          assert.equal(r.cart, Number(cart));
          assert.equal(r.shown, Number(cart && !mismatch));
          boundaries++;
        }
assert.equal(trials, 1125000);
assert.equal(boundaries, 180);
for (const stats of Object.values(byMode)) {
  assert.equal(stats.miss, 0);
  assert.equal(stats.truth + stats.false, stats.selected);
}
assert.equal(byMode.discount.false, 0);
assert(byMode.restock.false > 0 && byMode.either.false > 0);
console.log(
  "FirstStock",
  JSON.stringify({
    trials,
    totals,
    both,
    missingRestock,
    ambiguity,
    boundaries,
    rejected: malformed.length,
    byMode,
  }),
);
if (!process.argv.includes("--data-only")) {
  live().catch((e) => {
    console.error(e);
    process.exitCode = 1;
  });
}
async function live() {
  const { chromium } = require("playwright");
  const browser = await chromium.launch({ args: ["--disable-gpu"] });
  try {
    const context = await browser.newContext({
      locale: "ko-KR",
      offline: true,
      serviceWorkers: "block",
      acceptDownloads: true,
      timezoneId: "America/New_York",
    });
    const url = pathToFileURL(file).href,
      errors = [];
    context.on("request", (r) => {
      if (r.url() !== url) errors.push(r.url());
    });
    await context.route("**/*", (r) =>
      r.request().url() === url ? r.continue() : r.abort(),
    );
    const page = await context.newPage();
    page.on("pageerror", (e) => errors.push(e.message));
    page.on("console", (m) => {
      if (m.type() === "error") errors.push(m.text());
    });
    page.on("dialog", async (d) => {
      errors.push(d.message());
      await d.dismiss();
    });
    page.setDefaultTimeout(5000);
    await page.goto(url);
    const text = (id) => page.locator("#" + id).textContent();
    const select = (choice) => page.selectOption("#sku", choice),
      choose = (i) => select("ITEM-" + i);
    const mode = (name) => page.locator('[data-mode="' + name + '"]').click();
    const state = async (key, pattern) => {
      assert.equal(
        await page.locator("#verdict").getAttribute("data-state"),
        key,
      );
      if (pattern) assert.match(await text("reason"), pattern);
    };
    const summary = async (expected) => {
      const values = await page
        .locator(".metric")
        .evaluateAll((nodes) =>
          nodes.map((n) =>
            ["small", "strong"].map((k) =>
              Number(n.querySelector(k).textContent.replace(/\D/g, "")),
            ),
          ),
        );
      assert.deepEqual(values, expected);
    };
    const layout = async (width, key) => {
      const info = await page.evaluate(() => {
        const items = [
          ...document.querySelectorAll(
            "button,select,textarea,input,td,th,.pill,.panel,.overview,.metric,.switch,details,summary,h1,h2,h3",
          ),
        ].filter((n) => n.offsetWidth > 0);
        return {
          overflow: document.documentElement.scrollWidth > innerWidth,
          clipped: items
            .filter(
              (n) =>
                n.scrollWidth > n.clientWidth + 2 &&
                !n.matches("input,textarea"),
            )
            .map((n) => n.tagName + ":" + n.textContent.slice(0, 50)),
          tiny: items
            .filter(
              (n) =>
                n.matches("button,summary,select,.switch") &&
                n.offsetHeight < 44,
            )
            .map((n) => n.tagName + ":" + n.textContent.slice(0, 24)),
          checked: document.querySelector("[data-mode][aria-pressed=true]")
            .dataset.mode,
        };
      });
      assert.deepEqual(
        info,
        { overflow: false, clipped: [], tiny: [], checked: key },
        JSON.stringify({ width, key, info }),
      );
    };
    const importData = async (raw) => {
      await page.setInputFiles("#file", {
        name: "items.csv",
        mimeType: "text/csv",
        buffer: Buffer.isBuffer(raw) ? raw : Buffer.from(raw),
      });
    };
    const good = async (raw, pattern) => {
      await importData(raw);
      await page.waitForFunction(
        (s) => document.getElementById("source").innerText.includes(s),
        pattern,
      );
      assert.equal(await text("error"), "");
    };
    await summary(checks());
    await state("show", /할인 알림/);
    await page
      .locator("details")
      .evaluateAll((nodes) => nodes.forEach((n) => (n.open = true)));
    await page.click("#paste");
    await page.click("#fill");
    assert.equal(await page.inputValue("#input"), csv);
    let layouts = 0;
    for (const width of [
      320, 340, 360, 375, 390, 400, 425, 426, 480, 540, 600, 660, 700, 701, 768,
      820, 900, 930, 931, 960, 1024, 1140, 1280, 1440,
    ]) {
      await page.setViewportSize({ width, height: width < 700 ? 740 : 900 });
      for (const key of modes) {
        await page
          .locator('[data-mode="' + key + '"]')
          .evaluate((n) => n.click());
        await layout(width, key);
        await summary(checks(key));
        layouts++;
      }
    }
    await page.setViewportSize({ width: 390, height: 844 });
    await page.click("#close");
    await page.focus('[data-mode="discount"]');
    await page.keyboard.press("Space");
    await summary(checks("discount"));
    await mode("restock");
    await choose(0);
    await state("none");
    await choose(1);
    await state("show", /재입고 알림/);
    await choose(2);
    await state("none");
    assert.match(await text("explain"), /상태 불명/);
    await mode("either");
    await page.click('[data-sku="ITEM-3"]');
    await state("show", /할인 \+ 재입고 알림 1건/);
    assert.match(
      await text("conclusion"),
      /3판에서 한도 초과.*2판에서 품절 확인/,
    );
    await page.click("#extra");
    await state("show", /재입고 알림/);
    await page.fill("#limit", "99999");
    await state("over");
    await choose(1);
    assert.equal(await page.inputValue("#limit"), "100000");
    await choose(3);
    assert.equal(await page.inputValue("#limit"), "99999");
    await page.click("#match");
    await page.click("#mismatch");
    await state("mismatch");
    assert.match(await text("checks"), /확인 1회.*표시 0회/);
    await page.click("#consent");
    await state("cancelled");
    assert.match(await text("checks"), /확인 0회.*표시 0회/);
    await choose(5);
    await state("over");
    await choose(6);
    await state("out");
    assert(await page.isDisabled("#match"));
    await choose(7);
    await state("unknown");
    assert(await page.isDisabled("#extra"));
    await choose(3);
    await state("cancelled");
    await page.click("#reset");
    await page.click("#before");
    await state("show");
    assert.equal(await text("remains"), "1초");
    await page.click("#end");
    await state("expired");
    await summary(checks("either", {}, 90));
    await page.fill("#delay", "0");
    await state("show");
    for (const [id, raw] of [
      ["limit", "0"],
      ["limit", "1e5"],
      ["limit", "2000000000"],
      ["delay", "-1"],
      ["delay", "4102444801"],
    ]) {
      await page.fill("#" + id, raw);
      assert.equal(
        await page.locator("#" + id).getAttribute("aria-invalid"),
        "true",
      );
      assert.equal(await text("metrics"), "");
      assert(!(await page.isVisible("#verdict")));
      await page.fill("#" + id, id === "delay" ? "0" : "100000");
      await state("show");
    }
    await page.click("#paste");
    await page.fill("#input", header + "1,1,xyz,1,0,5,out");
    await page.click("#apply");
    assert.match(await text("error"), /비우세요/);
    await summary(checks());
    await page.fill("#input", edge);
    await page.click("#apply");
    assert.match(await text("source"), /붙여넣은 자료/);
    await state("show", /재입고/);
    assert.equal(await page.inputValue("#input"), "");
    await select("constructor");
    await page.fill("#limit", "2");
    await state("show", /할인/);
    await good("\uFEFF" + edge.replaceAll("\n", "\r\n"), "내 CSV · 상품 2개");
    await page.fill("#limit", "123456");
    const event = page.waitForEvent("download");
    await page.click("#download");
    const downloaded = await event;
    assert.equal(downloaded.suggestedFilename(), "firststock-example.csv");
    assert.equal(fs.readFileSync(await downloaded.path(), "utf8"), csv);
    const saveEvent = page.waitForEvent("download");
    await page.click("#save");
    const saved = await saveEvent,
      copy = fs.readFileSync(await saved.path(), "utf8");
    assert.equal(saved.suggestedFilename(), "firststock-catalog.csv");
    assert.equal(copy, m.exportCSV(parsed));
    assert(!copy.includes("123456"));
    assert.equal(m.exportCSV(m.parseCSV(copy)), copy);
    for (const raw of [
      Buffer.of(255, 252),
      Buffer.alloc(0),
      Buffer.alloc(m.bounds.bytes + 1),
      edge.replace("constructor", "<bad>"),
      edge.replace(",,,30,out", ",1,1,30,out"),
    ]) {
      await importData(raw);
      await page.waitForFunction(
        () => document.getElementById("error").textContent.length > 0,
      );
      assert.match(await text("source"), /내 CSV · 상품 2개/);
      assert.equal(await page.inputValue("#limit"), "123456");
      assert.equal(await page.inputValue("#file"), "");
      assert(!(await text("error")).includes("<bad>"));
    }
    await good(csv, "내 CSV · 상품 8개");
    await summary(checks());
    await good(widest, "내 CSV · 상품 1,000개");
    await page.setViewportSize({ width: 320, height: 700 });
    await layout(320, "either");
    layouts++;
    await page.click("#next");
    assert.equal(await text("page"), "2 / 125");
    await page.click("#prev");
    assert.equal(await text("page"), "1 / 125");
    await select("x999");
    assert.equal(await text("page"), "125 / 125");
    await good(longest, "128판");
    await layout(320, "either");
    layouts++;
    assert.equal(await page.locator("#history tr").count(), 128);
    await good(maxCSV, "내 CSV · 상품 1개 × 2판");
    await layout(320, "either");
    layouts++;
    await page.fill("#delay", "4102444800");
    await page.fill("#limit", "1999999999");
    await layout(320, "either");
    layouts++;
    await page.reload();
    await summary(checks());
    await state("show");
    assert.match(await text("source"), /합성 예시/);
    assert.deepEqual(errors, []);
    console.log(
      "Chromium",
      browser.version(),
      layouts,
      "layouts, keyboard, consent by SKU, latest expiry, private mismatch, unknown status, CSV paste, upload, download, invalid file, reload, local-only requests.",
    );
  } finally {
    await browser.close();
  }
}
