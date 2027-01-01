"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const vm = require("node:vm");
const { pathToFileURL } = require("node:url");
const root = path.resolve(__dirname, "..");
const file = path.join(root, "docs/renew-firstinbox.ko.html");
const publisher = path.join(root, "docs/renew-firstgrid-publish.ko.html");
const read = (name) => fs.readFileSync(name, "utf8");
const code = read(file);
assert.match(
  code,
  /default-src 'none';.*connect-src 'none';.*base-uri 'none'; form-action 'none'/,
);
assert.doesNotMatch(
  code,
  /\b(?:fetch|WebSocket|sendBeacon|XMLHttpRequest|sessionStorage|eval|innerHTML|outerHTML|indexedDB|EventSource|Notification|window\.open|document\.write)\b|<iframe|<img |https?:\/\/|\bhref=/i,
);
function model(text, extra = "") {
  const ctx = { TextEncoder };
  vm.runInNewContext(
    text.match(/<script id="model">([\s\S]*?)<\/script>/)[1] + extra,
    ctx,
    { timeout: 2000 },
  );
  return ctx;
}
const m = model(code),
  pub = model(read(publisher), "\nglobalThis.ex=sample;");
new vm.Script(code.match(/<script>([\s\S]*?)<\/script>/)[1]);
const clean = (v) => JSON.parse(JSON.stringify(v));
const sample = clean(pub.ex);
const first = sample[0],
  time = first.start + 30;
const payload =
  '</script><script>globalThis.pwned=1</script><img src=x onerror="alert(1)"> & \\ 한글 🎁';
const large = Array.from({ length: 100 }, (_, i) => ({
  id: 999999999999999 - i,
  sku: "OW_-" + String(i).padStart(44, "0"),
  name: i === 0 ? payload : "별".repeat(179) + "🌙",
  price: i ? 9999999999 : 32000,
  stock: true,
  start: 1 + i,
  stop: 253402300799 - i,
}));
const exportsFor = (list) => pub.build(list)["rows.json"];
let lists = 0,
  invalid = 0,
  rounds = 0,
  checks = 0;
function reject(fn) {
  assert.throws(fn);
  invalid++;
}
for (const list of [
  sample,
  ...[1, 2, 6, 25, 48, 99, 100].map((n) => large.slice(0, n)),
]) {
  const text = exportsFor(list);
  assert.deepEqual(clean(m.readList("\ufeff" + text)), list);
  lists++;
  for (const item of list) {
    const state = m.watch(item, 9999999999);
    for (const closed of [false, true])
      for (const blocked of [false, true]) {
        const saved = { ...state, closed, blocked };
        assert.deepEqual(clean(m.restore(JSON.stringify(saved))), saved);
        rounds++;
      }
  }
}
for (const raw of [
  "",
  "null",
  "[]",
  "{}",
  "[{}]",
  JSON.stringify(sample) + "x",
  JSON.stringify([first, first]),
  JSON.stringify([...large, first]),
  JSON.stringify([first, { ...first, sku: "unique" }]),
  JSON.stringify([first, { ...first, id: first.id + 2 }]),
  JSON.stringify([{ ...first, x: "extra" }]),
  " ".repeat(1000001),
  JSON.stringify([first]).replace('"id":', '"\\u0069d":5,"id":'),
  JSON.stringify([first]).replace('"id":', '"__proto__":5,"id":'),
  ...["701e0", "701.0", "0701", "7e2", "-701"].map((x) =>
    JSON.stringify([first]).replace("701", x),
  ),
])
  reject(() => m.readList(raw));
