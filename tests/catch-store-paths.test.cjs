"use strict";

const { test } = require("node:test");
const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const { pathToFileURL } = require("node:url");
const { spawnSync } = require("node:child_process");
const vm = require("node:vm");

const root = join(__dirname, "..");
const path = join(root, "docs", "catch-store.ko.html");
const html = readFileSync(path, "utf8");
const src = readFileSync(join(root, "tools", "catch-store.js"), "utf8");
const engine = Object.create(null);
const embedded = Object.create(null);
vm.runInNewContext(src, engine);
vm.runInNewContext(html.match(/<script>([\s\S]*?)<\/script>/)[1], embedded);

const sample = [
  "hour,sku,total",
  "0,,",
  "1,COFFEE,13000",
  "1,CUP,11000",
  "1,TEA,12000",
  "2,COFFEE,9000",
  "2,CUP,9500",
  "2,TEA,12000",
  "3,COFFEE,9500",
  "3,CUP,11000",
  "3,TEA,9900",
  "4,COFFEE,9500",
  "4,CUP,11000",
  "4,TEA,9900",
].join("\n");

test("two paths to one watch recover early and late opportunities differently", () => {
  for (const api of [engine, embedded]) {
    const initial = api.storeScore(sample, 10000, [2, 3], true);
    const r = structuredClone(api.storePaths(initial, [3]));
    assert.deepEqual(r, {
      instant: { valid: 0, immediate: 0, packets: 2, bytes: 134 },
      twice: { valid: 2, immediate: 0, packets: 3, bytes: 257 },
      bundle: { valid: 0, immediate: 0, packets: 2, bytes: 163 },
      both: { valid: 2, immediate: 2, packets: 4, bytes: 326 },
      receipt: { valid: 2, immediate: 2, packets: 4, bytes: 326 },
      silent: { valid: 0, immediate: 0, packets: 2, bytes: 163 },
      recovered: 2,
      accelerated: 0,
      missed: 1,
      unreachable: 0,
      backupOnly: { count: 1, examples: [{ sku: "CUP", entry: 2 }] },
      twiceOnly: { count: 1, examples: [{ sku: "TEA", entry: 3 }] },
    });
    for (const b of [null, 1, ["2"], [2, 2], [1], [3.1], [5], [NaN]]) {
      assert.throws(() => api.storePaths(initial, b), /연결/);
    }
    const together = api.storePaths(initial, [2, 3]);
    assert.equal(together.unreachable, 1);
    assert.equal(together.missed, 3);
    assert.equal(together.recovered, 0);
    const on = api.storeScore(sample, 10000, [], true);
    const dual = api.storePaths(on, []);
    assert.equal(dual.both.valid, 3);
    assert.deepEqual(dual.receipt, dual.bundle);
    const none = api.storePaths(api.storeScore(sample, 1, [2], true), [3]);
    assert.equal(none.receipt.valid, 0);
    assert.equal(none.receipt.bytes, 242);
  }
});

test("all 1024 five-tick outage pairs agree with decoded Python bundles", () => {
  const csv =
    sample +
    [
      "",
      "5,COFFEE,12000",
      "5,CUP,10999",
      "6,COFFEE,9950",
      "6,CUP,9900",
      "6,TEA,9000",
    ].join("\n");
  const py = [
    "import json,sys",
    "from tools.offerwatch_catch_fit import ledger",
    "from tools.offerwatch_catch_local import offer",
    "from tools.offerwatch_catch import parse,crossing",
    "boards, _ = ledger(json.loads(sys.stdin.buffer.readline()).encode())",
    "sizes = {}",
    "for t in range(2,len(boards)):",
    "    packet = offer('Store',t,boards[max(1,t-2):t+1],'bundle')",
    "    if packet: sizes[t] = len(packet)",
    "print(json.dumps(sizes))",
    "for mask in range(32):",
    "    seen, immediate, valid = {}, 0, 0",
    "    for t in sizes:",
    "        if (mask >> (t-2)) & 1: continue",
    "        packet = offer('Store',t,boards[max(1,t-2):t+1],'bundle')",
    "        for sku, seq in parse(packet,'Store',t).items():",
    "            hit = crossing(seq,t,10000,seen.get(sku,1))",
    "            if hit:",
    "                seen[sku] = hit[0]",
    "                valid += 1",
    "                immediate += hit[0] == t",
    "    print(json.dumps([immediate,valid]))",
  ].join("\n");
  const python = spawnSync("python3", ["-B", "-c", py], {
    input: JSON.stringify(csv) + "\n",
    encoding: "utf8",
    cwd: root,
    timeout: 15000,
  });
  assert.equal(python.status, 0, python.stderr);
  const [sizes, ...answers] = python.stdout
    .trim()
    .split("\n")
    .map((x) => JSON.parse(x));
  const offline = (mask) =>
    [2, 3, 4, 5, 6].filter((t) => mask & (1 << (t - 2)));
  const primaryBytes = Object.values(sizes).reduce((n, b) => n + b, 0);
  const primaryPackets = Object.keys(sizes).length;
  for (let a = 0; a < 32; a++) {
    const initial = engine.storeScore(csv, 10000, offline(a), true);
    const backup = offline(a).filter((t) => sizes[t]);
    for (let b = 0; b < 32; b++) {
      const r = engine.storePaths(initial, offline(b));
      for (const row of [r.both, r.receipt])
        assert.deepEqual([row.immediate, row.valid], answers[a & b]);
      for (const row of [r.bundle, r.silent])
        assert.deepEqual([row.immediate, row.valid], answers[a]);
      assert.equal(r.both.bytes, 2 * primaryBytes);
      assert.equal(r.both.packets, 2 * primaryPackets);
      assert.equal(
        r.receipt.bytes,
        backup.reduce((n, t) => n + sizes[t], primaryBytes),
      );
      assert.equal(r.receipt.packets, primaryPackets + backup.length);
      assert.equal(
        r.backupOnly.count - r.twiceOnly.count,
        r.both.valid - r.twice.valid,
      );
    }
  }
});

