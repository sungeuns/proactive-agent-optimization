"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const { spawnSync } = require("node:child_process");
const { pathToFileURL } = require("node:url");
const root = path.resolve(__dirname, "..");
const file = path.join(root, "docs/renew-firstgrid-publish.ko.html");
const code = fs.readFileSync(file, "utf8");
assert.match(code, /default-src 'none';.*connect-src 'none'/);
assert.doesNotMatch(
  code,
  /\b(?:fetch|WebSocket|sendBeacon|XMLHttpRequest|localStorage|sessionStorage|eval|innerHTML|outerHTML|indexedDB|EventSource|Notification)\b|<iframe|<img |https?:\/\/(?!schema.org)/,
);
const m = { TextEncoder };
vm.runInNewContext(
  code.match(/<script id="model">([\s\S]*?)<\/script>/)[1] +
    "\nglobalThis.ex=sample;globalThis.timeFor=timeFor;",
  m,
  { timeout: 2000 },
);
new vm.Script(code.match(/<script>([\s\S]*?)<\/script>/)[1]);
const clean = (v) => JSON.parse(JSON.stringify(v));
const rows = clean(m.ex);
const fields = ["id", "sku", "name", "price", "stock", "start", "stop"];
const first = rows[0];
const evil =
  '</script><script>globalThis.pwned=1</script><img src=x onerror="alert(1)"> & \\\' " 한글 🎁';
const hostile = { ...first, name: evil };
const multi = Array.from({ length: 100 }, (_, i) => ({
  id: 999999999999999 - i,
  sku: "aA_-" + String(i).padStart(44, "0"),
  name:
    i === 0
      ? evil
      : i === 99
        ? "별".repeat(179) + "🌙"
        : "모닝 & 크림 <기획> " + i,
  stock: i % 2 === 0,
  price: i ? i : 9999999999,
  start: 1 + i,
  stop: 253402300799 - i,
}));
const maxFiles = ["rows.json", "plain.html", "linked.html"];
// Execute the original Python implementations as independent oracles, both
// from a repository checkout and the extracted project preview.
function oracle(set) {
  const py = String.raw`import sys,json,gzip,base64
from tools import offerwatch_renew_firstgrid as g
from tools import offerwatch_renew_firstgrid_read as r
for rows, files in json.loads(gzip.decompress(base64.b64decode(sys.argv[1]))):
    assert json.loads(files["rows.json"])==rows
    for kind in ("plain","linked"):
        text=files[kind+".html"]
        assert text.encode()==g.render(rows,kind).encode()
        assert r.read(text,"plain")==rows
        if kind=="linked":
            assert r.read(text,"linked")==r.read(text,"both")==rows
`;
  const p = spawnSync(
    process.env.FIRSTGRID_PYTHON || "python3",
    [
      "-B",
      "-S",
      "-c",
      py,
      require("node:zlib").gzipSync(JSON.stringify(set)).toString("base64"),
    ],
    {
      cwd: root,
      encoding: "utf8",
      timeout: 30000,
      maxBuffer: 2000000,
    },
  );
  assert.equal(p.status, 0, p.error?.message || p.stderr);
}
const samples = [
  rows,
  [hostile],
  multi,
  ...[1, 2, 6, 8, 24, 48, 97].map((n) => multi.slice(0, n)),
];
const trials = [];
let timestamps = 0;
for (const x of samples) {
  const exports = clean(m.build(x));
  trials.push([x, exports]);
  assert(!exports["plain.html"].includes("<script"));
  assert.equal((exports["linked.html"].match(/<script/g) || []).length, 1);
  assert.equal((exports["linked.html"].match(/<\/script>/g) || []).length, 1);
  assert(!exports["linked.html"].includes("<img"));
  assert.deepEqual(clean(m.parseData(exports["rows.json"], 9)), x);
  for (const zone of [0, 9]) {
    const table = [
      fields.join("\t"),
      ...x.map((r) =>
        fields
          .map((k) =>
            k === "stock"
              ? m.stockWord(r[k])
              : ["start", "stop"].includes(k)
                ? m.timeFor(r[k], zone)
                : r[k],
          )
          .join("\t"),
      ),
    ].join("\r\n");
    assert.deepEqual(clean(m.parseData("\ufeff" + table + "\r\n", zone)), x);
    for (const r of x)
      for (const k of ["start", "stop"]) {
        const v = m.timeFor(r[k], zone);
        assert.equal(m.seconds(v, zone, k), r[k]);
        timestamps++;
      }
  }
}
oracle(trials);
assert.equal(
  m.seconds("2028-02-29 09:30", 9, "start"),
  m.seconds("2028-02-29T00:30:00", 0, "start"),
);
assert.equal(m.seconds("1970-01-01 09:00:01", 9, "start"), 1);
assert.equal(m.timeFor(253402300799, 9), "10000-01-01 08:59:59");
const good =
  "1\tA-1\t샘플\t100,000\t재고 있음\t2028-02-29 09:30\t2028-02-29 10:30";
