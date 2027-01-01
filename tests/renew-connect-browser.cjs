"use strict";
const fs = require("node:fs"),
  path = require("node:path"),
  os = require("node:os"),
  vm = require("node:vm"),
  crypto = require("node:crypto"),
  assert = require("node:assert/strict");
const { execFileSync } = require("node:child_process"),
  { pathToFileURL } = require("node:url");
const root = path.resolve(__dirname, ".."),
  file = path.join(root, "docs/renew-connect.ko.html"),
  html = fs.readFileSync(file, "utf8");
const py = process.env.PYTHON || "python3";
const fixture = fs.readFileSync(
  path.join(root, "examples/renew-connect/products.tsv"),
  "utf8",
);
const payload = Buffer.from(
  html.split('id="kit">')[1].split("</script>")[0],
  "base64",
);
assert.ok(
  html.includes(crypto.createHash("sha256").update(payload).digest("hex")),
);
const context = {};
vm.runInNewContext(
  html.split('<script id="logic">')[1].split("</script>")[0],
  context,
);
const { parse, table, sampleData, consent, time } = context;
assert.equal(table(parse(fixture).good), fixture);
const now = 1800000000000,
  tsv = sampleData(now),
  { good } = parse(tsv);
assert.equal(good.length, 4);
assert.equal(good[0].end, now + 1020000);
assert.equal(table(good), tsv);
for (const bad of ["-00:00", "+14:01", "-15:00", "+04:60", ""])
  assert.throws(() => time("2032-01-31T14:00" + bad));
for (const bad of [
  "2032-02-31T10:00Z",
  "2032-03-15T24:00:00Z",
  "2032-03-15T21:59:60Z",
])
  assert.throws(() => time(bad));
assert.equal(time("2032-02-29T12:10+0900"), time("2032-02-29T03:10:00Z"));
const [head, row] = tsv.trim().split("\n");
assert.equal(parse(tsv + row.replace("CUP", "cup") + "\n").bad.length, 2);
assert.equal(parse(tsv + row.replace("CUP", "cup") + "\n").good.length, 3);
assert.equal(parse(tsv.replace("KR:::5000", "KR:::5000.5")).bad.length, 1);
assert.equal(parse(tsv.replace("CUP-01", "=123")).bad.length, 1);
assert.equal(parse(tsv.replace("95000", "115000")).bad.length, 1);
assert.equal(
  parse(
    tsv
      .replace("shipping", "shipping(country:price)")
      .replaceAll("KR:::", "KR:"),
  ).good.length,
  4,
);
assert.throws(() => parse(head + "\n" + row + "\t"));
assert.throws(() => parse(head + "\n" + row + '"'));
assert.throws(() => parse(head + "\n" + (row + "\n").repeat(2001)));
for (const vals of [
  [good[0], "100000", false, now],
  [good[1], "100000", true, now],
  [good[2], "100000", true, now],
  [good[3], "100000", true, now],
  [good[0], "100000", true, good[0].end],
  [good[0], "1e6", true, now],
])
  assert.equal(consent(...vals), null);
assert.equal(consent(good[0], "100000", true, now).until, good[0].end / 1000);
const csv =
  "\uFEFF" +
  head.replaceAll("\t", ",") +
  ",title\r\n" +
  row.replaceAll("\t", ",") +
  ',"<img src=x>,""abc""\n=abc"\r\n';
