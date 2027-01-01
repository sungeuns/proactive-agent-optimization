"use strict";
const assert = require("node:assert/strict");
const { execFileSync } = require("node:child_process");
const fs = require("node:fs");
const { join } = require("node:path");
const { pathToFileURL } = require("node:url");
const { chromium } = require("playwright");
const root = join(__dirname, "..");
const queue = JSON.parse(fs.readFileSync(join(root, "results/twin-queue.json"), "utf8")).results;
const path = join(root, "docs/twin.ko.html");
const source = execFileSync(
  "python3",
  ["-B", "-c", "from tools.twin_page import render;print(render(),end='')"],
  { cwd: root, encoding: "utf8" },
);
assert.equal(source, fs.readFileSync(path, "utf8"));
const csv = (key) => fs.readFileSync(join(root, "examples/twin", key + ".csv"));
const before = csv("before"),
  after = csv("after"),
  merchant = csv("merchant"),
  postage = fs.readFileSync(join(root, "examples/twin/postage.tsv"));
const demo = {
  currency: "KRW",
  before: 9,
  after: 9,
  ignored: 0,
  counts: {
    sale: 1,
    drop: 1,
    badge: 1,
    hold: 1,
    unknown: 1,
    new: 1,
    missing: 1,
    identity: 1,
    bad: 0,
    up: 1,
    same: 1,
  },
  candidates: 2,
};
const custom = (body) =>
  Buffer.from(
    body
      .toString()
      .replaceAll("AG-", "PRIVATE-SKU-")
      .replace("누빔 이불", "<img src=x onerror=alert(1)>PRIVATE-TITLE")
      .replace("올리브", "PRIVATE-OPTION"),
  );
async function download(page, selector, name) {
  const [d] = await Promise.all([page.waitForEvent("download"), page.click(selector)]);
  assert.equal(d.suggestedFilename(), name);
  assert.equal(await d.failure(), null);
  const bytes = fs.readFileSync(await d.path());
  await d.delete();
  return bytes;
}
async function fit(page, width) {
  const clipped = await page.evaluate(() => {
    const list = [];
    if (document.documentElement.scrollWidth > innerWidth + 1) list.push("document");
    for (const e of document.querySelectorAll(
      "#pricewindow,.windowLayout,#windowFiles,#windowDays,#windowStatus,#windowHint,#since,#sinceResult," +
        "button,section,li,select,.price,.chip,.files,.layout,#metrics,#budget,#budgetTable,td,th,#deadlines,.feedChoice,#priorities time,#personal,#personalInputs,.equation,#postageOrder,#postageControls,#seller,#sellerInputs,#sellerStatus,#sellerResult,#voucher,#voucherInputs,#voucherResult,#voucherCounts,#voucherResult .comparison,#relaytime,#relaySchedule,#relayWindows,#relayNext,.relayLayout,.relayPrivate,.relayLimits,#splitfare,#splitResult,#splitTable,#splitInputs,.splitPrivate,.splitLayout,#clearwin,.clearControls,.clearPair,#clearOutcomes",
    )) {
      if (e.getClientRects().length && e.scrollWidth > e.clientWidth + 2)
        list.push(e.id || e.className || e.tagName);
    }
    return list;
  });
  assert.deepEqual(clipped, [], "overflow at " + width + "px " + clipped.join(" "));
}
async function privateContent(page) {
  const body = await page.locator("body").innerText();
  assert.doesNotMatch(body, /PRIVATE-|AG-QUILT|누빔 이불|올리브|onerror=|<img/);
  assert.equal(await page.locator("img").count(), 0);
}
async function sample(page, width) {
  await page.setViewportSize({ width, height: 900 });
  await page.click("#sample");
  assert.match(await page.textContent("#origin"), /예시.*KRW/);
  assert.deepEqual(await page.locator("#metrics strong").allTextContents(), ["2", "1", "5", "2"]);
  assert.equal(await page.isEnabled("#run"), false);
  assert.equal(await page.isHidden("#feedControls"), true);
  await schedule(page);
  const rows = page.locator("#rows li");
  assert.equal(await rows.count(), 5);
  await fit(page, width);
  await page.click("#next");
  assert.equal(await rows.count(), 5);
  assert.equal(await page.isDisabled("#next"), true);
  await fit(page, width);
  await page.click("#prev");
  for (const [kind, n] of Object.entries(demo.counts)) {
    await page.selectOption("#filter", kind);
    assert.equal(await rows.count(), n);
    if (n) assert.equal(await rows.first().getAttribute("data-kind"), kind);
    await fit(page, width);
    await privateContent(page);
  }
  for (const [group, n] of [
    ["candidate", 2],
    ["label", 1],
    ["pending", 5],
    ["other", 2],
  ]) {
    const b = page.locator('[data-group="' + group + '"]');
    await b.click();
    assert.equal(await b.getAttribute("aria-pressed"), "true");
    assert.equal(await rows.count(), n);
    if (group === "candidate") {
      assert.deepEqual(await rows.locator(".from").allTextContents(), ["119,000", "132,000"]);
      assert.deepEqual(await rows.locator(".to").allTextContents(), ["99,500", "99,000"]);
      assert.deepEqual(await rows.locator(".delta").allTextContents(), ["19,500 하락", "33,000 하락"]);
      assert.match(await rows.first().innerText(), /이전 1행 · 현재 1행/);
    }
    if (group === "label")
      assert.equal(await rows.locator(".from").textContent(), await rows.locator(".to").textContent());
    await fit(page, width);
  }
  await personalSample(page, width);
  assert.deepEqual(JSON.parse(await download(page, "#save", "twin-summary.json")), demo);
  await schedule(page);
}

async function emptyRequest(page) {
  assert.equal(await page.textContent("#personalStatus"), "");
  assert.equal(await page.locator("#personalRows li").count(), 0);
  assert.deepEqual(
    await page.locator("#personalInputs input").evaluateAll((xs) => xs.map((x) => x.value)),
    ["", "", "0", ""],
  );
  assert.equal(await page.isChecked("#usePostage"), false);
  assert.equal(await page.isChecked("#postageConsent"), false);
  assert.equal(await page.locator("#postage").evaluate((e) => e.files.length), 0);
  assert.equal(await page.isHidden("#postageControls"), true);
  assert.equal(await page.textContent("#postageOrder"), "");
  assert.equal(await page.isDisabled("#personalRun"), true);
}
async function personalSample(page, width) {
  await emptyRequest(page);
  await page.click("#postageDemo");
  assert.equal(await page.inputValue("#country"), "KR");
  assert.equal(await page.inputValue("#minFee"), "0");
  assert.equal(await page.isHidden("#postagePrivate"), true);
  assert.equal(await page.isHidden("#directFee"), true);
  await assertPostage(page);
  await fit(page, width);
  if (width === 1280)
    assert.deepEqual(await download(page, "#savePostage", "twin-postage.tsv"), postage);
  await page.click("#personalDemo");
  assert.deepEqual(await page.locator("#personalRows .chip").allTextContents(), [
    "상한 초과",
    "보류",
    "재확인",
  ]);
  assert.deepEqual(await page.locator("#personalRows .equation").allTextContents(), [
    "99,500 + 2,500 = 102,000",
    "표시만 추가",
    "99,000 + 2,500 = 101,500",
  ]);
  assert.match(await page.textContent("#personalStatus"), /101,500 KRW.*요청 3건 중 재확인 1건/);
  assert.match(await page.textContent("#personalRows .recheck"), /이전 3행 · 현재 3행/);
  await fit(page, width);
  if (width !== 1280) return;
  await page.evaluate(() => {
    const el = (id) => document.getElementById(id);
    function put(id, value) {
      el(id).value = value;
      el(id).dispatchEvent(new Event("input"));
      if (el("personalRows").childElementCount || el("personalStatus").textContent)
        throw Error("personal result not cleared");
    }
    function check(approved, ceiling, minFee, expected) {
      put("approved", approved);
      put("ceiling", ceiling);
      put("minFee", minFee);
      el("personalRun").click();
      const actual = Array.from(el("personalRows").children)
        .map((li) => li.className)
        .join(",");
      if (expected === null) {
        if (actual || !el("personalStatus").classList.contains("error"))
          throw Error("invalid request accepted");
      } else if (actual !== expected) throw Error("unexpected personal result " + actual);
    }
    check("3", "101499", "2500", "over");
    check("3", "101500", "2500", "recheck");
    check("1,3", "101500", "0", "recheck,recheck");
    check("4,6,9", "101500", "0", "other,other,other");
    for (const request of [
      "0",
      "2,2",
      "1, 5",
      "1,999",
      "1.0",
      "1e0",
      "1,,2",
      "1,",
      "01",
      "PRIVATE-ID",
      "1 2",
      Array.from({ length: 21 }, (_, i) => i + 1).join(","),
    ])
      check(request, "100000", "0", null);
    for (const bad of ["-1", "1e9", "0.01", "PRIVATE-AMOUNT", "10,000", "0"]) check("1", bad, "0", null);
    for (const fee of ["-1", "0.01", "101500", "101501"]) check("1", "101500", fee, null);
    check("3,1", "101500", "2500", "recheck,over");
  });
  await page.click("#personalCancel");
  await emptyRequest(page);
}