assert.equal(m.parseData(good, 9)[0].price, 100000);
let errors = 0;
function bad(f) {
  assert.throws(f);
  errors++;
}
for (const k of fields) {
  const item = { ...first };
  delete item[k];
  bad(() => m.checked([item]));
}
for (const [k, value] of [
  ["id", 0],
  ["id", -1],
  ["id", 1.1],
  ["id", "2"],
  ["id", 1e15],
  ["id", true],
  ["sku", ""],
  ["sku", "a/b"],
  ["sku", "<"],
  ["sku", "a".repeat(49)],
  ["name", ""],
  ["name", " a"],
  ["name", "a "],
  ["name", "\n"],
  ["name", "🌙".repeat(181)],
  ["name", "\u202e"],
  ["name", "\u00a0"],
  ["name", "\ud800"],
  ["name", {}],
  ["price", 0],
  ["price", 1e10],
  ["price", 1.1],
  ["price", false],
  ["stock", "false"],
  ["stock", 1],
  ["start", 0],
  ["start", first.stop],
  ["stop", 253402300800],
  ["stop", first.start - 1],
  ["stop", Infinity],
])
  bad(() => m.build([{ ...first, [k]: value }]));
for (const value of [
  [],
  null,
  {},
  [first, { ...first, id: 2 }],
  [first, { ...first, sku: "OTHER" }],
  [...multi, first],
  [{ ...first, owner: "private" }],
]) {
  bad(() => m.checked(value));
  bad(() => m.parseData(JSON.stringify(value), 0));
}
for (const v of [
  "2027-02-29 10:00:00",
  "2028-04-31 00:01",
  "2029-13-24 21:30",
  "2029-03-28 24:01",
  "1970-01-01 09:00:00",
  "2020-01-01 00:00:00+08:00",
  "2020-02-29 12:59:60",
  "10000-01-01 09:00:00",
])
  bad(() => m.seconds(v, 9, "start"));
for (const s of [
  "",
  good + "\tx",
  good.replace("100,000", "10,00"),
  good.replace("재고 있음", "미정"),
  "x".repeat(1000001),
  '[{"__proto__":false}]',
  '[{"id":1,"\\u0069d":2}]',
  JSON.stringify(rows) + "more",
  JSON.stringify(rows).replace("701", "701.0"),
  JSON.stringify(rows).replace("701", "701e0"),
  JSON.stringify(rows).replace("701", "7e2"),
])
  bad(() => m.parseData(s, 9));
assert.equal(Object.prototype.pwned, undefined);
console.log(
  "FirstGrid publisher verified",
  trials.length,
  "Python byte and reader comparisons,",
  timestamps,
  "UTC/KST timestamp round trips and",
  errors,
  "rejections.",
);
if (process.argv[2] !== "--data-only")
  live().catch((e) => {
    console.error(e);
    process.exitCode = 1;
  });
