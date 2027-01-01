"use strict";
// Optional local Playwright smoke test. Runs from a checkout or the unpacked kit.
const assert = require("node:assert/strict");
const { execFileSync } = require("node:child_process");
const fs = require("node:fs");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const { gunzipSync } = require("node:zlib");
const { chromium } = require("playwright");
const root = path.resolve(__dirname, "..");
const docs = path.join(root, "docs/aisle.ko.html");
const html = fs.existsSync(docs) ? docs : path.join(root, "aisle.ko.html");
const url = pathToFileURL(html).href;
const A = require(path.join(root, "tools/aisle.js"));
const sample = fs.readFileSync(path.join(root, "examples/twin/pricewindow-third.csv"), "utf8");
const csv = sample.replace("스탠드", "PRIVATE-TITLE").replace(",LAMP,", ",PRIVATE-LAMP,");
const prices = (input) =>
  input
    .trim()
    .split(/\r?\n/)
    .slice(1)
    .filter((line) => !line.includes("shopify,0,DENY"))
    .map((line) => {
      const fields = line.split(",");
      return [fields[4], fields[7]];
    });
const sorted = (list) => list.slice().sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0));

// Read only whitelisted regular members. Never write archive paths to disk.
function inspect(bytes, parts) {
  const files = execFileSync(
    "python3",
    [
      "-I",
      "-B",
      "-c",
      String.raw`
import base64,io,json,stat,sys,zipfile
n=int(sys.argv[1])
expected={"catalog.json"} | {"part-"+str(i).zfill(3 if n==256 else 2)+".json.gz" for i in range(n)}
with zipfile.ZipFile(io.BytesIO(sys.stdin.buffer.read())) as z:
    names=z.namelist()
    if set(names)!=expected or len(names)!=len(expected): raise ValueError("unexpected ZIP member")
    if sum(f.file_size for f in z.infolist())>2**20: raise ValueError("large test ZIP")
    for f in z.infolist():
        if f.orig_filename!=f.filename or stat.S_IFMT(f.external_attr>>16) not in (0,stat.S_IFREG):
            raise ValueError("unexpected member type")
    print(json.dumps({k:base64.b64encode(z.read(k)).decode("ascii") for k in names}))
`,
      String(parts),
    ],
    { input: bytes, encoding: "utf8", maxBuffer: 2 ** 21, timeout: 5000 },
  );
  return new Map(
    Object.entries(JSON.parse(files)).map(([name, b64]) => [name, Buffer.from(b64, "base64")]),
  );
}
async function download(page, selector, ext) {
  const [file] = await Promise.all([page.waitForEvent("download"), page.click(selector)]);
  try {
    assert.match(file.suggestedFilename(), ext);
    assert.equal(await file.failure(), null);
    return fs.readFileSync(await file.path());
  } finally {
    await file.delete();
  }
}
async function guarded(page) {
  for (const id of ["zip", "fixed"]) {
    const control = page.locator("#" + id);
    assert.equal(await control.count(), 1);
    assert.ok(
      (await control.isHidden()) || (await control.isDisabled()),
      id + " was available before approval",
    );
  }
  assert.equal(await page.isChecked("#approve"), false);
}
async function exported(page, parts, input) {
  await guarded(page);
  await page.check("#approve");
  const fixed = (await download(page, "#fixed", /\.txt$/i)).toString("utf8");
  const { prices: listed, ...spec } = A.read(fixed);
  assert.equal(spec.parts, parts);
  assert.equal(spec.scope.currency, "KRW");
  assert.deepEqual(sorted(listed), sorted(prices(input)));
  if (input === csv) assert.equal(spec.scope.store, "test");
  const zip = inspect(await download(page, "#zip", /\.zip$/i), parts);
  const catalog = JSON.parse(zip.get("catalog.json").toString("utf8"));
  assert.deepEqual(catalog, { v: 1, ...spec });
  const lines = fixed.slice(0, -1).split("\n");
  assert.equal(lines.length, parts);
  const recovered = [];
  for (let i = 0; i < parts; i++) {
    const name = "part-" + String(i).padStart(parts === 256 ? 3 : 2, "0") + ".json.gz";
    const actual = gunzipSync(zip.get(name), { maxOutputLength: 2 ** 18 });
    const expected = Buffer.from(lines[i].trimEnd(), "ascii");
    assert.deepEqual(actual, expected, name);
    const data = JSON.parse(actual);
    assert.equal(data[8], parts);
    assert.equal(data[9], i);
    recovered.push(...data[10]);
  }
  assert.deepEqual(sorted(recovered), sorted(prices(input)));
  assert.doesNotMatch(fixed, /PRIVATE-TITLE|PRIVATE-FILENAME/);
}
async function fit(page, width) {
  const overflow = await page.evaluate(() => {
    const bad = [];
    if (document.documentElement.scrollWidth > innerWidth + 1) bad.push("document");
    for (const el of document.querySelectorAll(
      "main,section,article,button,fieldset,select,#verdict",
    )) {
      if (el.getClientRects().length && el.scrollWidth > el.clientWidth + 2)
        bad.push(el.id || el.tagName);
    }
    return bad;
  });
  assert.deepEqual(overflow, [], "clipped at " + width + "px: " + overflow.join(", "));
}
async function demo(page, width) {
  await page.waitForFunction(() => /[1-9]/.test(document.querySelector("#bodyBytes").textContent));
  assert.equal(await page.inputValue("#parts"), "4");
  assert.equal(await page.inputValue("#sku"), "LAMP");
  assert.equal(await page.inputValue("#cap"), "100000");
  assert.equal(await page.inputValue("#extra"), "2000");
  assert.match(await page.textContent("#count"), /10/);
  assert.match(await page.textContent("#bodyBytes"), /[1-9]/);
  assert.match(await page.textContent("#verdict"), /100,000\s*원/);
  await guarded(page);
  await fit(page, width);
  await page.fill("#extra", "3000");
  await page.locator("#extra").blur();
  assert.match(await page.textContent("#verdict"), /101,000\s*원/);
  assert.match(await page.textContent("#verdict"), /초과/);
  await fit(page, width);
  await page.fill("#extra", "2000");
  await page.locator("#extra").blur();
  if (width === 360) await exported(page, 4, sample);
  if (width === 1280) {
    await page.selectOption("#parts", "256");
    await exported(page, 256, sample);
  }
}
const choose = (page, body) =>
  page.setInputFiles("#csv", {
    name: "PRIVATE-FILENAME.csv",
    mimeType: "text/csv",
    buffer: Buffer.from(body),
  });
