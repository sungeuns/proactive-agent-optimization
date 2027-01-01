"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const { pathToFileURL } = require("node:url");
const file = path.resolve(__dirname, "../docs/renew-firstfleet.ko.html");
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
const plain = (x) => JSON.parse(JSON.stringify(x));
const header = "seq,at,sku,price,shipping,until\n";
assert.equal(Buffer.byteLength(csv), 33824);
const fixture = m.parseCSV(csv);
assert.equal(fixture.board, 3);
assert.equal(fixture.skus.length, 256);
for (let i = 0; i < 256; i++) {
  const id = "ITEM-" + String(i).padStart(3, "0");
  assert.equal(fixture.skus[i], id);
  assert.deepEqual(
    plain(fixture.records.get(id)),
    [0, 10, 11].map((d, k) => ({
      seq: k + 1,
      at: 1900000000 + d,
      price: 95000,
      shipping: 5000 + Number(k === 1),
      total: 100000 + Number(k === 1),
      until: 1900000120,
    })),
  );
}
const mixed = header + "1,2,b,9,1,9\n1,2,A,11,1,5\n2,2,A,9,1,5\n2,2,b,9,1,4\n";
const permuted = m.parseCSV(
  "\uFEFF" + mixed.trimEnd().replaceAll("\n", "\r\n"),
);
assert.deepEqual(plain(permuted.skus), ["A", "b"]);
assert.equal(m.inspect(permuted.records.get("A"), 10, 2, false).state, "pass");
assert.equal(m.inspect(permuted.records.get("b"), 10, 0, false).state, "same");
assert.equal(
  m.inspect(permuted.records.get("b"), 10, 2, false).state,
  "expired",
);
const valid =
  header + "1,1," + "z".repeat(48) + ",999999999,999999999,4102444800";
const massive = m.parseCSV(valid).records.get("z".repeat(48));
assert.equal(massive[0].total, 1999999998);
assert.equal(m.inspect(massive, 1999999999, 4102444798, false).state, "same");
assert.equal(
  m.inspect(massive, 1999999999, 4102444799, false).state,
  "expired",
);
const special = m.parseCSV(
  header + "1,1,__proto__,1,0,2\n1,1,toString,1,0,2\n1,1,constructor,1,0,2\n",
);
assert.equal(special.records.size, 3);
const table = (products, boards) =>
  header +
  Array.from({ length: boards }, (_, s) =>
    Array.from({ length: products }, (_, j) =>
      [s + 1, s + 1, "x" + String(j).padStart(3, "0"), 1, 0, s + 2].join(","),
    ).join("\n"),
  ).join("\n");
const widest = table(1000, 50),
  longest = table(100, 500);
assert.equal(m.parseCSV(widest).skus.length, 1000);
assert.equal(m.parseCSV(longest).records.get("x000").length, 500);
const malformed = [
  "",
  header,
  "\uFEFF\uFEFF" + csv,
  header + "1,1,a,1,0,2\r",
  header + "\n1,1,a,1,0,2",
  csv + "\n",
  csv.replace("seq,at", "at,seq"),
  csv.replace("shipping", "Shipping"),
  csv.replace("ITEM-000", "ITEM-001"),
  mixed.replace("2,2,A", "2,2,b"),
  mixed.replace("2,2,b", "2,2,x"),
  mixed.replace("1,2,b", "1,3,b"),
  mixed.replaceAll("2,2,", "2,1,"),
  mixed.split("\n").slice(0, -2).join("\n"),
  mixed.replace("2,2,b", "3,2,b"),
  mixed.replace("2,2,A", "3,2,A"),
  header + "1,1,b,1,0,2\n1,1,a,1,0,2\n2,2,b,1,0,3\n3,3,b,1,0,4",
  header + "2,1,A,1,0,2",
  table(1001, 1),
  table(1, 501),
  widest + "\n51,51,x000,1,0,52",
  "a".repeat(m.bounds.bytes + 1),
];
const sampleParts = ["1", "1", "Ab_c-1", "1", "0", "2"];
for (const [i, errors] of [
  [0, ["", "0", "01", "1.0", "1e0", "2", "501"]],
  [1, ["", "0", "01", "3", "+1", "1.0", "-1", " 1", "1 ", "1e0"]],
  [
    2,
    [
      "",
      "a,b",
      "한글",
      "a+b",
      "a.b",
      "=A1",
      "/",
      "<img>",
      "a b",
      "a\r",
      "z".repeat(49),
      '"abcd"',
    ],
  ],
  [3, ["", "-1", "0", "1.1", "1e1", "01", " 5", "1000000000", "NaN"]],
  [4, ["", "0.0", "00", "-1", "-0", "1000000000"]],
  [5, ["", "1", "0", "4102444801", "3\r", "2,", "2\t", "2\u0000"]],
]) {
  for (const bad of errors) {
    const parts = [...sampleParts];
    parts[i] = bad;
    malformed.push(header + parts.join(","));
  }
}
for (const entry of malformed)
  assert.throws(() => m.parseCSV(entry), undefined, entry.slice(-65));

