"use strict";

const test = require("node:test"),
  assert = require("node:assert/strict");
const fs = require("node:fs"),
  path = require("node:path"),
  os = require("node:os");
const { createHash } = require("node:crypto");
const { pathToFileURL } = require("node:url");
const { execFileSync } = require("node:child_process");
const feed = require("../tools/lantern_latch_feed.js");

const file = path.resolve(__dirname, "../docs/lantern-latch-feed.ko.html");
const html = fs.readFileSync(file, "utf8");
const zip = Buffer.from(
  html.match(/const embeddedKit = "([A-Za-z0-9+/=]+)";/)[1],
  "base64",
);

test("only the bundled script and style have execution permission", () => {
  const parts = ["style", "script"].map((tag) => {
    const items = Array.from(
      html.matchAll(new RegExp("<" + tag + ">(.*?)</" + tag + ">", "gs")),
    );
    assert.equal(items.length, 1);
    return (
      tag +
      "-src 'sha256-" +
      createHash("sha256").update(items[0][1]).digest("base64") +
      "'"
    );
  });
  assert.equal(
    html.match(/http-equiv="Content-Security-Policy" content="([^"]+)"/)[1],
    [
      "default-src 'none'",
      ...parts,
      "connect-src 'none'",
      "base-uri 'none'",
      "form-action 'none'",
    ].join("; "),
  );
  assert.doesNotMatch(
    html,
    /(?:innerHTML|\.insertAdjacentHTML|document\.write|localStorage|sessionStorage|indexedDB|XMLHttpRequest|fetch\(|\.sendBeacon|<form\b|<iframe\b)/i,
  );
  const ids = [...html.matchAll(/\sid="([^"]+)"/g)].map((m) => m[1]);
  assert.equal(ids.length, new Set(ids).size);
});

function feeds() {
  return [99000, 100001, 98000, 100000].map((price) =>
    [
      "id,price,availability,shipping,title",
      "Z2," + price + ' KRW,in_stock,KR:::0 KRW,"<img src=fake> 나의 매장"',
      "A1,104000 KRW,in_stock,KR:::0 KRW,DEMO",
      "BAD,92000 KRW,in_stock,,MISSING",
    ].join("\r\n"),
  );
}

test("catalog never reveals budget via item ordering, held rows or irrelevant fields", () => {
  const rows = feed.compare(feeds(), 100000, "Test");
  const catalog = feed.catalog(rows);
  for (const cap of [99000, 100000, 100001, 104000]) {
    const alt = feed
      .compare(feeds(), cap, "Test")
      .sort((a, b) => Number(!!b.origin) - Number(!!a.origin));
    assert.equal(feed.catalog(alt), catalog);
    assert.equal(feed.catalog(alt.reverse()), catalog);
    assert.equal(
      feed.watches(alt, "Z2 99999\nA1 80000"),
      feed.watches(rows, "Z2 99999\r\nA1 80000\r\n"),
    );
  }
  assert.deepEqual(
    catalog
      .trimEnd()
      .split("\n")
      .map((s) => JSON.parse(s).sku),
    ["A1", "Z2"],
  );
  assert.doesNotMatch(catalog, /BAD|DEMO|title|[가-힣]|cap|code|<img/);
  for (const value of [
    "",
    "Z2 10\nZ2 100000",
    "BAD 1",
    "A1 0",
    "z2 120000",
    "Z2 123.1",
    "A1 1e6",
    "A1 1234567890123",
    "A1 1\n\n",
    "A1 -1",
  ]) {
    assert.throws(() => feed.watches(rows, value));
  }
  assert.throws(() => feed.catalog(rows.filter((r) => r.reason)));
});

function exercise(bundle, watch, record) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "실습 ZIP "));
  try {
    fs.writeFileSync(path.join(dir, "실행.zip"), bundle);
    fs.writeFileSync(path.join(dir, "private.json"), watch);
    const check = (command, data) =>
      JSON.parse(
        execFileSync(
          "python3",
          ["-I", "-B", "실행.zip", command, "private.json"],
          { cwd: dir, input: data, timeout: 10000 },
        ),
      );
    if (record.catalog) {
      assert.deepEqual(check("scan", record.catalog), {
        catalog: 2,
        checked: 2,
        rechecks: [{ sku: "Z2", origin: 3 }],
        may_display: false,
      });
    } else {
      for (const data of [record.json, record.html]) {
        assert.deepEqual(check("check", data), {
          origin: 3,
          result: "recheck",
          may_display: false,
        });
      }
    }
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
}

test("a copy of the HTML alone carries an executable kit for both reader paths", () => {
  const rows = feed.compare(feeds(), 100000, "Test");
  exercise(zip, feed.watches(rows, "Z2 100000\nA1 90000"), {
    catalog: feed.catalog(rows),
  });
  exercise(zip, rows[0].watchJson, {
    json: rows[0].publicJson,
    html: rows[0].publicHtml,
  });
});