async function shop(page, width) {
  await page.click("#openShop");
  await guarded(page);
  assert.equal(await page.inputValue("#parts"), "1");
  await choose(page, csv);
  await page.fill("#store", "test");
  const observed = await page.evaluate(() => {
    const then = new Date(Date.now() - 60000);
    return new Date(then.getTime() - then.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
  });
  await page.fill("#observed", observed);
  assert.equal(await page.isChecked("#confirm"), false);
  await page.check("#confirm");
  await page.click("#build");
  await page.waitForFunction(
    () =>
      document.querySelector("#count").textContent.includes("10") &&
      document.querySelector("#approve").getClientRects().length > 0 &&
      !document.querySelector("#approve").disabled,
  );
  await fit(page, width);
  await exported(page, 1, csv);
  await page.uncheck("#approve");
  await guarded(page);
  await page.check("#approve");
  if (width === 800) await page.uncheck("#confirm");
  else await choose(page, sample);
  await guarded(page);
  if (width === 360) {
    const withdrawn = sample.replaceAll("shopify,3,DENY", "shopify,0,DENY");
    await choose(page, withdrawn);
    await page.check("#confirm");
    await page.click("#build");
    await page.waitForSelector("#status.error");
    await guarded(page);
    await page.check("#empty");
    await page.check("#confirm");
    await page.click("#build");
    await page.waitForSelector("#output");
    assert.ok(await page.isHidden(".agent"));
    assert.match(await page.textContent("#groupNote"), /빈 가격표/);
    await exported(page, 1, withdrawn);
    await choose(page, csv);
    assert.equal(await page.isChecked("#empty"), false);
    await guarded(page);
  }
  await page.click("#clear");
  await guarded(page);
  await page.click("#demo");
  await page.waitForFunction(() => document.querySelector("#sku").value === "LAMP");
  assert.equal(await page.inputValue("#sku"), "LAMP");
  await guarded(page);
}
async function timing(page, width) {
  await page.click("#whenTab");
  await page.waitForSelector("#timeline");
  assert.equal(await page.textContent("#noticeCount"), "5 / 5개");
  assert.equal(await page.textContent("#evenCount"), "3 / 5개");
  await fit(page, width);
  await page.click("#changed");
  assert.equal(await page.textContent("#noticeCount"), "1 / 4개");
  assert.equal(await page.textContent("#evenCount"), "4 / 4개");
  for (const [arrival, seen, times] of [
    ["inside", 2, "2 · 6"],
    ["0", 4, "3 · 7"],
    ["5", 1, "2 · 8"],
    ["8", 1, "2 · 8"],
  ]) {
    await page.selectOption("#arrival", arrival);
    assert.equal(await page.textContent("#repairCount"), seen + " / 4개");
    assert.ok((await page.textContent("#repairTime")).startsWith(times));
    await fit(page, width);
  }
  await page.selectOption("#arrival", "0");
  await page.check("#resetOnly");
  assert.equal(await page.textContent("#repairCount"), "4 / 4개");
  assert.match(await page.textContent("#repairLabel"), /철회/);
  await page.uncheck("#resetOnly");
  await page.selectOption("#budget", "4");
  assert.equal(await page.textContent("#noticeCount"), "4 / 4개");
  await page.check("#preferStarts");
  assert.match(await page.textContent("#noticeTime"), /1 · 2 · 4 · 8/);
  await fit(page, width);
  const base = Math.floor(Date.now() / 1000);
  const iso = (t) => new Date(t * 1000).toISOString();
  const raw =
    "id,sale_price_effective_date,title,feed_label,sale_price\nLAMP," +
    iso(base + 3600) +
    "/" +
    iso(base + 7200) +
    ",PRIVATE-TITLE,KR,98000 KRW";
  const load = async (body) =>
    page.setInputFiles("#whenFile", {
      name: "PRIVATE.csv",
      mimeType: "text/csv",
      buffer: Buffer.from(body),
    });
  await page.fill("#whenStore", "demo");
  await load(raw);
  await page.click("#readDates");
  await page.waitForSelector("#scheduleReview");
  await fit(page, width);
  assert.ok(await page.isDisabled("#exportDates"));
  await page.check("#allowDates");
  const bytes = await download(page, "#exportDates", /^offerwatch-when-\d+\.json$/);
  const body = bytes.toString("utf8");
  assert.doesNotMatch(body, /PRIVATE|98000/);
  const { scope, created, windows } = JSON.parse(body);
  assert.deepEqual(windows, [["LAMP", base + 3600, base + 7200]]);
  assert.deepEqual(scope, { store: "demo", edition: "one", country: "KR", currency: "KRW" });
  const { timer } = require("../tools/when_agent.cjs");
  const grant = {
    scope,
    created,
    items: ["LAMP"],
    approved: true,
    registeredAt: base - 1,
    until: base + 9000,
    slots: [base + 100, base + 3600, base + 8000],
    budget: 1,
    reserve: 30,
    slack: 5,
    strategy: "announced",
    localId: "device",
  };
  const agent = timer(body, grant);
  assert.deepEqual(agent.times, [base + 3600]);
  assert.equal(agent.advance(base + 3601).state, "read");
  assert.equal(timer(body, grant, agent.checkpoint()).advance(base + 3602).state, "closed");
  await page.fill("#whenStore", "other");
  assert.ok(await page.isHidden("#scheduleReview"));
  assert.ok(!(await page.isChecked("#allowDates")));
  await load(raw.replace("KRW", "USD"));
  await page.click("#readDates");
  await page.waitForSelector("#whenStatus.error");
  assert.ok(await page.isDisabled("#exportDates"));
  await page.click("#wipeDates");
  assert.equal(await page.inputValue("#whenFile"), "");
  await page.click("#todayTab");
  await page.waitForSelector("#output");
}
(async () => {
  const browser = await chromium.launch({ headless: true });
  try {
    for (const width of [360, 800, 1280]) {
      const context = await browser.newContext({
        viewport: { width, height: 900 },
        offline: true,
        serviceWorkers: "block",
        acceptDownloads: true,
        locale: "ko-KR",
        timezoneId: "Asia/Seoul",
      });
      const errors = [],
        requests = [];
      context.on("request", (r) => requests.push(r.url()));
      await context.route("**/*", (route) =>
        route.request().url() === url ? route.continue() : route.abort(),
      );
      const page = await context.newPage();
      page.setDefaultTimeout(7000);
      page.on("pageerror", (e) => errors.push(e.message));
      page.on("websocket", (s) => errors.push(s.url()));
      page.on("dialog", async (d) => {
        errors.push(d.type());
        await d.dismiss();
      });
      await page.addInitScript(() => {
        window.aislePolicyFailures = [];
        document.addEventListener("securitypolicyviolation", (e) =>
          window.aislePolicyFailures.push(e.violatedDirective),
        );
      });
      await page.goto(url);
      const policy = await page
        .locator('meta[http-equiv="Content-Security-Policy" i]')
        .getAttribute("content");
      const directives = policy.split(";").map((s) => s.trim());
      for (const d of [
        "default-src 'none'",
        "connect-src 'none'",
        "form-action 'none'",
        "base-uri 'none'",
      ])
        assert.ok(directives.includes(d), d);
      await demo(page, width);
      await shop(page, width);
      await timing(page, width);
      assert.deepEqual(await page.evaluate(() => window.aislePolicyFailures), []);
      assert.deepEqual(errors, []);
      assert.deepEqual(requests, [url]);
      await context.close();
    }
    console.log(
      "Aisle offline: 360/800/1280, cart, consent, ZIP, fresh dates, agent clock and restart OK",
    );
  } finally {
    await browser.close();
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