async function assertPostage(page) {
  await page.waitForSelector("#personalRows .free");
  assert.deepEqual(await page.locator("#personalRows .chip").allTextContents(), [
    "재확인",
    "보류",
    "상한 초과",
  ]);
  assert.deepEqual(await page.locator("#personalRows .equation").allTextContents(), [
    "99,500 + 0 = 99,500무료배송 적용",
    "표시만 추가",
    "99,000 + 3,000 = 102,000정액 배송비 적용",
  ]);
  assert.match(await page.textContent("#personalStatus"), /101,500 KRW.*2026-12-27 00:00:00 UTC/);
  assert.deepEqual(await page.locator("#postageOrder b").allTextContents(), [
    "이전 3행 → 이전 1행",
    "이전 1행 → 이전 3행",
  ]);
  await privateContent(page);
}

async function postageFiles(page) {
  await put(page, "before", custom(before));
  await put(page, "after", custom(after));
  await approve(page);
  await compare(page);
  assert.equal(await page.isHidden("#postageDemo"), true);
  await page.evaluate(() => {
    window.originalNow = Date.now;
    Date.now = () => 1798329600999;
  });
  await page.fill("#approved", "1,2,3");
  await page.fill("#ceiling", "101500");
  await page.fill("#minFee", "2500");
  await page.check("#usePostage");
  await page.fill("#country", "kr");
  assert.equal(await page.isDisabled("#postageConsent"), true);
  await put(page, "postage", custom(postage));
  const noPostage = async () => {
    assert.equal(await page.isChecked("#postageConsent"), false);
    assert.equal(await page.isDisabled("#personalRun"), true);
    assert.equal(await page.textContent("#postageOrder"), "");
    assert.equal(await page.textContent("#personalRows"), "");
  };
  const compute = async () => {
    await page.check("#postageConsent");
    await page.click("#personalRun");
    await page.waitForFunction(() => !document.getElementById("personalRun").disabled);
  };
  await noPostage();
  await compute();
  assert.match(await page.textContent("#personalStatus.error"), /대문자/);
  await page.fill("#country", "KR");
  await noPostage();
  await compute();
  await assertPostage(page);
  await noSchedule(page);
  assert.deepEqual(JSON.parse(await download(page, "#save", "twin-summary.json")), demo);
  for (const width of [320, 390, 768, 1280]) {
    await page.setViewportSize({ width, height: 900 });
    await fit(page, width);
  }
  await page.uncheck("#postageConsent");
  await noPostage();
  await page.selectOption("#postageKind", "csv");
  await compute();
  assert.equal(await page.isVisible("#personalStatus.error"), true);
  const comma = custom(postage).toString().replaceAll("\t", ",");
  await put(page, "postage", Buffer.from(comma));
  await noPostage();
  await compute();
  await assertPostage(page);
  await put(page, "postage", Buffer.from(comma.replace("PRIVATE-SKU-LAMP", "PRIVATE-LAMP-UNKNOWN")));
  await noPostage();
  await compute();
  assert.equal(await page.locator("#personalRows .recheck").count(), 2);
  assert.match(await page.textContent("#personalRows .unknown"), /배송비 미확인/);
  assert.equal(await page.isHidden("#postageOrder"), true);
  await privateContent(page);
  await page.evaluate(() => {
    Date.now = () => 1798336800000;
  });
  await compute();
  assert.equal(await page.locator("#personalRows .unknown").count(), 2);
  // No timed sale columns. The matching current price can itself carry a flat charge.
  const current = [
    "id,price,availability,shipping",
    "PRIVATE-SKU-QUILT-O,99500 KRW,in_stock,KR:::0 KRW",
    "PRIVATE-SKU-LAMP,99000 KRW,in_stock,KR:::500 KRW",
  ].join("\n");
  await put(page, "postage", Buffer.from(current));
  await compute();
  assert.equal(await page.locator("#personalRows .recheck").count(), 2);
  assert.equal(await page.locator("#postageOrder b").last().textContent(), "이전 1행 = 이전 3행");
  const loyalty = current
    .split("\n")
    .map((s, i) => s + "," + (i ? "" : "loyalty_program(tier_label:price)"))
    .join("\n");
  for (const body of [
    Buffer.from([0xff]),
    Buffer.alloc(0),
    Buffer.from("PRIVATE-BAD\n"),
    Buffer.from(loyalty),
    Buffer.alloc(4 * 1024 * 1024 + 1),
  ]) {
    await put(page, "postage", body);
    await noPostage();
    await compute();
    assert.equal(await page.isVisible("#personalStatus.error"), true);
    await privateContent(page);
  }
  await page.evaluate(() => {
    Date.now = () => 1798329600000;
  });
  for (const action of ["revoke", "country", "kind", "replace", "toggle", "cancel"]) {
    await page.fill("#country", "KR");
    await page.selectOption("#postageKind", "csv");
    await put(page, "postage", Buffer.from(comma));
    await page.check("#postageConsent");
    await page.evaluate(() => {
      const read = File.prototype.arrayBuffer;
      let release;
      const wait = new Promise((resolve) => (release = resolve));
      const pending = [];
      File.prototype.arrayBuffer = function () {
        const result = wait.then(() => read.call(this));
        pending.push(result);
        return result;
      };
      window.finish = async () => {
        File.prototype.arrayBuffer = read;
        release();
        await Promise.all(pending);
        return pending.length;
      };
    });
    await page.click("#personalRun");
    assert.match(await page.textContent("#personalStatus"), /확인하는 중/);
    if (action === "revoke") await page.uncheck("#postageConsent");
    if (action === "country") await page.fill("#country", "US");
    if (action === "kind") await page.selectOption("#postageKind", "tsv");
    if (action === "replace") await put(page, "postage", custom(postage));
    if (action === "toggle") await page.uncheck("#usePostage");
    if (action === "cancel") await page.click("#personalCancel");
    assert.equal(await page.evaluate(() => window.finish()), 3);
    if (action === "toggle") {
      assert.equal(await page.locator("#postage").evaluate((e) => e.files.length), 0);
      assert.equal(await page.textContent("#personalRows"), "");
      await page.check("#usePostage");
    } else if (action === "cancel") await emptyRequest(page);
    else await noPostage();
  }
  await page.evaluate(() => {
    Date.now = window.originalNow;
  });
}