async function live() {
  const { chromium } = require("playwright");
  const browser = await chromium.launch({ args: ["--disable-gpu"] });
  try {
    const url = pathToFileURL(file).href;
    const page = await browser.newPage({
      locale: "ko-KR",
      timezoneId: "America/Los_Angeles",
      viewport: { width: 1280, height: 900 },
      serviceWorkers: "block",
      offline: true,
      acceptDownloads: true,
    });
    page.setDefaultTimeout(5000);
    const failures = [];
    await page.route("**/*", (r) =>
      r.request().url() === url ? r.continue() : r.abort(),
    );
    page.on("pageerror", (e) => failures.push(e.message));
    page.on("request", (r) => {
      if (r.url() !== url) failures.push(r.url());
    });
    page.on("dialog", async (d) => {
      failures.push(d.message());
      await d.dismiss();
    });
    page.on("console", (msg) => {
      if (msg.type() === "error") failures.push(msg.text());
    });
    await page.goto(url);
    const el = (id) => page.locator("#" + id);
    const press = async (id) => el(id).press("Enter");
    const downloaded = [];
    async function files(data) {
      await new Promise((resolve) => setTimeout(resolve, 500));
      const out = {};
      for (const name of maxFiles) {
        const [row] = await Promise.all([
          page.waitForEvent("download"),
          page.locator('[data-file="' + name + '"]').press("Enter"),
        ]);
        assert.equal(row.suggestedFilename(), name);
        out[name] = fs.readFileSync(await row.path(), "utf8");
        await row.delete();
      }
      assert.deepEqual(out, clean(m.build(data)));
      downloaded.push([data, out]);
    }
    const blocked = async () => {
      assert.equal(await page.locator("[data-file]:disabled").count(), 3);
      assert(await el("card").isHidden());
    };
    await files(rows);
    assert.equal(await el("start").inputValue(), m.timeFor(first.start, 9));
    await el("zone").selectOption("0");
    assert.equal(await el("start").inputValue(), m.timeFor(first.start, 0));
    await files(rows);
    await press("next");
    assert.equal(await el("stockView").textContent(), "품절");
    await press("prev");
    await el("sku").fill(rows[1].sku);
    await blocked();
    assert(await el("rowError").isVisible());
    await press("undo");
    await el("start").fill("2027-02-29 09:30");
    await blocked();
    await press("undo");
    await el("name").fill(evil);
    assert.equal(await el("titleView").textContent(), evil);
    assert.equal(await page.locator("img, #card script").count(), 0);
    assert.equal(await page.evaluate(() => globalThis.pwned), undefined);
    await files([hostile, ...rows.slice(1)]);
    await press("undo");
    await press("add");
    assert.equal(await el("total").textContent(), "4개");
    await press("remove");
    await files(rows);
    await press("load");
    await press("demoTable");
    await blocked();
    await press("replace");
    await files(rows);
    await press("load");
    await el("paste").fill(good);
    await press("replace");
    await files(clean(m.parseData(good, 0)));
    assert(await el("remove").isDisabled());
    await press("undo");
    await files(rows);
    await press("load");
    await el("paste").fill(JSON.stringify([first, first]));
    await press("replace");
    assert(await el("importError").isVisible());
    await blocked();
    await press("clearPaste");
    await files(rows);
    await press("load");
    await el("source").setInputFiles({
      name: "rows.json",
      mimeType: "application/json",
      buffer: Buffer.from(JSON.stringify(multi)),
    });
    await page.waitForFunction(
      () => document.getElementById("paste").value.length > 5000,
    );
    await blocked();
    await press("replace");
    assert.equal(await el("total").textContent(), "100개");
    assert(await el("add").isDisabled());
    await files(multi);
    await el("item").selectOption("99");
    assert.equal(await el("titleView").textContent(), multi[99].name);
    await el("zone").selectOption("9");
    await files(multi);
    await press("load");
    await el("source").setInputFiles({
      name: "bad.json",
      mimeType: "application/json",
      buffer: Buffer.from([0xff]),
    });
    await el("importError").waitFor({ state: "visible" });
    await blocked();
    await press("clearPaste");
    await files(multi);
    oracle(downloaded);
    assert(
      await page.evaluate(() =>
        Array.from(document.querySelectorAll("input,select,textarea")).every(
          (n) => n.labels.length === 1,
        ),
      ),
    );
    await page.locator("#guide summary").press("Enter");
    const widths = [
      280, 300, 320, 337, 349, 360, 365, 366, 375, 390, 400, 420, 430, 480, 525,
      526, 540, 570, 640, 700, 768, 800, 880, 881, 900, 959, 1000, 1001, 1024,
      1100, 1280, 1440,
    ];
    for (const scenario of ["long", "bad", "paste", "base"]) {
      if (scenario === "bad") await el("price").fill("0");
      if (scenario === "paste") {
        await press("undo");
        await press("load");
        await el("paste").fill(JSON.stringify([first, first]));
        await press("replace");
      }
      if (scenario === "base") {
        await page.reload();
        await el("zone").selectOption("9");
      }
      for (const width of widths) {
        await page.setViewportSize({ width, height: 900 });
        const a = await page.evaluate(() => {
          const list = (s) => Array.from(document.querySelectorAll(s));
          const excess = list("body *:not(.sr,input,select,textarea,option)")
            .filter((n) => n.clientWidth && n.scrollWidth > n.clientWidth + 1)
            .map((n) => [
              n.tagName,
              n.id,
              n.className,
              n.scrollWidth,
              n.clientWidth,
            ]);
          const controls = list("button,input,select,textarea")
            .filter((n) => n.checkVisibility())
            .map((n) =>
              Object.assign(n.getBoundingClientRect(), {
                name: n.id || n.dataset.file,
              }),
            )
            .filter((n) => n.width && n.height);
          const hit = controls.some((a, i) =>
            controls.some(
              (b, j) =>
                i < j &&
                a.right > b.left &&
                a.left < b.right &&
                a.bottom > b.top &&
                a.top < b.bottom &&
                (() => {
                  throw new Error(a.name + " overlaps " + b.name);
                })(),
            ),
          );
          return {
            excess,
            hit,
            overflow: document.documentElement.scrollWidth > innerWidth,
          };
        });
        assert.deepEqual(
          a,
          { excess: [], hit: false, overflow: false },
          JSON.stringify({ scenario, width, a }),
        );
        if (
          process.argv.includes("--screenshots") &&
          scenario === "base" &&
          [1280, 390, 280, 900].includes(width)
        ) {
          await page.screenshot({
            path: path.join(
              root,
              "artifacts/ow-firstgrid-publish/ui-" + width + ".png",
            ),
            fullPage: true,
          });
        }
      }
    }
    await page.setViewportSize({ width: 390, height: 850 });
    await page.locator("#edit a.jump").click();
    assert.equal(await page.evaluate(() => location.hash), "#preview");
    await page.locator("#preview a.jump").click();
    assert.equal(await page.evaluate(() => location.hash), "#edit");
    assert.deepEqual(failures, []);
    console.log(
      "FirstGrid publisher checked",
      downloaded.length * 3,
      "downloads, editing, clipboard input, hostile names, invalid files, undo, keyboard and",
      widths.length,
      "widths × 4 states without external connections.",
    );
  } finally {
    await browser.close();
  }
}