const countOptions = [1, 10, 16, 100, 256, 1000],
  patterns = ["focus", "near", "spread", "all", "mixed"];
const weights = [0, 145, 300, 1450, 2320, 14500];
const labels = [
  "각자 조회",
  "상품별 공유",
  "10개 묶음",
  "100개 묶음",
  "매장 전체",
];
// Independent oracle enumerates each whole page and checks for an interested item.
function reference(size, count, pattern) {
  const core = pattern === "mixed" ? Math.floor(Math.min(size, count) / 2) : 0;
  const slots = pattern === "focus" ? 1 : pattern === "all" ? size : 16 + core;
  const unique = Math.min(slots, count, size);
  const buyers = new Set();
  for (let i = 0; i < count; i++) {
    const k = i % unique;
    if (pattern === "mixed" && k >= core)
      buyers.add(
        core + Math.floor(((k - core) * (size - core)) / (unique - core)),
      );
    else buyers.add(pattern === "spread" ? Math.trunc((k * size) / unique) : k);
  }
  const rows = [[count, count, 0]];
  for (const span of [1, 10, 100, size]) {
    let gets = 0,
      records = 0,
      outsiders = 0;
    for (let first = 0; first < size; first += span) {
      let needed = 0,
        width = 0;
      for (let j = first; j < first + span && j < size; j++) {
        width++;
        if (buyers.has(j)) needed++;
      }
      if (needed) {
        gets++;
        records += width;
        outsiders += width - needed;
      }
    }
    rows.push([gets, records, outsiders]);
  }
  return { buyers: [...buyers], rows };
}
// Separate cost oracle compares the entire store with groups of hundreds,
// each of which can use groups of tens or individual interested products.
function optimal(size, buyers, overhead) {
  const cost = (width) => overhead + 145 * width;
  const groups = new Map();
  for (const i of buyers) {
    const first = i - (i % 10);
    groups.set(first, (groups.get(first) || 0) + cost(1));
  }
  const buckets = new Map();
  for (const [first, split] of groups) {
    const start = first - (first % 100);
    const best = Math.min(cost(Math.min(10, size - first)), split);
    buckets.set(start, (buckets.get(start) || 0) + best);
  }
  let partial = 0;
  for (const [start, split] of buckets)
    partial += Math.min(cost(Math.min(100, size - start)), split);
  return Math.min(cost(size), partial);
}
let panels = 0,
  comparisons = 0,
  strict = 0;