async function userRequests(page) {
  const build = (file) =>
    Buffer.from(file.toString().replaceAll("AG-", "PRIVATE-SKU-").replace("누빔 이불", "PRIVATE-TITLE"));
  async function choosePair() {
    await put(page, "before", build(before));
    await put(page, "after", build(after));
    await approve(page);
    await compare(page);
    await emptyRequest(page);
    assert.equal(await page.isHidden("#personalDemo"), true);
  }
  async function fill() {
    await page.fill("#approved", "3");
    await page.fill("#ceiling", "101500");
    await page.fill("#minFee", "2500");
  }
  await choosePair();
  await fill();
  await page.click("#personalRun");
  await page.waitForSelector("#personalRows .recheck");
  assert.equal(await page.locator("#personalRows li").count(), 1);
  await privateContent(page);
  assert.deepEqual(JSON.parse(await download(page, "#save", "twin-summary.json")), demo);
  await page.selectOption("#currency", "MYR");
  await emptyRequest(page);
  await approve(page);
  await compare(page);
  await fill();
  await page.fill("#ceiling", "101499.99");
  await page.click("#personalRun");
  await page.waitForSelector("#personalRows .over");
  assert.equal(await page.textContent("#personalRows .equation"), "99,000.00 + 2,500.00 = 101,500.00");
  for (const action of ["change", "cancel", "revoke", "currency", "replace", "sample"]) {
    if (await page.isHidden("#personalControls")) await choosePair();
    await fill();
    await page.evaluate(() => {
      const read = File.prototype.arrayBuffer;
      let release;
      const wait = new Promise((resolve) => (release = resolve));
      const pending = [];
      File.prototype.arrayBuffer = function () {
        const result = wait.then(() => read.call(this));
        pending.push(result);
        return result;
      };
      window.restore = () => {
        File.prototype.arrayBuffer = read;
      };
      window.finish = async () => {
        release();
        await Promise.all(pending);
      };
    });
    await page.click("#personalRun");
    assert.match(await page.textContent("#personalStatus"), /확인하는 중/);
    await page.evaluate(() => window.restore());
    if (action === "change") {
      await page.fill("#ceiling", "100000");
      await page.click("#personalRun");
      await page.waitForSelector("#personalRows .over");
    } else if (action === "cancel") await page.click("#personalCancel");
    else if (action === "revoke") await page.uncheck("#order");
    else if (action === "currency") await page.selectOption("#currency", "EUR");
    else if (action === "replace") await put(page, "after", build(before));
    else await page.click("#sample");
    await page.evaluate(() => window.finish());
    if (action === "change") assert.equal(await page.locator("#personalRows .over").count(), 1);
    else await emptyRequest(page);
  }
}

async function schedule(page) {
  const list = page.locator("#priorities li");
  assert.equal(await list.count(), 2);
  assert.match(await list.first().textContent(), /현재 3행.*이전 3행/);
  assert.match(await list.last().textContent(), /현재 1행.*이전 1행/);
  assert.deepEqual(await list.locator("time").allTextContents(), [
    "2026-12-27 00:10:00 UTC",
    "2026-12-27 02:00:00 UTC",
  ]);
  assert.match(await page.textContent("#feedStatus"), /하락 후보 2건 · 종료 확인 2건 · 연결 보류 0건/);
  assert.match(await page.textContent("#feedStatus"), /2026-12-27 00:00:00 UTC/);
}

async function noSchedule(page) {
  assert.equal(await page.locator("#priorities li").count(), 0);
  assert.equal(await page.isHidden("#priorities"), true);
  assert.equal(await page.isChecked("#feedConsent"), false);
  assert.equal(await page.isDisabled("#feedRun"), true);
  assert.equal(await page.textContent("#feedStatus"), "");
}