assert.equal(parse(csv).good.length, 1);
assert.equal(table(parse(csv).good), head + "\n" + row + "\n");
assert.equal(payload.readUInt32LE(), 0x04034b50);
const built = path.join(root, "artifacts/OfferWatch-Connect.zip");
if (fs.existsSync(built)) assert.deepEqual(fs.readFileSync(built), payload);
console.log(
  "ZIP, strict TSV/CSV, dates, budget, private consent and duplicates verified",
);
async function exercise() {
  const { chromium } = require("playwright");
  const rootDir = fs.mkdtempSync(path.join(os.tmpdir(), "ow-connect-test-"));
  const browser = await chromium.launch({ args: ["--disable-gpu"] });
  try {
    const p = await browser.newPage({ locale: "ko-KR", acceptDownloads: true });
    const errors = [],
      network = [];
    p.on("pageerror", (e) => errors.push(String(e)));
    p.on("console", (m) => {
      if (m.type() === "error") errors.push(m.text());
    });
    await p.route(/^https?:/, (r) => {
      network.push(1);
      return r.abort();
    });
    await p.goto(pathToFileURL(file).href);
    const loc = (s) => p.locator("#" + s),
      click = (s) => loc(s).click();
    assert.match(await loc("status").textContent(), /한도와 같아요/);
    for (const w of [320, 360, 390, 480, 768, 830, 900, 1180, 1440]) {
      await p.setViewportSize({ width: w, height: 900 });
      const bad = await p.evaluate(() =>
        [...document.querySelectorAll("body,section,button,.box,header")]
          .filter((el) => el.scrollWidth > el.clientWidth + 1)
          .map((el) => el.tagName),
      );
      assert.deepEqual(bad, [], String(w));
      if (process.env.OW_PREVIEW && [390, 1180].includes(w))
        await p.screenshot({
          path: path.join(process.env.OW_PREVIEW, "connect-" + w + ".png"),
          fullPage: true,
        });
    }
    const get = async (id, name) => {
      const [dl] = await Promise.all([p.waitForEvent("download"), click(id)]);
      assert.equal(dl.suggestedFilename(), name);
      const out = path.join(rootDir, name);
      await dl.saveAs(out);
      return fs.readFileSync(out);
    };
    const use = (...args) =>
      JSON.parse(
        execFileSync(
          py,
          ["-I", "-B", "-S", "./OfferWatch-Connect.zip", ...args],
          { cwd: rootDir },
        ),
      );
    assert.deepEqual(await get("zip", "OfferWatch-Connect.zip"), payload);
    assert.ok(await loc("watch").isDisabled());
    await loc("agree").focus();
    await p.keyboard.press("Space");
    assert.ok(await loc("watch").isEnabled());
    await loc("sku").selectOption("BAG-02");
    assert.ok(await loc("agree").isDisabled());
    await loc("limit").fill("103500");
    await loc("agree").check();
    await loc("limit").fill("103499");
    assert.ok(await loc("watch").isDisabled());
    await click("sample");
    await loc("agree").check();
    const data = await get("products", "products.tsv"),
      privateFile = await get("watch", "watch.json");
    assert.deepEqual(JSON.parse(privateFile).items, [["CUP-01", 100000]]);
    assert.equal(data.includes("100000"), false);
    assert.equal(use("inspect", "products.tsv").usable, 4);
    const state = use("status");
    assert.equal(state.state, "watching");
    assert.equal(state.next, JSON.parse(privateFile).until - 900);
    assert.equal(use("config").mcpServers.offerwatch.args[4], "serve");
    const upload = async (raw) => {
      await loc("upload").setInputFiles({
        name: "offers.csv",
        mimeType: "text/csv",
        buffer: Buffer.from(raw),
      });
      await p.waitForFunction(
        () =>
          !document.getElementById("problems").textContent.includes("확인 중"),
      );
    };
    await upload(csv);
    assert.ok(await loc("watch").isDisabled());
    assert.equal(await loc("limit").inputValue(), "");
    assert.equal(await p.locator("img").count(), 0);
    assert.equal(
      (await get("products", "products.tsv")).toString(),
      head + "\n" + row + "\n",
    );
    await upload("invalid");
    assert.ok(await loc("products").isDisabled());
    await upload(Buffer.from([0xc0, 0xaf]));
    assert.match(await loc("problems").innerText(), /UTF-8/);
    await upload(tsv + row + "\n");
    assert.match(await loc("problems").innerText(), /중복/);
    await upload(Buffer.alloc(4 * 1024 * 1024 + 1));
    assert.ok(await loc("products").isDisabled());
    assert.deepEqual([errors, network], [[], []]);
    console.log(
      "Offline UI, 9 widths, consent, upload, private and retail downloads, actual ZIP and MCP config OK",
    );
  } finally {
    await browser.close();
    fs.rmSync(rootDir, { recursive: true, force: true });
  }
}
if (!process.argv.includes("--data-only"))
  exercise().catch((e) => {
    console.error(e);
    process.exitCode = 1;
  });
