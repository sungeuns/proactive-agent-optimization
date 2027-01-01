"use strict";

const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs"),
  os = require("node:os"),
  path = require("node:path");
const { pathToFileURL } = require("node:url");
const { execFileSync } = require("node:child_process");
const feed = require("../tools/lantern_latch_feed.js");
const chain = require("../tools/lantern_latch_chain.js");
const pagePath = path.resolve(__dirname, "../docs/lantern-latch-feed.ko.html");
const sample = [99000, 100001, 98000, 100000, 100004, 98000];
function csv(n, price = sample[n]) {
  const at = new Date(Date.UTC(2026, 5, 4, 0, n)).toISOString();
  return (
    "\uFEFFid,price,shipping(country:price),availability,observed_at,title\r\n" +
    "L1,95000 KRW,KR:" +
    (price - 95000) +
    " KRW,in_stock," +
    at +
    ",한글 상품\r\n"
  );
}
const row = (files, cap = 100000, name = "Start") =>
  feed.compare(files, cap, name)[0];
const digest = chain.fingerprint;
test("the overlap and time must agree, only the selected product and public facts are carried forward", async () => {
  const a = [csv(0), csv(1)],
    b = [csv(1), csv(2), csv(3)];
  const hash = await digest(a[1]),
    end = await digest(b.at(-1));
  const original = chain.start(row(a), hash);
  const updated = chain.extend(original, row(b, 8, "Other"), hash, end);
  assert.equal(updated.publicJson, row([a[0], ...b]).publicJson);
  assert.equal(chain.first(row(a)), chain.first(row(a, 1)));
  assert.equal(updated.seller, chain.start(row([a[0], ...b]), end));
  assert.doesNotMatch(
    original + updated.seller,
    /cap|code|watch|한글 상품|Other/,
  );
  assert.equal(JSON.parse(updated.publicJson).series, "Start");
  const changed = await digest(b[0].replace("한글", "다른"));
  assert.throws(() => chain.extend(original, row(b), changed, end));
  assert.throws(() => chain.extend(original, row(b), hash, hash));
  assert.throws(() =>
    chain.extend(original, row([csv(0, 100001), csv(2)]), hash, end),
  );
  assert.throws(() =>
    chain.extend(original, row([csv(1, 100002), csv(2)]), hash, end),
  );
  for (const bad of [
    original + "\n",
    original.replace('"item":1', '"item":2'),
    original.replace('"version":1', '"version":1,"version":1'),
    original.replace('"first":1', '"first":2'),
    original.replace("L1", "L2"),
    original.replace("Start", "<img>"),
    original.replace("100001", "1.5"),
    "null",
    "[]",
    "x".repeat(4097),
  ]) {
    assert.throws(() => chain.extend(bad, row(b), hash, end));
  }
  const none = row(a.map((s) => s.replace(/2026-[^,]+,/u, ",")));
  assert.ok(!chain.dated(none));
  assert.throws(() => chain.start(none, hash));
  assert.ok(
    !chain.dated(row(a.map((s) => s.replace("in_stock", "out_of_stock")))),
  );
});

test("165 observations in separate sessions retain just the last 33 relevant peaks", async () => {
  for (const values of [
    Array.from({ length: 165 }, (_, i) => 102000 - i),
    Array.from({ length: 165 }, (_, i) => 99990 + ((i * 17) % 21)),
    Array(165).fill(100000),
  ]) {
    const inputs = values.map((v, i) => csv(i, v));
    const hashes = await Promise.all(inputs.map(digest));
    let prior = chain.start(row(inputs.slice(0, 2)), hashes[1]);
    for (let start = 1; start < 164;) {
      const stop = Math.min(start + 1 + ((start * 17) % 32), 164);
      const next = chain.extend(
        prior,
        row(inputs.slice(start, stop + 1), 32, "Reload"),
        hashes[start],
        hashes[stop],
      );
      const doc = JSON.parse(next.publicJson);
      const active = values.slice(0, stop + 1);
      const first = Math.max(1, stop - 31);
      const peaks = active.flatMap((x, i) =>
        i >= first - 1 && x > Math.max(...active.slice(i + 1))
          ? [[i + 1, x]]
          : [],
      );
      assert.equal(doc.first, first);
      assert.equal(doc.seq, stop + 1);
      assert.deepEqual(doc.peaks, [["00000", "99999", peaks]]);
      prior = next.seller;
      start = stop;
    }
  }
});