async function runSchedule(page) {
  await page.check("#feedConsent");
  await page.click("#feedRun");
  await page.waitForFunction(() => !document.getElementById("feedRun").disabled);
  await privateContent(page);
}
async function merchantFiles(page) {
  assert.deepEqual(await download(page, "#saveMerchant", "twin-merchant.csv"), merchant);
  await put(page, "before", custom(before));
  await put(page, "after", custom(after));
  await approve(page);
  await compare(page);
  assert.equal(await page.isVisible("#feedControls"), true);
  await noSchedule(page);
  await page.evaluate(() => {
    window.originalNow = Date.now;
    Date.now = () => 1798329600999;
  });
  await put(page, "feed", custom(merchant));
  await noSchedule(page);
  await runSchedule(page);
  await schedule(page);
  await page.selectOption("#filter", "badge");
  await schedule(page);
  assert.deepEqual(JSON.parse(await download(page, "#save", "twin-summary.json")), demo);
  await page.uncheck("#feedConsent");
  await noSchedule(page);
  await runSchedule(page);
  await page.selectOption("#feedKind", "tsv");
  await noSchedule(page);
  await put(page, "feed", Buffer.from(custom(merchant).toString().replaceAll(",", "\t")));
  await runSchedule(page);
  await schedule(page);
  for (const width of [320, 390, 768, 1280]) {
    await page.setViewportSize({ width, height: 900 });
    await fit(page, width);
  }
  await page.evaluate(() => {
    Date.now = () => 1798330200000;
  });
  await runSchedule(page);
  assert.equal(await page.locator("#priorities li").count(), 1);
  assert.match(await page.textContent("#priorities"), /현재 1행/);
  assert.match(await page.textContent("#feedStatus"), /종료 확인 1건 · 연결 보류 1건/);
  await page.evaluate(() => {
    Date.now = () => 1798336800000;
  });
  await runSchedule(page);
  assert.equal(await page.locator("#priorities li").count(), 0);
  assert.match(await page.textContent("#feedStatus"), /종료 확인 0건 · 연결 보류 2건/);
  await page.evaluate(() => {
    Date.now = () => 1798329600000;
  });
  await page.selectOption("#feedKind", "csv");
  const badId = custom(merchant).toString().replace("PRIVATE-SKU-LAMP", "PRIVATE-NOT-A-MATCH");
  await put(page, "feed", Buffer.from(badId));
  await runSchedule(page);
  assert.equal(await page.locator("#priorities li").count(), 1);
  assert.match(await page.textContent("#priorities"), /현재 1행/);
  const many = merchant.toString().trim().split("\n");
  for (const body of [
    Buffer.from([0xff]),
    Buffer.from("PRIVATE-BAD\n"),
    Buffer.from(many[0] + "\n" + (many[1] + "\n").repeat(2001)),
  ]) {
    await put(page, "feed", body);
    await noSchedule(page);
    await runSchedule(page);
    assert.equal(await page.isVisible("#feedStatus.error"), true);
    assert.equal(await page.locator("#priorities li").count(), 0);
    assert.equal(await page.inputValue("#filter"), "badge");
    assert.equal(await page.isEnabled("#save"), true);
  }
  await page.evaluate(() => {
    const d = new DataTransfer(),
      input = document.getElementById("feed");
    d.items.add(new File([new Uint8Array(4 * 1024 * 1024 + 1)], "PRIVATE-TOO-LARGE.csv"));
    input.files = d.files;
    input.dispatchEvent(new Event("change"));
  });
  await runSchedule(page);
  assert.match(await page.textContent("#feedStatus"), /4 MiB/);
  await page.click("#feedReset");
  await noSchedule(page);
  for (const action of ["replace", "consent", "scope", "before", "reset", "sample"]) {
    if (await page.isHidden("#feedControls")) {
      await put(page, "before", custom(before));
      await put(page, "after", custom(after));
      await approve(page);
      await compare(page);
    }
    await put(page, "feed", custom(merchant));
    await page.check("#feedConsent");
    await page.evaluate(() => {
      const read = File.prototype.arrayBuffer;
      let release;
      const wait = new Promise((resolve) => (release = resolve));
      const pending = [];
      File.prototype.arrayBuffer = function () {
        const result = wait.then(() => read.call(this));
        pending.push(result);
        return result;
      };
      window.restore = () => {
        File.prototype.arrayBuffer = read;
      };
      window.finish = async () => {
        release();
        await Promise.all(pending);
      };
    });
    await page.click("#feedRun");
    assert.match(await page.textContent("#feedStatus"), /읽는 중/);
    await page.evaluate(() => window.restore());
    if (action === "replace") {
      await put(page, "feed", Buffer.from(badId));
      await noSchedule(page);
      await runSchedule(page);
    } else if (action === "before") await put(page, "before", before);
    else if (action === "consent") await page.uncheck("#feedConsent");
    else if (action === "scope") await page.uncheck("#scope");
    else await page.click("#" + action);
    await page.evaluate(() => window.finish());
    if (action === "replace") assert.equal(await page.locator("#priorities li").count(), 1);
    else if (action === "sample") {
      await schedule(page);
      assert.match(await page.textContent("#feedStatus"), /가상 매장/);
    } else await noSchedule(page);
  }
  await page.evaluate(() => {
    Date.now = window.originalNow;
  });
}
async function checkBudget(page, width) {
  const snapshot = () => page.locator("#output").innerText();
  const original = await snapshot();
  await page.evaluate((results) => {
    const el = (id) => document.getElementById(id);
    const change = (id, value) => {
      el(id).value = value;
      if (el(id).value !== value) throw Error("missing choice " + value);
      el(id).dispatchEvent(new Event("change"));
    };
    for (const limit of ["100", "1000", "10000"]) {
      change("capacity", limit);
      for (const suffix of ["", "_retry"]) {
        change("failure", suffix);
        const modes = ["round", "yesterday", "registration", "fresh", "unseen", "late"];
        const rows = [...el("budgetRows").children];
        if (rows.length !== modes.length) throw Error("budget length");
        for (const [i, row] of rows.entries()) {
          if (row.dataset.policy !== modes[i]) throw Error("budget policy");
          for (const k of ["checks", "same", "within", "one"]) {
            const total = Object.values(results).reduce(
              (sum, m) => sum + m.runs[limit][modes[i] + suffix][k],
              0,
            );
            const cell = row.querySelector("." + k);
            if (
              cell.textContent !== total.toLocaleString("ko-KR") ||
              cell.scrollWidth > cell.clientWidth + 2
            )
              throw Error("incorrect or clipped " + k + " " + modes[i] + suffix);
          }
        }
        if (limit === "100" && !suffix && !el("budgetInsight").textContent.includes("106건"))
          throw Error("lost tradeoff");
        for (const [key, label] of [
          ["same", "당일"],
          ["within", "구간 내"],
          ["one", "하루짜리"],
        ]) {
          const delta = Object.values(results).reduce(
            (sum, m) =>
              sum + m.runs[limit]["unseen" + suffix][key] - m.runs[limit]["fresh" + suffix][key],
            0,
          );
          if (
            !el("budgetInsight").textContent.includes(
              label + " " + (delta > 0 ? "+" : "") + delta + "건",
            )
          )
            throw Error("first discount delta " + key);
        }
      }
    }
  }, queue);
  await fit(page, width);
  assert.equal(await snapshot(), original);
}
async function put(page, id, body) {
  await page.setInputFiles("#" + id, {
    name: "PRIVATE-FILENAME-" + id + ".csv",
    mimeType: "text/csv",
    buffer: body,
  });
}
async function approve(page) {
  await page.check("#scope");
  assert.equal(await page.isDisabled("#run"), true);
  await page.check("#order");
  assert.equal(await page.isEnabled("#run"), true);
}
async function empty(page, approval = true) {
  assert.equal(await page.isHidden("#report"), true);
  assert.equal(await page.isDisabled("#save"), true);
  assert.equal(await page.textContent("#rows"), "");
  assert.equal(await page.textContent("#headline"), "");
  assert.equal(await page.textContent("#origin"), "");
  if (approval) {
    assert.equal(await page.isChecked("#order"), false);
    assert.equal(await page.isChecked("#scope"), false);
    assert.equal(await page.isDisabled("#run"), true);
  }
}
async function compare(page) {
  await page.click("#run");
  await page.waitForSelector("#report", { state: "visible" });
  assert.match(await page.textContent("#origin"), /내 파일/);
  await privateContent(page);
}
async function upload(page) {
  for (const [id, key, buffer] of [
    ["saveBefore", "before", before],
    ["saveAfter", "after", after],
  ])
    assert.deepEqual(await download(page, "#" + id, "twin-" + key + ".csv"), buffer);
  await put(page, "before", custom(before));
  await empty(page);
  await page.check("#scope");
  await page.check("#order");
  assert.equal(await page.isDisabled("#run"), true);
  await put(page, "after", custom(after));
  await empty(page);
  await approve(page);
  await compare(page);
  assert.deepEqual(JSON.parse(await download(page, "#save", "twin-summary.json")), demo);
  await page.uncheck("#order");
  await empty(page, false);
  await page.check("#order");
  await compare(page);
  for (const currency of ["USD", "JPY", "EUR", "MYR", "KRW"]) {
    await page.selectOption("#currency", currency);
    await empty(page);
    await approve(page);
    await compare(page);
    assert.deepEqual(JSON.parse(await download(page, "#save", "twin-summary.json")), {
      ...demo,
      currency,
    });
  }
  await put(page, "after", custom(before));
  await empty(page);
  await approve(page);
  await compare(page);
  const summary = JSON.parse(await download(page, "#save", "twin-summary.json"));
  assert.equal(summary.candidates, 0);
  await page.selectOption("#currency", "MYR");
  await put(
    page,
    "before",
    Buffer.from(custom(before).toString().replace("119000", "999999999999999.01")),
  );
  await put(page, "after", Buffer.from(custom(after).toString().replace("99500", "999999999999999.00")));
  await approve(page);
  await compare(page);
  await page.selectOption("#filter", "candidate");
  assert.equal(await page.locator(".delta").first().textContent(), "0.01 하락");
  await page.setViewportSize({ width: 320, height: 900 });
  await fit(page, 320);
  await page.selectOption("#currency", "KRW");
  await approve(page);
  await compare(page);
  await page.selectOption("#filter", "bad");
  assert.equal(await page.locator("#rows li").count(), 1);
  for (const invalid of [
    Buffer.alloc(0),
    Buffer.from([0xfe, 0xfe]),
    Buffer.from("PRIVATE-HEADER\nPRIVATE-TEXT\n"),
  ]) {
    await put(page, "after", invalid);
    await empty(page);
    await approve(page);
    await page.click("#run");
    await page.waitForSelector("#status.error");
    await empty(page, false);
    await privateContent(page);
  }
  await page.evaluate(() => {
    const input = document.getElementById("after");
    const d = new DataTransfer();
    d.items.add(new File([new Uint8Array(16 * 1024 * 1024 + 1)], "PRIVATE-SIZE.csv"));
    input.files = d.files;
    input.dispatchEvent(new Event("change"));
  });
  await approve(page);
  await page.click("#run");
  assert.match(await page.textContent("#status"), /16 MiB/);
  await empty(page, false);
  await page.click("#reset");
  await empty(page);
  assert.equal(
    await page
      .locator("input[type=file]")
      .evaluateAll((xs) => xs.reduce((s, e) => s + e.files.length, 0)),
    0,
  );
}
async function relayTime(page, width) {
  if (width === 320) await page.locator('a[href="#relaytime"]').click();
  const reply = page.locator("#relayNext");
  const ready = page.locator("#relayReady");
  const focusAt = async (second) => {
    await ready.fill(String(second));
    assert.equal(await ready.getAttribute("aria-valuetext"), second + "초");
  };
  await page.click("#relayReset");
  assert.equal(await page.isChecked("#relayAfter"), true);
  assert.deepEqual(await page.locator("#relayWindows li b").allTextContents(), [
    "10~34초 · B · 100,000원",
    "35~59초 · C · 99,000원",
    "65~84초 · D · 100,000원",
  ]);
  assert.match(await reply.textContent(), /25초 · 쿠폰 B · 100,000원지금 확인.*25초 남습니다/);
  assert.equal(await page.locator("#relaySchedule .relayBar").count(), 4);
  assert.equal(await page.locator("#relayStrip .relayBar").count(), 3);
  assert.match(await page.textContent("#relayTrackA"), /102,000원/);
  await fit(page, width);
  await page.evaluate(() => {
    const check = (sel, start, end) => {
      const band = document.querySelector(sel);
      const bar = band.getBoundingClientRect(),
        rail = band.parentElement.getBoundingClientRect();
      if (
        bar.height < 5 ||
        Math.abs(bar.x - rail.x - (rail.width * start) / 90) > 1 ||
        Math.abs(bar.right - rail.x - (rail.width * end) / 90) > 1
      )
        throw new Error("incorrect time range " + sel);
    };
    check("#relayTrackB .relayBar", 10, 50);
    check("#relayStrip [data-coupon=B]", 10, 35);
    check("#relayStrip [data-coupon=C]", 35, 60);
    check("#relayStrip [data-coupon=D]", 65, 85);
  });
  const publicRows = await page.textContent("#relaySchedule");
  await page.fill("#relayCeiling", "99000");
  assert.match(await reply.textContent(), /35초 · 쿠폰 C · 99,000원.*10초 뒤 확인/);
  await page.check("#relayWithdraw");
  assert.equal(await page.isDisabled("#relayC"), true);
  assert.equal(await page.locator("#relayStrip [data-coupon=C]").count(), 0);
  assert.match(await reply.textContent(), /상한을 넘습니다/);
  await fit(page, width);
  await page.uncheck("#relayWithdraw");
  await focusAt(59);
  assert.match(await reply.textContent(), /59초 · 쿠폰 C.*6초 남습니다/);
  await ready.press("ArrowRight");
  assert.match(await reply.textContent(), /결제 시간이 부족/);
  await page.fill("#relayCeiling", "100000");
  assert.match(await reply.textContent(), /65초 · 쿠폰 D.*5초 뒤 확인/);
  assert.equal(await page.textContent("#relaySchedule"), publicRows);
  await focusAt(85);
  assert.match(await reply.textContent(), /결제 시간이 부족/);
  await page.fill("#relayReserve", "0");
  assert.match(await reply.textContent(), /85초 · 쿠폰 D/);
  await focusAt(90);
  assert.match(await reply.textContent(), /행사가 끝/);
  await page.click("#relayReset");
  await page.check("#relayBefore");
  assert.match(await reply.textContent(), /25초 · 쿠폰 A · 99,000원/);
  await fit(page, width);
  await page.click("#relayReset");
  if (width !== 1280) return;
  await page.fill("#relayA", "5000");
  assert.match(await reply.textContent(), /25초 · 쿠폰 A · 99,000원/);
  await page.fill("#relayA", "0");
  assert.match(await reply.textContent(), /할인액을 확인/);
  assert.equal(await page.locator("#relayWindows li").count(), 0);
  await page.fill("#relayA", "2000");
  for (const id of ["B", "C", "D"]) await page.fill("#relay" + id, "2000");
  assert.match(await reply.textContent(), /유리한 쿠폰이 없/);
  await page.click("#relayReset");
  await page.fill("#relayReserve", "91");
  assert.match(await reply.textContent(), /여유를 확인/);
  await page.fill("#relayReserve", "90");
  assert.match(await reply.textContent(), /결제 시간이 부족/);
  await page.fill("#relayCeiling", "-1");
  assert.match(await reply.textContent(), /상한을 확인/);
  assert.deepEqual(JSON.parse(await download(page, "#save", "twin-summary.json")), demo);
  await page.click("#relayReset");
}