const dump = process.argv.includes("--plans");
const widths = [
  1, 2, 5, 9, 10, 11, 15, 16, 17, 19, 20, 21, 25, 31, 32, 33, 49, 50, 55, 89,
  99, 100, 101, 109, 110, 111, 123, 144, 155, 159, 160, 161, 198, 199, 200, 201,
  249, 250, 251, 255, 256, 257, 333, 444, 499, 500, 501, 625, 777, 900, 999,
  1000,
];
for (const size of widths) {
  for (const count of countOptions)
    for (const pattern of patterns) {
      const { buyers, rows } = reference(size, count, pattern);
      for (const weight of weights) {
        const { selected, stats, parts, scores } = m.fleet(
          size,
          count,
          pattern,
          weight,
        );
        assert.deepEqual(plain(selected), buyers);
        assert.deepEqual(
          plain(stats.slice(0, -1)),
          rows.map(([gets, rows, extra], i) => ({
            name: labels[i],
            gets,
            rows,
            extra,
          })),
        );
        const covered = new Set();
        for (const part of parts) {
          assert([1, 10, 100, size].includes(part.size));
          assert(
            Number.isInteger(part.page) &&
              part.page >= 0 &&
              part.page * part.size < size,
          );
          for (
            let j = part.page * part.size;
            j < size && j < (part.page + 1) * part.size;
            j++
          ) {
            assert(!covered.has(j));
            covered.add(j);
          }
        }
        for (const buyer of buyers) assert(covered.has(buyer));
        assert.deepEqual(plain(stats.at(-1)), {
          name: "자동 선택",
          gets: parts.length,
          rows: covered.size,
          extra: covered.size - buyers.length,
        });
        assert.deepEqual(
          plain(scores),
          plain(stats.map((r) => r.gets * weight + 145 * r.rows)),
        );
        const expected = optimal(size, buyers, weight);
        assert.equal(scores.at(-1), expected);
        assert.equal(Math.min(...scores), expected);
        if (scores.slice(0, -1).every((v) => v > expected)) strict++;
        if (dump)
          console.log(
            JSON.stringify([
              size,
              count,
              pattern,
              weight,
              selected,
              parts.map(({ size, page }) => [size, page]),
              stats
                .slice(1)
                .map(({ gets, rows, extra }) => [gets, rows, extra]),
            ]),
          );
        comparisons++;
      }
      panels++;
    }
}
if (dump) return;
const samplePanel = (pattern) => m.fleet(256, 256, pattern).stats;
const checkPanel = (pattern, pages) =>
  assert.deepEqual(
    plain(samplePanel(pattern).slice(0, -1)).map(({ gets, rows, extra }) => [
      gets,
      rows,
      extra,
    ]),
    pages,
  );
checkPanel("focus", [
  [256, 256, 0],
  [1, 1, 0],
  [1, 10, 9],
  [1, 100, 99],
  [1, 256, 255],
]);
checkPanel("all", [
  [256, 256, 0],
  [256, 256, 0],
  [26, 256, 0],
  [3, 256, 0],
  [1, 256, 0],
]);
checkPanel("near", [
  [256, 256, 0],
  [16, 16, 0],
  [2, 20, 4],
  [1, 100, 84],
  [1, 256, 240],
]);
checkPanel("spread", [
  [256, 256, 0],
  [16, 16, 0],
  [16, 160, 144],
  [3, 256, 240],
  [1, 256, 240],
]);
checkPanel("mixed", [
  [256, 256, 0],
  [144, 144, 0],
  [25, 250, 106],
  [3, 256, 112],
  [1, 256, 112],
]);
const adaptive = m.fleet(256, 256, "mixed");
assert.deepEqual(plain(adaptive.stats.at(-1)), {
  name: "자동 선택",
  gets: 19,
  rows: 145,
  extra: 1,
});
assert.equal(adaptive.scores.at(-1), 26725);
assert.deepEqual(plain(adaptive.parts), [
  { size: 100, page: 0 },
  { size: 10, page: 10 },
  { size: 10, page: 11 },
  { size: 10, page: 12 },
  ...Array.from({ length: 15 }, (_, i) => ({ size: 1, page: 136 + 8 * i })),
]);
assert.deepEqual(plain(m.plan(10, [0, 1], 8 * 145)), [
  { size: 1, page: 0 },
  { size: 1, page: 1 },
]);
assert.deepEqual(
  plain(m.plan(20, [10, 11, 12, 13, 14, 15, 16, 17, 18, 19], 300)),
  [{ size: 10, page: 1 }],
);
for (const val of [undefined, null, 1.2, -1, NaN, 4102444801, "1"]) {
  assert.throws(() => m.fleet(val, 256, "all"));
  assert.throws(() => m.fleet(256, val, "near"));
  assert.throws(() => m.fleet(256, 256, val));
  if (val !== undefined) assert.throws(() => m.fleet(1, 1, "all", val));
  assert.throws(() => m.inspect(massive, val, 0, false));
  assert.throws(() => m.inspect(massive, 10, val, false));
  assert.throws(() => m.inspect(massive, 10, 0, val));
}
for (const bad of [0, 2000000001])
  assert.throws(() => m.inspect(massive, bad, 0, false));