for (const [field, values] of Object.entries({
  id: ["1", 0, -1, 1e15, 1.1],
  sku: [false, "", "a/b", "x".repeat(49)],
  name: ["", " x", "x ", "\n", "\u202e", "\u200b", "\ud800", "🐈".repeat(181)],
  stock: [1, "false", null],
  price: [false, "1", 0, 1e10],
  start: [0, first.stop],
  stop: [first.start - 1, 253402300800],
})) {
  for (const value of [...values, undefined])
    reject(() => m.readList(JSON.stringify([{ ...first, [field]: value }])));
}
const watch = m.watch(first, first.price);
for (const poison of [
  null,
  {},
  [],
  { ...watch, closed: 1 },
  { ...watch, cap: "1" },
  { ...watch, row: { ...first, stock: "true" } },
  { ...watch, amount: 10 },
  { ...watch, blocked: null },
  { ...watch, demo: 0 },
]) {
  reject(() => m.restore(JSON.stringify(poison)));
}
for (const bad of [
  "",
  "{",
  " ".repeat(4097),
  JSON.stringify(watch).replace('"cap":', '"cap":2,"cap":'),
])
  reject(() => m.restore(bad));
for (const text of [
  "",
  " ",
  "1.0",
  "1e0",
  "-1",
  "+1",
  "001",
  "1,00",
  "01,000",
  "10000000000",
  "10,000,000,000",
  "1 000",
  "₩1",
  "０",
  "1\u200b",
  "0,001",
]) {
  assert.equal(m.money(text, true), null);
  invalid++;
}
assert.equal(m.money("0", true), 0);
assert.equal(m.money("0"), null);
assert.equal(m.money("9,999,999,999"), 9999999999);
assert.equal(m.money(" 1,000 "), 1000);
const ready = m.exampleWatch(time);
assert.equal(m.phase(ready, time), "ready");
for (const t of [
  first.start - 1,
  first.start,
  first.stop - 1,
  first.stop,
  first.stop + 1,
])
  for (const stock of [true, false])
    for (const closed of [true, false])
      for (const blocked of [true, false])
        for (const cap of [first.price - 1, first.price, first.price + 1000])
          for (const price of [first.price - 1, first.price, first.price + 1])
            for (const fee of [0, 1, 999, 1000, 1001, 9999999999])
              for (const available of [false, true]) {
                const state = {
                  ...watch,
                  row: { ...first, stock },
                  closed,
                  blocked,
                  cap,
                };
                const result = m.quote(
                  state,
                  t,
                  String(price),
                  String(fee),
                  available,
                );
                const eligible =
                  t >= first.start &&
                  t < first.stop &&
                  stock &&
                  !closed &&
                  !blocked &&
                  cap >= first.price;
                assert.equal(m.phase(state, t) === "ready", eligible);
                const allowed = eligible && price === first.price && available;
                assert.equal(
                  result.kind === "within",
                  allowed && price + fee <= cap,
                );
                assert.equal(result.total, allowed ? price + fee : undefined);
                checks++;
              }
const closed = { ...watch, closed: true };
for (const next of [
  { ...first, sku: "OW-X" },
  { ...first, id: 4 },
  { ...first, start: first.start - 1 },
]) {
  const missing = m.update(closed, [next]);
  assert.equal(missing.blocked, true);
  assert.equal(missing.closed, true);
  assert.deepEqual(clean(missing.row), first);
}
assert.equal(m.update(closed, [{ ...first, price: 1 }]).closed, true);
assert.equal(
  m.update(closed, [{ ...first, start: first.start + 1 }]).closed,
  false,
);
assert.equal(m.quote(watch, time, "105000", "", true).kind, "fees");
assert.equal(m.quote(watch, time, "", "0", true).kind, "amount");
assert.equal(m.quote(watch, time, "105000", "0", "yes").kind, "stock");
console.log(
  "FirstInbox validated",
  lists,
  "publisher exports,",
  rounds,
  "state round trips,",
  invalid,
  "invalid inputs and",
  checks,
  "price/fee/stock/timing checks.",
);
if (!process.argv.includes("--data-only"))
  live().catch((e) => {
    console.error(e);
    process.exitCode = 1;
  });