async function splitFare(page, width) {
  if (width === 320) {
    assert.equal(await page.isHidden("#splitTable"), true);
    await page.locator('#relaytime a[href="#splitfare"]').click();
  }
  const result = page.locator("#splitResult");
  const list = () => page.locator("#splitRows th").allTextContents();
  const publicIds = ["A", "B", "D", "E"];
  const snapshot = await page.textContent("#relayNext");
  await page.click("#splitReset");
  assert.deepEqual(await list(), publicIds);
  assert.deepEqual(await page.locator("#splitRows td:last-child").allTextContents(), [
    "104,000원",
    "105,000원",
    "100,000원",
    "101,000원",
  ]);
  assert.match(await result.textContent(), /쿠폰 D · 100,000원.*A와 B만 보면 상한/);
  assert.equal(await page.isHidden("#splitRecovery"), true);
  assert.equal(await page.getAttribute("#splitRemote", "aria-pressed"), "true");
  await fit(page, width);
  await page.click("#splitStandard");
  assert.match(await result.textContent(), /쿠폰 A · 98,000원/);
  assert.equal(await page.getAttribute("#splitStandard", "aria-pressed"), "true");
  await page.click("#splitRemote");
  await page.check("#splitD");
  assert.match(await result.textContent(), /쿠폰 E · 101,000원/);
  await page.check("#splitE");
  assert.deepEqual(await list(), publicIds);
  assert.equal(await page.locator("#splitRows .selected").count(), 0);
  assert.match(await result.textContent(), /원본에서 확인이 필요/);
  assert.equal(await page.isVisible("#splitRecover"), true);
  await fit(page, width);
  await page.click("#splitRecover");
  assert.equal(await page.isHidden("#splitRecover"), true);
  assert.deepEqual(await list(), ["A", "B", "C", "D", "E", "F"]);
  assert.match(await result.textContent(), /상한 안에 더 싼 쿠폰이 없습니다.*원본의 C와 F/);
  assert.equal(await page.locator("#splitRows tr:last-child td:last-child").textContent(), "102,000원");
  await page.click("#splitRaise");
  assert.equal(await page.inputValue("#splitCeiling"), "102000");
  assert.deepEqual(await list(), publicIds);
  assert.equal(await page.isVisible("#splitRecover"), true);
  await page.click("#splitRecover");
  assert.match(await result.textContent(), /쿠폰 F · 102,000원/);
  assert.equal(await page.locator("#splitRows .selected th").textContent(), "F");
  await fit(page, width);
  await page.uncheck("#splitD");
  assert.deepEqual(await list(), publicIds);
  assert.match(await result.textContent(), /쿠폰 D · 100,000원/);
  assert.equal(await page.isHidden("#splitRecovery"), true);
  if (width === 1280) {
    await page.fill("#splitFee", "0");
    assert.match(await result.textContent(), /쿠폰 A · 92,000원/);
    for (const [id, value] of [
      ["Fee", "-1"],
      ["Fee", "3,000"],
      ["Ceiling", "0"],
      ["Ceiling", "1.2"],
    ]) {
      await page.click("#splitReset");
      await page.fill("#split" + id, value);
      assert.match(await result.textContent(), /금액을 확인/);
      assert.equal(await page.getAttribute("#split" + id, "aria-invalid"), "true");
      assert.deepEqual(await list(), []);
    }
    assert.deepEqual(JSON.parse(await download(page, "#save", "twin-summary.json")), demo);
  }
  await page.click("#splitReset");
  assert.equal(await page.textContent("#relayNext"), snapshot);
}

async function clearWin(page, width) {
  if (width === 320) {
    await page.click("#splitfare summary");
    assert.equal(await page.isHidden("#clearBefore"), true);
    await page.evaluate(() => (location.hash = "clearwin"));
    await page.waitForSelector("#clearBefore", { timeout: 3500 });
  }
  const splitState = async () => [
    await page.inputValue("#splitFee"),
    await page.textContent("#splitResult"),
    await page.textContent("#splitRows"),
  ];
  const saved = await splitState();
  const pair = () => page.locator("#clearwin .clearPair strong").allTextContents();
  const wake = page.locator("#clearWake"),
    arrival = page.locator("#clearArrival");
  const delayed = "원본 지연 · 확인 보류",
    d52 = "52초 · 쿠폰 D · 100,000원",
    c54 = "54초 · 쿠폰 C · 97,000원";
  await page.click("#clearReset");
  assert.deepEqual(await pair(), [delayed, d52]);
  assert.match(await page.textContent("#clearWhy"), /105,000원.*3,000원/);
  await fit(page, width);
  await page.selectOption("#clearFee", "3000");
  assert.deepEqual(await pair(), [delayed, delayed]);
  assert.match(await page.textContent("#clearWhy"), /96,000원.*원본이 필요/);
  await arrival.fill("54");
  assert.deepEqual(await pair(), [c54, c54]);
  await page.selectOption("#clearFee", "12000");
  assert.deepEqual(await pair(), ["54초 · 쿠폰 D · 100,000원", d52]);
  assert.match(await page.textContent("#clearWhy"), /2초 앞섭니다/);
  await arrival.fill("20");
  assert.deepEqual(await pair(), [d52, d52]);
  await wake.fill("54");
  await arrival.fill("55");
  assert.deepEqual(await pair(), [delayed, "54초 · 쿠폰 D · 100,000원"]);
  await wake.press("ArrowRight");
  assert.equal(await wake.getAttribute("aria-valuetext"), "55초");
  assert.deepEqual(await pair(), ["확인 시한 경과", "확인 시한 경과"]);
  await fit(page, width);
  await page.click("#clearReset");
  assert.equal(await wake.inputValue(), "52");
  assert.equal(await arrival.inputValue(), "60");
  assert.deepEqual(await splitState(), saved);
}