test(
  "offline secondary path controls, clearing and mobile expansion",
  {
    skip: process.env.LANTERN_FEED_BROWSER !== "1",
    timeout: 45000,
  },
  async () => {
    const browser = await require("playwright").chromium.launch();
    try {
      const page = await browser.newPage({
        offline: true,
        locale: "ko-KR",
        serviceWorkers: "block",
      });
      page.setDefaultTimeout(5000);
      const errors = [];
      page.on("pageerror", (e) => errors.push(e.message));
      page.on("request", (r) => {
        if (!r.url().startsWith("file:")) errors.push(r.url());
      });
      page.on("console", (m) => {
        if (m.type() === "error") errors.push(m.text());
      });
      await page.goto(pathToFileURL(path).href);
      const $ = (id) => page.locator("#" + id);
      await page.locator("#paths summary").click();
      assert.match(
        await $("pathTrade").innerText(),
        /CUP 2시간째.*TEA 3시간째/,
      );
      assert.equal(await page.locator("#pathRows tr").count(), 6);
      await $("same").click();
      assert.match(
        await $("pathGain").innerText(),
        /건수는 같습니다.*3건 중 1건/,
      );
      await $("backup").fill("3,3");
      assert.equal(await $("pathResult").isVisible(), false);
      await $("backup").press("Enter");
      assert.equal(await $("backup").getAttribute("aria-invalid"), "true");
      assert.equal(await $("summary").isVisible(), true);
      await $("always").click();
      assert.match(await $("pathGain").innerText(), /3건 더/);
      await $("single").click();
      assert.match(
        await $("pathGain").innerText(),
        /1건 더.*1건을 한 시간 먼저/,
      );
      const receipt = page.locator("#pathRows tr").nth(4).locator("td");
      assert.deepEqual(await receipt.allInnerTexts(), ["3 / 3", "3", "242"]);
      await $("backup").fill("3");
      await $("compare").click();
      for (const width of [320, 390, 620, 980, 1366]) {
        await page.setViewportSize({ width, height: 800 });
        assert.deepEqual(
          await page.evaluate(() =>
            Array.from(document.querySelectorAll("body,#paths,#paths *"))
              .filter(
                (x) =>
                  x.tagName !== "INPUT" &&
                  x.clientWidth > 0 &&
                  x.scrollWidth > x.clientWidth + 1,
              )
              .map((x) => x.tagName + " " + x.id),
          ),
          [],
          "overflow at " + width,
        );
      }
      await $("clear").click();
      assert.equal(await $("backup").inputValue(), "");
      assert.equal(await $("pathTrade").textContent(), "");
      assert.equal(await $("pathRows").textContent(), "");
      await $("sample").click();
      assert.equal(await $("backup").inputValue(), "3");
      await page.goto("about:blank");
      await page.goto(pathToFileURL(path).href + "#paths");
      assert.equal(await $("pathResult").isVisible(), true);
      assert.deepEqual(errors, []);
    } finally {
      await browser.close();
    }
  },
);