if (process.env.LANTERN_FEED_BROWSER === "1") {
  test(
    "offline file import, keyboard, download, Python check and scan, stale load and reset",
    { timeout: 65000 },
    async () => {
      const { chromium } = require("playwright");
      const browser = await chromium.launch();
      try {
        const page = await browser.newPage({
          offline: true,
          serviceWorkers: "block",
          locale: "ko-KR",
          acceptDownloads: true,
        });
        const unexpected = [];
        const url = pathToFileURL(file).href;
        page.on("request", (r) => {
          if (r.url() !== url) unexpected.push(r.url());
        });
        page.on("pageerror", (e) => unexpected.push(e.message));
        page.on("console", (m) => {
          if (m.type() === "error") unexpected.push(m.text());
        });
        await page.goto(url);
        page.setDefaultTimeout(4500);
        const by = (id) => page.locator("#" + id);
        const read = (id) => by(id).textContent();
        async function save(id, name) {
          const [download] = await Promise.all([
            page.waitForEvent("download"),
            by(id).click(),
          ]);
          assert.equal(download.suggestedFilename(), name);
          return fs.readFileSync(await download.path());
        }
        const resize = async () => {
          for (const width of [320, 375, 412, 720, 840, 1260]) {
            await page.setViewportSize({ width, height: 810 });
            assert.ok(
              await page.evaluate(
                () => document.documentElement.scrollWidth <= innerWidth,
              ),
              String(width),
            );
          }
        };
        await resize();
        assert.deepEqual(
          await Promise.all(["hits", "lost", "held"].map(read)),
          ["2개", "1개", "1개"],
        );
        const bundle = await save("kit", "OfferWatch-Latch.zip");
        assert.ok(bundle.equals(zip));
        await by("item").selectOption("BAG02");
        await by("cap").fill("");
        assert.ok(await by("exports").isHidden());
        await by("cap").fill("100000");
        assert.equal(await by("item").inputValue(), "BAG02");
        await by("item").selectOption("PEN04");
        assert.ok(await by("exports").isHidden());
        assert.match(await read("why"), /배송비/);
        await page.locator("#format summary").press("Enter");
        const sample = await save(
          "templates button:first-child",
          "example-01.csv",
        );
        assert.match(sample.toString(), /LOC01,95000 KRW/);
        const batch = feeds().map((s, i) => ({
          name: "한글-" + i + ".csv",
          mimeType: "text/csv",
          buffer: Buffer.from(s),
        }));
        [batch[1], batch[2]] = [batch[2], batch[1]];
        const load = async (files) => by("files").setInputFiles(files);
        const run = async () => {
          await by("confirm").check();
          await by("run").click();
        };
        await load(batch);
        assert.ok(await by("report").isHidden());
        assert.ok(await by("run").isDisabled());
        await by("confirm").check();
        await page
          .getByRole("button", { name: "2번 파일 아래로" })
          .press("Enter");
        assert.ok(await by("run").isDisabled());
        assert.match(await read("order"), /한글-1.csv.*한글-2.csv/);
        await run();
        await by("report").waitFor();
        assert.equal(await by("item").inputValue(), "Z2");
        assert.equal(await page.locator("img").count(), 0);
        const json = await save("json", "public.json"),
          table = await save("html", "public.html");
        const watch = await save("private", "watch.json");
        exercise(bundle, watch, { json, html: table });
        assert.equal(watch.toString(), await read("privateText"));
        assert.doesNotMatch(json.toString(), /가게|매장|한글|title|cap|code/);
        await page.locator("#multi summary").press("Enter");
        const catalog = await save("catalog", "catalog.jsonl");
        await by("add").click();
        await by("add").click();
        assert.match(await read("watchError"), /중복/);
        await by("item").selectOption("A1");
        await by("cap").fill("90000");
        await by("add").click();
        const watches = await save("watches", "watches.jsonl");
        assert.equal(await by("wishlist").inputValue(), "Z2 100000\nA1 90000");
        assert.ok((await save("catalog", "catalog.jsonl")).equals(catalog));
        exercise(bundle, watches, { catalog });
        await resize();
        await page.getByRole("button", { name: "1번 파일 삭제" }).click();
        assert.ok(await by("report").isHidden());
        assert.equal(await by("wishlist").inputValue(), "");
        await load([{ ...batch[0], buffer: Buffer.from([0xff, 0xfe]) }]);
        await run();
        await by("error").waitFor();
        assert.match(await read("error"), /UTF-8/);
        assert.ok(await by("exports").isHidden());
        await by("example").click();
        await load(batch);
        await page.evaluate(() => {
          const read = File.prototype.arrayBuffer;
          File.prototype.arrayBuffer = function () {
            return new Promise((resolve) => {
              window.resumeRead = () => resolve(read.call(this));
            });
          };
        });
        await run();
        await page.waitForFunction(
          () => typeof window.resumeRead === "function",
        );
        await by("clear").click();
        await page.evaluate(() => window.resumeRead());
        await page.waitForTimeout(100);
        assert.ok(await by("report").isHidden());
        assert.ok(await by("multi").isHidden());
        assert.equal(await read("privateText"), "");
        assert.equal(await by("cap").inputValue(), "");
        assert.deepEqual(unexpected, []);
      } finally {
        await browser.close();
      }
    },
  );
}