async function voucherSample(page, width) {
  if (width === 320) await page.locator('a[href="#voucher"]').click();
  await page.click("#voucherDemo");
  assert.deepEqual(await page.locator("#voucherResult strong").allTextContents(), [
    "100,000 KRW",
    "101,000 KRW",
    "98,000 KRW",
  ]);
  const result = page.locator("#voucherResult");
  assert.match(
    await result.textContent(),
    /1,000 인상.*목표 미달.*목표 충족.*가장 작은 쿠폰은 4,000 KRW.*2,000 KRW 더.*2,000 KRW 낮추/,
  );
  await fit(page, width);
  await page.click("#voucherSmall");
  assert.match(
    await result.textContent(),
    /가장 작은 쿠폰은 1,000 KRW.*무료배송이 유지.*2,000 KRW 더.*1,000 KRW 낮추/,
  );
  await fit(page, width);
  await page.click("#voucherDemo");
  if (width !== 1280) return;
  await page.fill("#voucherAmount", "3000");
  assert.match(await result.textContent(), /결제액 동일 · 목표 미달/);
  await page.fill("#voucherAmount", "4000");
  assert.match(await result.textContent(), /추가 할인이나 기준액 변경이 필요 없습니다/);
  await page.fill("#voucherFee", "120000");
  assert.match(await result.textContent(), /쿠폰액만 늘려서는/);
  await page.fill("#voucherAmount", "100001");
  assert.equal(await result.locator("strong").count(), 0);
  await page.click("#voucherDemo");
  await page.selectOption("#voucherCurrency", "MYR");
  await page.fill("#voucherAmount", "2000.01");
  assert.equal(await result.locator("strong").nth(1).innerText(), "100,999.99 MYR");
  await page.click("#voucherDemo");
}

async function voucherFiles(page) {
  const body = Buffer.from(custom(after).toString().replace("99500", "100000"));
  async function blank() {
    assert.equal(await page.textContent("#voucherCounts"), "");
    assert.equal(await page.textContent("#voucherSafe"), "");
    assert.equal(await page.textContent("#voucherStatus"), "");
    assert.equal(await page.isChecked("#voucherConsent"), false);
    assert.equal(await page.isDisabled("#voucherRun"), true);
    assert.equal(await page.isDisabled("#voucherCopy"), true);
  }
  await page.setViewportSize({ width: 320, height: 900 });
  await page.click("#voucherDemo");
  await blank();
  await page.evaluate(() => {
    Object.defineProperty(navigator, "clipboard", {
      configurable: true,
      value: {
        writeText: async (s) => {
          window.summaryOnly = s;
        },
      },
    });
  });
  const [chooser] = await Promise.all([page.waitForEvent("filechooser"), page.click("#voucherPick")]);
  await chooser.setFiles({ name: "PRIVATE-voucher.csv", mimeType: "text/csv", buffer: body });
  await blank();
  assert.equal(await page.isChecked("#sellerConsent"), false);
  assert.equal(await page.isDisabled("#sellerSave"), true);
  await page.check("#voucherConsent");
  await page.click("#voucherRun");
  await page.waitForSelector("#voucherCopy");
  const counts = await page.textContent("#voucherCounts");
  assert.match(
    counts,
    /전체 9건 · 점검 8건 · 제외 1건.*재고 미확인 1개.*증가 1건 · 동일 0건 · 감소 7건.*목표 충족 5건.*목표 충족 6건/,
  );
  assert.doesNotMatch(counts, /PRIVATE|AG-|KRW|100000|2,000/);
  assert.match(counts, /새로 결제액이 증가하는 옵션 1건/);
  assert.match(await page.textContent("#voucherSafe"), /97,000 KRW.*2건.*배송비 부담/);
  assert.doesNotMatch(counts, /97,000|97000/);
  await privateContent(page);
  await fit(page, 320);
  await page.click("#voucherCopy");
  assert.equal(await page.evaluate(() => window.summaryOnly), counts);
  await page.evaluate(() => {
    delete navigator.clipboard;
  });
  await page.fill("#voucherAmount", "10000");
  await blank();
  await page.check("#voucherConsent");
  await page.click("#voucherRun");
  await page.waitForSelector("#voucherCopy");
  assert.match(await page.textContent("#voucherCounts"), /쿠폰액이 상품가 초과 2개/);
  await page.fill("#voucherThreshold", "10000");
  await blank();
  await page.check("#voucherConsent");
  await page.click("#voucherRun");
  await page.waitForSelector("#voucherCopy");
  assert.match(await page.textContent("#voucherCounts"), /인하 실험 제외/);
  assert.match(await page.textContent("#voucherSafe"), /10,000 KRW.*0건/);
  await page.fill("#voucherAmount", "6000");
  await page.fill("#voucherThreshold", "6000");
  await page.fill("#voucherFee", "12000");
  await page.check("#voucherConsent");
  await page.click("#voucherRun");
  await page.waitForSelector("#voucherCopy");
  assert.match(await page.textContent("#voucherSafe"), /기준액이 없습니다/);
  await put(page, "sellerFile", Buffer.from(body.toString().replaceAll("Active", "Draft")));
  await page.check("#voucherConsent");
  await page.click("#voucherRun");
  await page.waitForSelector("#voucherCopy");
  assert.match(await page.textContent("#voucherCounts"), /점검 0건.*공개·활성 미확인 9개/);
  assert.equal(await page.textContent("#voucherSafe"), "");
  assert.deepEqual(JSON.parse(await download(page, "#save", "twin-summary.json")), demo);
  await page.setViewportSize({ width: 1280, height: 900 });
  await page.click("#voucherDemo");
  for (const action of ["edit", "replace", "clear", "revoke", "demo", "reset", "hide"]) {
    await put(page, "sellerFile", body);
    await blank();
    await page.check("#voucherConsent");
    await page.evaluate(() => {
      const read = File.prototype.arrayBuffer;
      File.prototype.arrayBuffer = function () {
        return new Promise((resolve) => {
          window.resumeVoucher = async () => {
            File.prototype.arrayBuffer = read;
            resolve(await read.call(this));
          };
        });
      };
    });
    await page.click("#voucherRun");
    assert.match(await page.textContent("#voucherStatus"), /읽는 중/);
    if (action === "edit") await page.fill("#voucherFee", "0");
    if (action === "replace") await put(page, "sellerFile", before);
    if (action === "clear") await page.click("#voucherClear");
    if (action === "demo") await page.click("#sellerDemo");
    if (action === "revoke") await page.uncheck("#voucherConsent");
    if (action === "reset") await page.click("#reset");
    if (action === "hide") await page.evaluate(() => window.dispatchEvent(new Event("pagehide")));
    await page.evaluate(() => window.resumeVoucher());
    await blank();
  }
  await page.click("#sample");
  await page.click("#sellerDemo");
}