assert.throws(() => m.inspect(massive, 100, 4102444801, false));
// Compare to adjacent crossings, without using the largest total.
const totals = { expired: 0, over: 0, same: 0, mismatch: 0, pass: 0 };
let trials = 0;
for (let path = 0; path < 5 ** 6; path++) {
  const trail = Array.from({ length: 6 }, (_, i) => ({
    seq: i + 1,
    at: i + 1,
    until: i + 4,
    total: 10 + (Math.floor(path / 5 ** i) % 5),
  }));
  const last = trail.at(-1);
  for (const limit of [10, 11, 12, 13, 14]) {
    const returned = trail.some(
      (p, i) => i && p.total <= limit && trail[i - 1].total > limit,
    );
    for (const delay of [0, 2, 3, 4])
      for (const mismatch of [true, false]) {
        const expired = last.at + delay >= last.until,
          over = last.total > limit;
        const expectedCart = !expired && !over && returned;
        const result = m.inspect(trail, limit, delay, mismatch);
        const expected = expired
          ? "expired"
          : over
            ? "over"
            : !returned
              ? "same"
              : mismatch
                ? "mismatch"
                : "pass";
        assert.equal(result.cart, Number(expectedCart));
        assert.equal(result.shown, Number(expectedCart && !mismatch));
        assert.equal(result.state, expected);
        totals[result.state]++;
        trials++;
      }
  }
}
assert.equal(panels, widths.length * 30);
assert.equal(comparisons, panels * 6);
assert.equal(strict, 613);
assert.equal(trials, 625000);
for (const consent of [0, 1, 60, 109, 110, 4102444800]) {
  for (const delay of [0, 1, 59, 60, 108, 109, 110]) {
    const inspection = m.inspect(
      fixture.records.get("ITEM-000"),
      100000,
      delay,
      false,
      consent,
    );
    assert.equal(inspection.cart, Number(delay < consent && delay < 109));
    assert.equal(inspection.shown, inspection.cart);
  }
}
console.log(
  "FirstFleet",
  JSON.stringify({
    rejectedCSV: malformed.length,
    panels,
    comparisons,
    strict,
    trials,
    totals,
  }),
);
if (!process.argv.includes("--data-only")) {
  live().catch((error) => {
    console.error(error);
    process.exitCode = 1;
  });
}
async function live() {
  const { chromium } = require("playwright");
  const browser = await chromium.launch({ args: ["--disable-gpu"] });
  try {
    const context = await browser.newContext({
      offline: true,
      serviceWorkers: "block",
      locale: "ko-KR",
      timezoneId: "America/New_York",
      acceptDownloads: true,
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
    page.on("console", (msg) => {
      if (msg.type() === "error") errors.push(msg.text());
    });
    page.on("dialog", async (d) => {
      errors.push(d.message());
      await d.dismiss();
    });
    page.setDefaultTimeout(4500);
    await page.goto(url);
    const text = (id) => page.locator("#" + id).innerText();
    const configure = (id, choice) =>
      page.selectOption("#" + id, String(choice));
    const checkRows = async (model) => {
      const values = await page
        .locator("#totals tr")
        .evaluateAll((nodes) =>
          nodes.map((node) =>
            [...node.querySelectorAll("td")].map((x) =>
              Number(x.innerText.replaceAll(",", "")),
            ),
          ),
        );
      assert.deepEqual(
        values,
        plain(model.stats.map(({ gets, rows, extra }) => [gets, rows, extra])),
      );
    };
    const layout = async (width, key) => {
      const actual = await page.evaluate(() => {
        const visible = [
          ...document.querySelectorAll(
            "button,input,select,summary,th,td,.summary,.decision,.map,.history,.heading,.buttons",
          ),
        ].filter((n) => n.getBoundingClientRect().width);
        const clipped = visible
          .filter(
            (n) =>
              n.getBoundingClientRect().right > innerWidth + 0.1 ||
              n.getBoundingClientRect().left < -0.1 ||
              n.scrollWidth > n.clientWidth + 2,
          )
          .map((n) => n.id || n.textContent.slice(0, 12));
        const tiny = visible
          .filter(
            (n) =>
              n.matches("button,summary,select") &&
              n.getBoundingClientRect().height < 43,
          )
          .map((n) => n.id || n.textContent);
        return {
          overflow: document.documentElement.scrollWidth > innerWidth,
          clipped,
          tiny,
          mode: document.querySelector(".patterns [aria-pressed=true]").dataset
            .pattern,
        };
      });
      assert.deepEqual(
        actual,
        { overflow: false, clipped: [], tiny: [], mode: key },
        JSON.stringify({ width, key, actual }),
      );
    };
    let layouts = 0;
    await checkRows(adaptive);
    await page.locator("details").evaluateAll((nodes) =>
      nodes.forEach((n) => {
        n.open = true;
      }),
    );
    for (const width of [
      320, 360, 390, 480, 660, 661, 768, 900, 901, 1024, 1140, 1440,
    ]) {
      await page.setViewportSize({ width, height: width < 700 ? 740 : 900 });
      for (const pattern of patterns) {
        await page
          .locator('[data-pattern="' + pattern + '"]')
          .evaluate((element) => element.click());
        await layout(width, pattern);
        await checkRows(m.fleet(256, 256, pattern));
        layouts++;
      }
    }
    await page.setViewportSize({ width: 390, height: 844 });
    for (const weight of weights) {
      await configure("weight", weight);
      await checkRows(m.fleet(256, 256, "mixed", weight));
    }
    await page.click("#reset");
    assert.match(await text("combination"), /100개 묶음 1건/);
    assert.match(await text("scores"), /26,725/);
    await configure("count", 1000);
    await page.click('[data-pattern="all"]');
    await checkRows(m.fleet(256, 1000, "all"));
    await page.click('[data-pattern="focus"]');
    await checkRows(m.fleet(256, 1000, "focus"));
    await page.focus('[data-pattern="near"]');
    await page.keyboard.press("Enter");
    await checkRows(m.fleet(256, 1000, "near"));
    const fixedPublic = await text("totals");
    const checkPrivate = async (cart, shown, match) => {
      assert.equal(await text("cart"), cart + "회");
      assert.equal(await text("shown"), shown + "회");
      assert.match(await text("reason"), match);
    };
    await checkPrivate(1, 1, /마감 전에/);
    await page.click("#extra");
    await checkPrivate(0, 0, /근거가/);
    await page.click("#match");
    await page.click("#before");
    await checkPrivate(1, 1, /마감 전에/);
    await page.click("#end");
    await checkPrivate(0, 0, /마감 시각/);
    await configure("consent", 60);
    await page.click("#before");
    assert.equal(await page.inputValue("#delay"), "59");
    await checkPrivate(1, 1, /마감 전에/);
    await page.click("#end");
    await checkPrivate(0, 0, /마감 시각/);
    assert.match(await text("privateText"), /개인 알림 마감/);
    await page.fill("#delay", "0");
    await configure("consent", 0);
    assert(await page.locator("#before").isDisabled());
    await checkPrivate(0, 0, /마감 시각/);
    assert.match(await text("privateText"), /철회/);
    await configure("consent", 4102444800);
    await page.check("#mismatch");
    await checkPrivate(1, 0, /배송비/);
    await page.fill("#limit", "99999");
    await checkPrivate(0, 0, /한도를 넘습니다/);
    await page.fill("#limit", "1e5");
    assert.equal(await text("cart"), "");
    assert.equal(await text("shown"), "");
    assert.equal(await page.getAttribute("#limit", "aria-invalid"), "true");
    await page.fill("#limit", "100000");
    await page.fill("#delay", "-1");
    assert.equal(await text("cart"), "");
    assert.equal(await page.getAttribute("#delay", "aria-invalid"), "true");
    await page.fill("#delay", "0");
    assert.equal(await text("totals"), fixedPublic);
    await page.uncheck("#mismatch");
    const importCSV = async (bytes) => {
      await page.setInputFiles("#file", {
        name: "store.csv",
        mimeType: "text/csv",
        buffer: Buffer.from(bytes),
      });
    };
    // Prove a download only ever contains the fixed sample, even after opening private inputs.
    const apply = async (value, expected) => {
      await importCSV(value);
      await page.waitForFunction(
        (expected) =>
          document.getElementById("source").innerText.includes(expected),
        expected,
      );
      assert.equal(await text("error"), "");
    };
    await apply(
      "\uFEFF" + mixed.trimEnd().replaceAll("\n", "\r\n"),
      "내 CSV · 2개",
    );
    await checkRows(m.fleet(2, 256, "mixed"));
    await page.fill("#limit", "10");
    await checkPrivate(1, 1, /마감 전에/);
    await configure("sku", "b");
    await checkPrivate(0, 0, /근거가/);
    await configure("sku", "A");
    await checkPrivate(1, 1, /마감 전에/);
    await page.fill("#limit", "123456");
    const downloadEvent = page.waitForEvent("download");
    await page.click("#sample");
    const result = await downloadEvent;
    assert.equal(result.suggestedFilename(), "firstfleet-example.csv");
    const downloaded = fs.readFileSync(await result.path());
    assert.equal(downloaded.toString("utf8"), csv);
    for (const bad of [
      Buffer.of(255, 254),
      Buffer.alloc(0),
      header + "1,1,<bad>,1,0,3",
      mixed.replace("2,2,b", "2,2,A"),
      Buffer.alloc(m.bounds.bytes + 1),
    ]) {
      await importCSV(bad);
      await page.waitForFunction(
        () => document.getElementById("error").textContent.length > 0,
      );
      assert.match(await text("source"), /내 CSV · 2개/);
      assert.equal(await page.inputValue("#limit"), "123456");
      assert.equal(await page.inputValue("#file"), "");
      assert(!(await text("error")).includes("<bad>"));
    }
    await apply(downloaded, "내 CSV · 256개");
    await checkRows(adaptive);
    await apply(widest, "내 CSV · 1,000개");
    await checkRows(m.fleet(1000, 256, "mixed"));
    await configure("count", 1000);
    await page.click('[data-pattern="all"]');
    await checkRows(m.fleet(1000, 1000, "all"));
    await page.setViewportSize({ width: 320, height: 740 });
    await layout(320, "all");
    await apply(valid, "내 CSV · 1개");
    await page.click("#extra");
    await checkPrivate(0, 0, /근거가/);
    await layout(320, "mixed");
    // A slow initial read may complete after reset. Ignore it.
    await page.evaluate(() => {
      const read = File.prototype.arrayBuffer;
      File.prototype.arrayBuffer = async function () {
        const data = await read.call(this);
        await new Promise((done) => {
          window.finishRead = done;
        });
        return data;
      };
    });
    await importCSV(mixed);
    await page.waitForFunction(() => typeof window.finishRead === "function");
    await page.click("#reset");
    await page.evaluate(() => window.finishRead());
    assert.match(await text("source"), /합성 예시/);
    await checkRows(adaptive);
    await page.fill("#limit", "93261");
    await page.reload();
    assert.equal(await page.inputValue("#limit"), "100000");
    assert.match(await text("source"), /합성 예시/);
    assert.deepEqual(errors, []);
    console.log(
      "Chromium",
      browser.version(),
      layouts,
      "sample layouts + 2 imported layouts, keyboard, break-even, expiry, private cart mismatch, import errors, CSV round trip, late read, reload, no external requests.",
    );
  } finally {
    await browser.close();
  }
}