if (process.env.LANTERN_FEED_BROWSER === "1") {
  test(
    "fresh browser sessions extend a private watch already acknowledged by an isolated agent",
    { timeout: 55000 },
    async () => {
      const { chromium } = require("playwright");
      const folder = fs.mkdtempSync(path.join(os.tmpdir(), "연속 실습 "));
      const browser = await chromium.launch();
      try {
        const url = pathToFileURL(pagePath).href,
          issues = [];
        const run = (parts, body) =>
          JSON.parse(
            execFileSync(
              "python3",
              ["-I", "-B", "kit.zip", "follow", ...parts.split(" ")],
              { cwd: folder, input: body || "", timeout: 10000 },
            ),
          );
        let page;
        const loc = (id) => page.locator("#" + id);
        async function save(id, name) {
          const [d] = await Promise.all([
            page.waitForEvent("download"),
            loc(id).click(),
          ]);
          assert.equal(d.suggestedFilename(), name);
          return fs.readFileSync(await d.path());
        }
        async function open(indices, cap) {
          if (page) await page.close();
          page = await browser.newPage({
            offline: true,
            acceptDownloads: true,
            serviceWorkers: "block",
            locale: "ko-KR",
          });
          page.on("request", (r) => {
            if (r.url() !== url) issues.push(r.url());
          });
          page.on("pageerror", (e) => issues.push(e.message));
          page.setDefaultTimeout(5000);
          await page.goto(url);
          await loc("files").setInputFiles(
            indices.map((i) => ({
              name: "가격표-" + i + ".csv",
              mimeType: "text/csv",
              buffer: Buffer.from(csv(i)),
            })),
          );
          await loc("cap").fill(String(cap));
          await loc("confirm").check();
          await loc("run").click();
          await loc("follow").waitFor();
          await page.locator("#follow > summary").press("Enter");
          await loc("bridge").waitFor();
          assert.doesNotMatch(
            await loc("completeCommand").textContent(),
            /withdraw/,
          );
          assert.ok(await page.locator("#follow details pre").isHidden());
        }
        const attach = (buffer) =>
          loc("previous").setInputFiles({
            name: "이전 판매자 파일.json",
            mimeType: "application/json",
            buffer,
          });
        await open([0, 1, 2], 100000);
        fs.writeFileSync(
          path.join(folder, "kit.zip"),
          await save("kit", "OfferWatch-Latch.zip"),
        );
        const watch = await save("private", "watch.json");
        fs.writeFileSync(path.join(folder, "watch.json"), watch);
        const first = await save("baseline", "first.json");
        const end = await save("json", "public.json");
        const seller = await save("seller", "seller-3.json");
        assert.equal(run("init my.db watch.json 1", first).status, "started");
        const found = run("sync my.db 3", end);
        assert.equal(found.pending.origin, 3);
        assert.equal(found.may_display, false);
        assert.deepEqual(run("sync my.db 3", end).pending, found.pending);
        assert.equal(run("ack my.db 3").pending, null);
        await open([2, 3], 25000);
        await attach(Buffer.from("not a record"));
        await loc("linkError").waitFor();
        assert.ok(await loc("continued").isHidden());
        await attach(seller);
        await loc("continued").waitFor();
        const updated = await save("nextSeller", "seller-4.json");
        const second = await save("nextBoard", "next-4.json");
        assert.equal(run("sync my.db 4", second).pending, null);
        assert.equal(JSON.parse(second).series, JSON.parse(watch).series);
        assert.ok(await loc("seller").isDisabled());
        await open([3, 4, 5], 100);
        await attach(seller);
        await loc("linkError").waitFor();
        assert.ok(await loc("continued").isHidden());
        await attach(updated);
        await loc("continued").waitFor();
        for (const width of [320, 375, 760, 1160]) {
          await page.setViewportSize({ width, height: 900 });
          assert.equal(
            await page.evaluate(() => document.documentElement.scrollWidth),
            width,
          );
        }
        assert.ok(await loc("fresh").isHidden());
        assert.match(await loc("finishNext").textContent(), /ack my\.db 6$/);
        const next = await save("nextBoard", "next-6.json");
        assert.equal(run("sync my.db 6", next).pending.origin, 6);
        assert.equal(run("withdraw my.db").pending, null);
        assert.equal(run("sync my.db 6", next).status, "withdrawn");
        assert.equal(run("sync my.db 6", next).pending, null);
        await loc("cap").fill("102000");
        assert.ok(await loc("continued").isHidden());
        assert.deepEqual(issues, []);
      } finally {
        await browser.close();
        fs.rmSync(folder, { recursive: true, force: true });
      }
    },
  );
}