async function sellerDemo(page, width) {
  if (width === 320) await page.click('a[href="#seller"]');
  await page.click("#sellerDemo");
  assert.match(
    await page.textContent("#sellerStatus"),
    /가상 매장.*9개 중 8개 저장 대상.*1개 제외.*무료배송 2개.*재고 미확인 1개/,
  );
  assert.doesNotMatch(await page.textContent("#sellerStatus"), /식별 불가|가격 오류/);
  assert.equal(await page.isChecked("#sellerConsent"), false);
  await privateContent(page);
  await fit(page, width);
  if (width === 320) {
    const out = await download(page, "#sellerSave", "twin-shipping-example.tsv");
    assert.match(out.toString(), /AG-LAMP\t99000 KRW\tin_stock\tKR:::3000 KRW\tKR:99500 KRW/);
    assert.equal(out.toString().trim().split("\n").length, 9);
  }
}
async function priceWindow(page, width) {
  if (width === 320) {
    assert.equal(await page.isHidden("#windowDays"), true);
    await page.click('a[href="#pricewindow"]');
  }
  await page.click("#windowReset");
  const days = page.locator("#windowDays button");
  const pair = () => page.locator(".windowLayout .clearPair strong").allTextContents();
  const no = "후보 없음",
    found = "98,000원 재확인",
    lower = "97,000원 재확인";
  assert.equal(await days.count(), 4);
  assert.equal(await days.nth(1).getAttribute("aria-pressed"), "true");
  assert.deepEqual(await pair(), [no, found]);
  await fit(page, width);
  for (const [i, expected] of [
    [0, [found, found]],
    [2, [lower, lower]],
    [3, [no, no]],
  ]) {
    await days.nth(i).click();
    assert.deepEqual(await pair(), expected);
  }
  await days.nth(1).click();
  await page.fill("#windowLimit", "97999");
  assert.deepEqual(await pair(), [no, no]);
  await page.fill("#windowLimit", "98000");
  assert.deepEqual(await pair(), [no, found]);
  for (const invalid of ["0", "110000", "1.0", "99,999"]) {
    await page.fill("#windowLimit", invalid);
    assert.deepEqual(await pair(), ["—", "—"]);
    assert.equal(await page.getAttribute("#windowLimit", "aria-invalid"), "true");
  }
  await page.click("#windowReset");
  await page.click("#windowCancel");
  assert.equal(await page.isDisabled("#windowConsent"), true);
  await put(page, "windowFirst", custom(before));
  await put(page, "windowSecond", custom(after));
  assert.equal(await page.isDisabled("#windowConsent"), true);
  await put(page, "windowThird", custom(after));
  assert.equal(await page.isDisabled("#windowRun"), true);
  await page.check("#windowConsent");
  await page.click("#windowRun");
  await page.waitForSelector("#windowStatus small");
  assert.match(
    await page.textContent("#windowStatus"),
    /놓친 옵션 2개.*오늘 9개 중 비교 가능 7개.*보류 2개.*싼 옵션 2개/,
  );
  await page.fill("#windowLimit", "1");
  assert.match(await page.textContent("#windowStatus"), /놓친 옵션 2개/);
  await privateContent(page);
  await fit(page, width);
  await page.selectOption("#windowCurrency", "EUR");
  assert.equal(await page.textContent("#windowStatus"), "");
  assert.equal(await page.isChecked("#windowConsent"), false);
  await page.click("#windowCancel");
  await page.click("#windowReset");
}

async function since(page, width) {
  if (width === 320) {
    await page.click("#pricewindow summary");
    assert.equal(await page.isHidden("#since"), true);
    await page.evaluate(() => (location.hash = "since"));
    await page.waitForSelector("#since");
  }
  const fixed = await page.textContent(".windowLayout");
  const pair = () => page.locator("#since .clearPair strong").allTextContents();
  const found = "오늘 100,000원 확인",
    quiet = "오늘 후보 없음",
    closed = "완료 · 중복 확인 없음";
  assert.equal(await page.inputValue("#sincePrior"), "fee");
  for (const [prior, yesterday, expected, hint] of [
    ["fee", /98,000원.*3,000원.*101,000원/, [quiet, found], /등록일 기준/],
    ["miss", /접속하지 못해/, [found, found], /두 방식 모두 등록일/],
    ["quiet", /102,000원/, [found, found], /어제 판매가/],
    ["unknown", /장바구니 총액은 확인하지 못/, [quiet, found], /등록일 기준/],
    ["done", /98,000원.*2,000원/, [closed, closed], /요청이 끝났/],
  ]) {
    await page.selectOption("#sincePrior", prior);
    assert.match(await page.textContent("#sinceYesterday"), yesterday);
    assert.deepEqual(await pair(), expected);
    assert.match(await page.textContent("#sinceWhy"), hint);
    await fit(page, width);
  }
  assert.equal(await page.textContent(".windowLayout"), fixed);
  if (width === 320)
    assert.deepEqual(JSON.parse(await download(page, "#save", "twin-summary.json")), demo);
  await page.selectOption("#sincePrior", "fee");
}

async function windowFiles(page) {
  async function prepare(middle = custom(after)) {
    await put(page, "windowFirst", custom(before));
    await put(page, "windowSecond", middle);
    await put(page, "windowThird", custom(after));
    await page.check("#windowConsent");
  }
  await prepare(
    Buffer.from(
      custom(after)
        .toString()
        .split("\n")
        .filter((line) => !line.includes("PRIVATE-SKU-LAMP"))
        .join("\n"),
    ),
  );
  await page.click("#windowRun");
  await page.waitForSelector("#windowStatus small");
  assert.match(await page.textContent("#windowStatus"), /놓친 옵션 2개/);
  assert.deepEqual(JSON.parse(await download(page, "#save", "twin-summary.json")), demo);
  await prepare(Buffer.from([255, 254]));
  await page.click("#windowRun");
  await page.waitForSelector("#windowStatus.error");
  await privateContent(page);
  for (const action of ["replace", "currency", "revoke", "cancel", "reset", "hide"]) {
    await prepare();
    await page.evaluate(() => {
      const read = File.prototype.arrayBuffer;
      File.prototype.arrayBuffer = function () {
        File.prototype.arrayBuffer = read;
        return new Promise((resolve) => {
          window.resumeWindowRead = async () => resolve(await read.call(this));
        });
      };
    });
    await page.click("#windowRun");
    assert.match(await page.textContent("#windowStatus"), /읽는 중/);
    assert.equal(await page.isDisabled("#windowRun"), true);
    if (action === "replace") await put(page, "windowThird", custom(before));
    if (action === "currency") await page.selectOption("#windowCurrency", "MYR");
    if (action === "revoke") await page.uncheck("#windowConsent");
    if (action === "cancel") await page.click("#windowCancel");
    if (action === "reset") await page.click("#reset");
    if (action === "hide") await page.evaluate(() => window.dispatchEvent(new Event("pagehide")));
    await page.evaluate(() => window.resumeWindowRead());
    assert.equal(await page.textContent("#windowStatus"), "");
    assert.equal(await page.isChecked("#windowConsent"), false);
    if (["cancel", "reset", "hide"].includes(action))
      assert.deepEqual(
        await page.locator("#windowFiles input").evaluateAll((xs) => xs.map((x) => x.files.length)),
        [0, 0, 0],
      );
  }
  await page.click("#sample");
}