async function live() {
  const { chromium } = require("playwright");
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "firstinbox-test-"));
  const output = path.join(root, "artifacts/ow-firstinbox-ui");
  const save = process.argv.includes("--screenshots");
  if (save) fs.mkdirSync(output, { recursive: true });
  const addr = pathToFileURL(file).href,
    publisherURL = pathToFileURL(publisher).href;
  const faults = [];
  const key = "offerwatch.firstinbox.v1";
  let context,
    page,
    layouts = 0;
  const el = (id) => page.locator("#" + id);
  const text = (id) => el(id).textContent();
  const click = (id) => el(id).click();
  const fill = (id, value) => el(id).fill(value);
  const press = (id) => el(id).press("Enter");
  const stored = () => page.evaluate((k) => localStorage.getItem(k), key);
  const focus = async (id) =>
    assert.equal(await page.evaluate(() => document.activeElement.id), id);
  const checkText = async (id, re) => assert.match(await text(id), re, id);
  const fresh = async () => {
    assert.equal(await el("amount").inputValue(), "");
    assert.equal(await el("fees").inputValue(), "");
    assert.equal(await el("available").isChecked(), false);
    assert.equal(await text("result"), "");
  };
  const ready = async () => {
    await checkText("phase", /총액 확인 필요/);
    assert(await el("review").isVisible());
    await fresh();
  };
  async function screenshot(name, width = 1280) {
    if (!save) return;
    await page.setViewportSize({ width, height: 900 });
    await page.screenshot({
      path: path.join(output, name + ".png"),
      fullPage: true,
    });
  }
  async function layout(scenario) {
    const widths = [
      280, 300, 320, 350, 360, 374, 375, 390, 412, 450, 499, 500, 510, 560, 640,
      700, 760, 819, 820, 821, 830, 880, 960, 1024, 1100, 1280, 1440,
    ];
    for (const width of widths) {
      await page.setViewportSize({ width, height: 900 });
      const result = await page.evaluate(() => {
        const all = (sel) => Array.from(document.querySelectorAll(sel));
        const tooWide = all("body *:not(input,select,option,svg,path,rect)")
          .filter((n) => n.clientWidth && n.scrollWidth > n.clientWidth + 1)
          .map((n) => [
            n.id || n.className || n.tagName,
            n.scrollWidth,
            n.clientWidth,
          ]);
        const controls = all("button,input,select,summary")
          .map((n) => ({
            ...n.getBoundingClientRect().toJSON(),
            id: n.id || n.tagName,
          }))
          .filter((r) => r.width && r.height);
        const overlap = [];
        controls.forEach((a, i) =>
          controls.slice(i + 1).forEach((b) => {
            if (
              a.left < b.right &&
              b.left < a.right &&
              a.top < b.bottom &&
              b.top < a.bottom
            )
              overlap.push([a.id, b.id]);
          }),
        );
        return {
          tooWide,
          overlap,
          overflow: document.documentElement.scrollWidth > innerWidth,
        };
      });
      assert.deepEqual(
        result,
        { tooWide: [], overlap: [], overflow: false },
        JSON.stringify({ width, scenario, result }),
      );
      layouts++;
    }
  }
  async function open() {
    context = await chromium.launchPersistentContext(dir, {
      args: ["--disable-gpu"],
      headless: true,
      locale: "ko-KR",
      timezoneId: "America/Los_Angeles",
      offline: true,
      serviceWorkers: "block",
      acceptDownloads: true,
      viewport: { width: 1280, height: 900 },
    });
    context.setDefaultTimeout(5000);
    await context.route("**/*", (r) =>
      [addr, publisherURL].includes(r.request().url())
        ? r.continue()
        : r.abort(),
    );
    context.on("request", (r) => {
      if (![addr, publisherURL].includes(r.url())) faults.push(r.url());
    });
    context.on("weberror", (e) => faults.push(e.error().message));
    context.on("dialog", async (d) => {
      faults.push(d.message());
      await d.dismiss();
    });
    page = context.pages()[0] || (await context.newPage());
    await page.clock.install({ time: new Date((time - 60) * 1000) });
    await page.clock.pauseAt(new Date(time * 1000));
    await page.goto(addr);
  }
  async function submit(price, fee) {
    await fill("amount", String(price));
    await fill("fees", String(fee));
    await el("available").check();
    await click("check");
  }
  async function upload(data) {
    const buffer = Buffer.isBuffer(data) ? data : Buffer.from(exportsFor(data));
    await el("file").setInputFiles({
      name: "rows.json",
      mimeType: "application/json",
      buffer,
    });
    await page.waitForFunction(
      () =>
        !document.getElementById("fileLabel").disabled &&
        document.getElementById("report").textContent.length > 0,
    );
  }
  async function start(cap, keep = false) {
    await fill("cap", String(cap));
    if (keep) await el("keep").check();
    await press("start");
  }
  try {
    await open();
    assert.equal(await stored(), null);
    await screenshot("welcome");
    await layout("welcome");
    await page.keyboard.press("Tab");
    await focus("fileLabel");
    await page.keyboard.press("Tab");
    await focus("demo");
    const nav = page.waitForEvent("load");
    await page.keyboard.press("Enter");
    await nav;
    await ready();
    await checkText("origin", /예시 · 복구됨/);
    const original = await stored();
    assert.deepEqual(JSON.parse(original), clean(m.exampleWatch(time)));
    await screenshot("recovered", 390);
    await layout("recovered");
    await press("check");
    await focus("amount");
    await fill("amount", "40000");
    await press("amount");
    await checkText("result", /가격과 다릅니다/);
    await fill("amount", "41,000");
    await page.keyboard.press("Tab");
    await focus("fees");
    await press("fees");
    await checkText("result", /0을 입력/);
    await fill("fees", "3000");
    await press("fees");
    await focus("available");
    await page.keyboard.press("Space");
    await page.keyboard.press("Tab");
    await focus("check");
    await page.keyboard.press("Enter");
    await checkText("result", /44,000원 · 한도 이내/);
    await checkText("phase", /한도 이내/);
    assert.equal(await text("guidance"), "");
    await screenshot("review");
    await fill("fees", "3,001");
    assert.equal(await text("result"), "");
    assert.equal(await el("available").isChecked(), false);
    await checkText("phase", /확인 필요/);
    await el("available").check();
    await press("fees");
    await checkText("result", /44,001원 · 1원 초과/);
    await checkText("phase", /한도 초과/);
    await screenshot("excess", 390);
    await layout("excess");
    assert.equal(await stored(), original);
    await page.reload();
    await ready();
    await submit(41000, 0);
    await checkText("result", /한도 이내/);
    await page.clock.fastForward(59000);
    await checkText("result", /한도 이내/);
    await page.clock.fastForward(1000);
    await fresh();
    await checkText("reason", /1분/);
    await submit(41000, 1000);
    // Exercise each lifecycle path separately, including a simulated hidden tab.
    await page.evaluate(() => {
      Object.defineProperty(document, "hidden", {
        configurable: true,
        value: true,
      });
      document.dispatchEvent(new Event("visibilitychange"));
      delete document.hidden;
      document.dispatchEvent(new Event("visibilitychange"));
    });
    await ready();
    await submit(41000, 1000);
    await page.evaluate(() =>
      window.dispatchEvent(
        new PageTransitionEvent("pagehide", { persisted: true }),
      ),
    );
    await fresh();
    await page.evaluate(() =>
      window.dispatchEvent(
        new PageTransitionEvent("pageshow", { persisted: true }),
      ),
    );
    await ready();
    await click("dismiss");
    await page.reload();
    await checkText("phase", /닫은 행사/);
    assert(await el("review").isHidden());
    await press("reopen");
    await ready();
    await click("stop");
    assert.equal(await stored(), null);
    await page.reload();
    assert(await el("empty").isVisible());

    // Use a real download from the neighboring publisher, including keyboard file selection.
    const shop = await context.newPage();
    await shop.goto(publisherURL);
    const [json] = await Promise.all([
      shop.waitForEvent("download"),
      shop.locator('[data-file="rows.json"]').click(),
    ]);
    const bytes = fs.readFileSync(await json.path());
    assert.deepEqual(JSON.parse(bytes), sample);
    await shop.close();
    const [chooser] = await Promise.all([
      page.waitForEvent("filechooser"),
      press("fileLabel"),
    ]);
    await chooser.setFiles({
      name: json.suggestedFilename(),
      mimeType: "application/json",
      buffer: bytes,
    });
    await el("sku").waitFor();
    await focus("sku");
    assert.equal(await el("sku").locator("option").count(), sample.length);
    await el("sku").press("End");
    assert.equal(await el("sku").inputValue(), sample.at(-1).sku);
    await start("0");
    await focus("cap");
    await checkText("report", /한도/);
    await start("108,000", true);
    await ready();
    await checkText("identity", /OW-D1/);
    await checkText(
      "dates",
      new RegExp(
        new Date((sample.at(-1).start + 9 * 3600) * 1000)
          .toISOString()
          .slice(0, 19)
          .replace("T", " "),
      ),
    );
    await submit(105000, 2999);
    await checkText("result", /107,999원 · 한도 이내/);
    const persisted = await stored();
    assert.deepEqual(
      JSON.parse(persisted),
      clean(m.watch(sample.at(-1), 108000)),
    );
    assert(!persisted.includes("2999"));
    // Close and reopen a completely new browser process with this temporary profile.
    await context.close();
    await open();
    await ready();
    assert.equal(await stored(), persisted);
    await checkText("origin", /내 상품 · 복구/);
    await checkText("guidance", /다시 입력/);
    const tracked = sample.at(-1);
    const refresh = (change) => upload([{ ...tracked, ...change }]);
    await submit(105000, 0);
    await refresh({ price: 108001 });
    await fresh();
    await checkText("phase", /한도 초과/);
    await checkText("comparison", /3,001원 인상/);
    await fill("newCap", "-1");
    await press("newCap");
    await focus("newCap");
    assert.equal(JSON.parse(await stored()).cap, 108000);
    await fill("newCap", "108,001");
    await press("newCap");
    await ready();
    await submit(108001, 0);
    await checkText("phase", /한도 이내/);
    await fill("newCap", "108000");
    await press("newCap");
    await fresh();
    await checkText("phase", /한도 초과/);
    assert.equal(JSON.parse(await stored()).cap, 108000);
    await refresh({ price: 89000 });
    await ready();
    await checkText("comparison", /19,001원 인하/);
    await screenshot("lower");
    await layout("lower");
    await refresh({ price: 89000, stock: false });
    await checkText("phase", /품절/);
    await refresh({ price: 89000 });
    await ready();
    await checkText("listed", /89,000원/);
    await submit(89000, 1000);
    await click("dismiss");
    await refresh({ price: 82000 });
    await checkText("phase", /닫은 행사/);
    await refresh({ start: time + 2, stop: time + 12, price: 85000 });
    await checkText("phase", /시작 전/);
    await page.clock.fastForward(2000);
    await ready();
    await submit(85000, 1000);
    await page.clock.fastForward(9000);
    await checkText("result", /한도 이내/);
    await page.clock.fastForward(1000);
    await checkText("phase", /행사 종료/);
    await fresh();
    assert(await el("review").isHidden());
    await page.reload();
    await checkText("phase", /행사 종료/);
    await screenshot("expired");
    await layout("expired");
    await refresh({});
    await checkText("phase", /확인 보류/);
    await refresh({ start: time + 11 });
    await ready();
    for (const malformed of [
      [first],
      Buffer.from([255]),
      Buffer.from("[]"),
      Buffer.alloc(1000001),
      Buffer.from('{"bad":true}'),
    ]) {
      await submit(105000, 0);
      await upload(malformed);
      await fresh();
      await page.reload();
      await checkText("phase", /확인 보류/);
      await refresh({ start: time + 11 });
      await ready();
    }
    // Interrupt an asynchronous update before a single byte reaches the parser.
    // Persisted state must already have revoked permission to use the old row.
    await submit(105000, 0);
    await page.evaluate(() => {
      File.prototype.arrayBuffer = () => new Promise(() => {});
    });
    await el("file").setInputFiles({
      name: "rows.json",
      mimeType: "application/json",
      buffer: bytes,
    });
    await page.waitForFunction(
      () => document.getElementById("fileLabel").disabled,
    );
    await fresh();
    assert.equal(JSON.parse(await stored()).blocked, true);
    await page.reload();
    await checkText("phase", /확인 보류/);
    await refresh({ start: time + 11 });
    await ready();
    // A different tab closing this event must also revoke this tab's visible total.
    await submit(105000, 0);
    const second = await context.newPage();
    await second.goto(addr);
    await second.locator("#dismiss").click();
    await el("reopen").waitFor();
    await fresh();
    await checkText("phase", /닫은 행사/);
    await second.close();
    await click("reopen");
    await ready();
    await click("stop");
    assert.equal(await stored(), null);
    assert.equal(await el("newCap").inputValue(), "");
    assert.equal(await text("comparison"), "");
    await upload(large);
    assert.equal(await el("sku").locator("option").count(), 100);
    await layout("long list");
    await start(9999999999);
    await ready();
    assert.equal(await text("product"), payload);
    assert.equal(await page.evaluate(() => globalThis.pwned), undefined);
    assert.equal(await page.locator("img, #offer script").count(), 0);
    assert.equal(await stored(), null);
    await click("stop");
    await upload(large);
    await el("sku").press("End");
    await start(9999999999);
    await ready();
    await submit(9999999999, 9999999999);
    await checkText("result", /19,999,999,998원/);
    await page.locator("summary").press("Enter");
    await layout("longest text");
    await page.reload();
    assert(await el("empty").isVisible());

    // Failed reads, quota and deletion must not create a false persistence claim.
    await page.evaluate((k) => localStorage.setItem(k, ""), key);
    await page.reload();
    assert(await el("fault").isVisible());
    await click("erase");
    assert.equal(await stored(), null);
    await page.evaluate((k) => {
      localStorage.setItem("unrelated", "keep");
      localStorage.setItem(k, '{"bogus":1}');
    }, key);
    await page.reload();
    assert(await el("fault").isVisible());
    await click("erase");
    assert.equal(await stored(), null);
    assert.equal(
      await page.evaluate(() => localStorage.getItem("unrelated")),
      "keep",
    );
    await page.evaluate(() => {
      Storage.prototype.setItem = () => {
        throw new DOMException("quota", "QuotaExceededError");
      };
    });
    await click("demo");
    await ready();
    assert.equal(await stored(), null);
    await checkText("storage", /이 창에서만/);
    await checkText("warning", /저장할 수 없/);
    await page.reload();
    const before = page.waitForEvent("load");
    await click("demo");
    await before;
    await page.evaluate(() => {
      Storage.prototype.removeItem = () => {
        throw new Error("blocked");
      };
    });
    await click("stop");
    await checkText("warning", /지우지 못/);
    assert(await el("erase").isVisible());
    await page.reload();
    await click("stop");
    await page.addInitScript(() =>
      Object.defineProperty(window, "localStorage", {
        get() {
          throw new DOMException("denied", "SecurityError");
        },
      }),
    );
    await page.reload();
    await checkText("warning", /저장할 수 없/);
    await click("demo");
    await ready();
    await checkText("storage", /이 창에서만/);
    await click("stop");
    assert.deepEqual(faults, []);
    console.log(
      "FirstInbox Chromium verified a publisher download, browser restart, reloads, clock boundaries, keyboard, updates, dismiss/stop, storage failures and",
      layouts,
      "offline layouts.",
    );
  } finally {
    await context?.close();
    fs.rmSync(dir, { recursive: true, force: true });
  }
}