async function sellerFiles(page) {
  const sellerEmpty = async () => {
    assert.equal(await page.isHidden("#sellerResult"), true);
    assert.equal(await page.isDisabled("#sellerSave"), true);
    assert.equal(await page.isChecked("#sellerConsent"), false);
    assert.equal(await page.textContent("#sellerStatus"), "");
  };
  const prepare = async (data = custom(after)) => {
    await put(page, "sellerFile", data);
    await sellerEmpty();
    await page.fill("#sellerCountry", "KR");
    await page.fill("#sellerFee", "3000");
    assert.equal(await page.isDisabled("#sellerRun"), true);
    await page.check("#sellerConsent");
  };
  await put(page, "sellerFile", custom(after));
  await sellerEmpty();
  for (const key of ["Country", "Threshold", "Fee"])
    assert.equal(await page.inputValue("#seller" + key), "");
  await prepare();
  await page.click("#personalDemo");
  await page.click("#sellerRun");
  await page.waitForSelector("#sellerSave");
  await privateContent(page);
  assert.match(await page.textContent("#sellerStatus"), /내 상품.*8개 저장 대상.*무료배송 0개/);
  const data = (await download(page, "#sellerSave", "twin-shipping.tsv")).toString();
  assert.match(data, /PRIVATE-SKU-LAMP\t99000 KRW\tin_stock\tKR:::3000 KRW/);
  assert.doesNotMatch(
    data,
    /AG-|PRIVATE-(TITLE|OPTION|FILENAME)|onerror|101500|free_shipping_threshold/,
  );
  assert.deepEqual(JSON.parse(await download(page, "#save", "twin-summary.json")), demo);
  assert.match(await page.textContent("#personalStatus"), /101,500 KRW/);
  await page.selectOption("#sellerCurrency", "USD");
  await sellerEmpty();
  await page.selectOption("#sellerCurrency", "KRW");
  await prepare(Buffer.from(custom(after).toString().replaceAll("Active", "Draft")));
  await page.click("#sellerRun");
  await page.waitForFunction(() =>
    document.getElementById("sellerStatus").textContent.includes("9개 제외"),
  );
  assert.match(await page.textContent("#sellerStatus"), /공개·활성 미확인 9개/);
  assert.equal(await page.isDisabled("#sellerSave"), true);
  await prepare(Buffer.from([255, 254]));
  await page.click("#sellerRun");
  await page.waitForSelector("#sellerStatus.error");
  assert.equal(await page.isDisabled("#sellerSave"), true);
  for (const action of ["replace", "edit", "revoke", "cancel", "demo", "reset", "hide"]) {
    await prepare();
    await page.evaluate(() => {
      const read = File.prototype.arrayBuffer;
      File.prototype.arrayBuffer = function () {
        return new Promise((resolve) => {
          window.resumeSeller = async () => {
            File.prototype.arrayBuffer = read;
            resolve(await read.call(this));
          };
        });
      };
    });
    await page.click("#sellerRun");
    assert.match(await page.textContent("#sellerStatus"), /읽는 중/);
    if (action === "replace") await put(page, "sellerFile", before);
    if (action === "edit") await page.fill("#sellerThreshold", "90000");
    if (action === "revoke") await page.uncheck("#sellerConsent");
    if (action === "cancel") await page.click("#sellerCancel");
    if (action === "reset") await page.click("#reset");
    if (action === "demo") await page.click("#sellerDemo");
    if (action === "hide") await page.evaluate(() => window.dispatchEvent(new Event("pagehide")));
    await page.evaluate(() => window.resumeSeller());
    if (action === "demo") {
      assert.match(await page.textContent("#sellerStatus"), /가상 매장/);
      assert.doesNotMatch(
        (await download(page, "#sellerSave", "twin-shipping-example.tsv")).toString(),
        /PRIVATE-/,
      );
    } else await sellerEmpty();
    if (["reset", "cancel", "demo", "hide"].includes(action))
      assert.equal(await page.locator("#sellerFile").evaluate((e) => e.files.length), 0);
  }
}

async function delayed(page) {
  for (const action of ["replace", "reset", "currency", "revoke", "sample"]) {
    await put(page, "before", before);
    await put(page, "after", after);
    await approve(page);
    await page.evaluate(() => {
      const read = File.prototype.arrayBuffer;
      let done;
      const pause = new Promise((resolve) => {
        done = resolve;
      });
      File.prototype.arrayBuffer = function () {
        return pause.then(() => read.call(this));
      };
      window.resumeFile = () => {
        File.prototype.arrayBuffer = read;
      };
      window.resolveFile = done;
    });
    await page.click("#run");
    assert.match(await page.textContent("#status"), /읽는 중/);
    await page.evaluate(() => window.resumeFile());
    if (action === "replace") {
      await put(page, "after", before);
      await empty(page);
      await approve(page);
      await compare(page);
    }
    if (action === "reset") await page.click("#reset");
    if (action === "currency") await page.selectOption("#currency", "USD");
    if (action === "revoke") await page.uncheck("#scope");
    if (action === "sample") await page.click("#sample");
    await page.evaluate(() => window.resolveFile());
    await page.waitForTimeout(80);
    if (action === "replace")
      assert.equal(await page.locator("#metrics strong").first().textContent(), "0");
    else if (action === "sample") assert.match(await page.textContent("#origin"), /예시/);
    else await empty(page, action !== "revoke");
  }
  await page.evaluate(() => window.dispatchEvent(new Event("pagehide")));
  await empty(page);
}
(async () => {
  const browser = await chromium.launch({ headless: true });
  try {
    for (const version of ["source", "published"]) {
      const context = await browser.newContext({
        offline: true,
        acceptDownloads: true,
        locale: "ko-KR",
        serviceWorkers: "block",
      });
      const requests = [],
        errors = [];
      context.on("request", (r) => requests.push(r.url()));
      const page = await context.newPage();
      page.setDefaultTimeout(6500);
      page.on("pageerror", (e) => errors.push(e.message));
      page.on("websocket", (s) => errors.push(s.url()));
      page.on("dialog", async (d) => {
        errors.push(d.type());
        await d.dismiss();
      });
      if (version === "source") await page.setContent(source);
      else await page.goto(pathToFileURL(path).href);
      assert.equal(await page.isVisible("#launch"), version === "published");
      assert.equal(await page.isVisible("#standalone"), version === "source");
      assert.match(await page.textContent("#origin"), /예시/);
      await page.click("#inputs summary");
      assert.equal(await page.isVisible("#personalControls"), false);
      if (version === "published") {
        await page.evaluate(() => (location.hash = "personal"));
        await page.waitForSelector("#personalDemo");
      } else await page.click("#personal summary");
      assert.equal(await page.isVisible("#priorities"), false);
      if (version === "published") {
        await page.evaluate(() => (location.hash = "deadlines"));
        await page.waitForSelector("#priorities");
      } else await page.click("#deadlines summary");
      const trial = page.locator("#deadlineTrial");
      assert.equal(await trial.locator("table").isVisible(), false);
      await trial.locator("summary").press("Enter");
      assert.equal(await trial.locator("table").isVisible(), true);
      assert.deepEqual(await trial.locator("td").allTextContents(), [
        "68/96",
        "96/96",
        "96/96",
        "96/96",
        "68/96",
        "48/96",
        "38/48",
        "48/48",
      ]);
      const fixedTrial = await trial.innerText();
      await schedule(page);
      assert.equal(await page.isVisible("#budgetTable"), false);
      if (version === "published") {
        await page.evaluate(() => (location.hash = "budget"));
        await page.waitForSelector("#budgetTable");
      } else await page.click("#budget summary");
      for (const width of [320, 390, 768, 1280]) {
        await sample(page, width);
        await priceWindow(page, width);
        await since(page, width);
        await checkBudget(page, width);
        await sellerDemo(page, width);
        await voucherSample(page, width);
        await relayTime(page, width);
        await splitFare(page, width);
        await clearWin(page, width);
      }
      await windowFiles(page);
      await voucherFiles(page);
      await sellerFiles(page);
      await upload(page);
      await userRequests(page);
      await postageFiles(page);
      await merchantFiles(page);
      await delayed(page);
      assert.equal(await trial.innerText(), fixedTrial);
      await trial.locator("summary").press("Enter");
      assert.equal(await trial.locator("table").isVisible(), false);
      assert.deepEqual(errors, []);
      assert.deepEqual(requests, version === "source" ? [] : [pathToFileURL(path).href]);
      await context.close();
      console.log(
        version,
        "4 widths, price window, 11 filters, 5 currencies, personal caps, postage, relay timeline, split fare, delayed original, voucher audit, seller export, private export, invalid files, delayed reads, 6 budgets x 6 policies OK",
      );
    }
  } finally {
    await browser.close();
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
