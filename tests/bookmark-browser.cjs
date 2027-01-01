"use strict";
// Optional Chromium test. The page never visits a store.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const { chromium } = require("playwright");
const B = require("../tools/bookmark.cjs");
const { item, reply } = require("../examples/bookmark/demo.cjs");
const url = pathToFileURL(
  path.resolve(__dirname, "../docs/bookmark.ko.html"),
).href;
async function main() {
  const browser = await chromium.launch();
  try {
    const p = await browser.newPage({ offline: true });
    p.setDefaultTimeout(4000);
    const errors = [];
    p.on("pageerror", (e) => errors.push(String(e)));
    p.on("request", (r) => {
      if (r.url() !== url && !r.url().startsWith("blob:"))
        errors.push(r.url().slice(0, 100));
    });
    await p.goto(url);
    const text = (id) => p.locator("#" + id).innerText();
    const fit = async () =>
      assert.ok(
        await p.evaluate(
          () => document.documentElement.scrollWidth <= window.innerWidth,
        ),
      );
    assert.equal(await text("total"), "105,000원");
    for (const width of [1366, 980, 880, 768, 414, 375, 320]) {
      await p.setViewportSize({ width, height: 960 });
      await fit();
      const dir = process.env.BOOKMARK_SHOTS;
      if (dir && [1366, 375].includes(width))
        await p.screenshot({ path: path.join(dir, String(width) + ".png") });
    }
    for (const [i, n] of [
      120000,
      105000,
      100000,
      null,
      100000,
      100000,
    ].entries()) {
      await p.locator("#cases button").nth(i).click();
      assert.equal(
        await text("total"),
        n ? n.toLocaleString("ko-KR") + "원" : "확인 중단",
      );
      assert.equal(await text("pill"), i === 2 ? "조건 일치" : "보류");
      await fit();
    }
    const set = async (obj) =>
      p.locator("#file").setInputFiles({
        name: "item.json",
        mimeType: "application/json",
        buffer: Buffer.from(JSON.stringify(obj)),
      });
    const apply = async (obj) => {
      await p.fill("#reply", JSON.stringify(obj));
      await p.click("#check");
    };
    for (const [i, n] of [3, 2, 1, 0, 0].entries()) {
      await p.locator("#scenarios button").nth(i).click();
      assert.equal(await p.locator("#runs .matched").count(), n);
      if (i === 3)
        assert.ok(
          (await p.locator("#runs small").allTextContents()).every((x) =>
            x.includes("조회 0회"),
          ),
        );
      await fit();
    }
    await p.click("#example");
    assert.equal(await text("url"), B.plan([item]));
    assert.match(await text("rows"), /99,999원/);
    await apply({ ...reply, url: reply.url + "?stale" });
    assert.match(await text("result"), /대조할 수 없습니다/);
    assert.equal(await text("rows"), "");
    await p.click("#clear");
    assert.equal(await text("url"), "");
    await set({ ...item, extra: "<script>alert(1)</script>" });
    await p.waitForFunction(() =>
      document.querySelector("#summary").textContent.includes("형식이"),
    );
    await set(item);
    await p.waitForFunction(() => document.querySelector("#url").textContent);
    await p.click("#answers summary");
    await apply(reply);
    assert.match(await text("rows"), /총액 미확인/);
    await apply({ ...reply, rows: [] });
    assert.match(await text("rows"), /응답에 없음/);
    await fit();
    await p.click("#clear");
    assert.equal(await p.inputValue("#reply"), "");
    const download = p.waitForEvent("download");
    await p.click("#extension");
    const file = await download;
    assert.equal(file.suggestedFilename(), "OfferWatch-Extension.zip");
    const data = fs.readFileSync(await file.path());
    assert.equal(data.subarray(0, 2).toString(), "PK");
    assert.equal(
      data.toString("base64"),
      await p.getAttribute("#extension", "data-archive"),
    );
    for (let i = 0; i < 17; i++) {
      await p.selectOption("#cutoff", String(i));
      const label = await text("best");
      if (i < 12) aStarts(label, i + 1 + "번 조명");
      if (i === 12) assert.match(label, /상품 없음/);
      await fit();
    }
    function aStarts(label, expected) {
      assert.ok(label.startsWith(expected), label);
    }
    await p.selectOption("#cutoff", "6");
    await p.click("#merchant summary");
    assert.match(await text("computed"), /필수 105,000원.*선택 100,000원/);
    await p.check("#before");
    assert.match(await text("computed"), /필수 90,000원.*선택 90,000원/);
    await p.uncheck("#before");
    await p.fill("#gross", "-1");
    assert.match(await text("computed"), /원 단위/);
    await p.fill("#gross", "100000");
    await fit();
    const got = p.waitForEvent("download");
    await p.click("#plugins");
    const plugins = await got;
    assert.equal(plugins.suggestedFilename(), "OfferWatch-Shipping.zip");
    assert.match(await text("plugins"), /배송·쿠폰 플러그인 묶음/);
    assert.match(await text("merchant"), /동봉한 Coverage/);
    assert.equal(
      fs.readFileSync(await plugins.path()).toString("base64"),
      await p.getAttribute("#plugins", "data-plugins"),
    );
    const trials = JSON.parse(await p.locator("#model").textContent()).recheck;
    const names = [
      "same",
      "unrelated",
      "entrant",
      "rise",
      "lower",
      "higher",
      "fee",
      "block6",
      "block67",
      "last",
      "both",
      "empty",
      "restricted",
      "expired",
      "revoked",
    ];
    assert.deepEqual(trials.map((t) => t.name).sort(), names.sort());
    assert.equal(await p.inputValue("#rank-case"), "both");
    assert.equal(await text("rank-before"), "12번 · 99,000원");
    assert.equal(await text("rank-after"), "6번 · 94,200원");
    assert.match(await text("rank-delta"), /4,800원 낮습니다/);
    const pair = ([id, total]) =>
      id + "번 · " + total.toLocaleString("ko-KR") + "원";
    for (const t of trials) {
      await p.selectOption("#rank-case", t.name);
      const revoked = t.name === "revoked";
      assert.equal(
        await text("rank-before"),
        t.previous ? pair(t.previous) : "선택 없음",
      );
      assert.equal(
        await text("rank-after"),
        revoked ? "동의 철회" : t.truth ? pair(t.truth) : "해당 상품 없음",
      );
      const rows = await p.locator("#rank-results tr").evaluateAll((els) =>
        els.map((tr) => ({
          mode: tr.dataset.mode,
          shown: tr.querySelector("b").textContent,
          status: tr.querySelector("span").className,
          label: tr.querySelector("span").textContent,
          counts: tr.lastElementChild.textContent,
        })),
      );
      assert.deepEqual(
        rows.map((r) => r.mode),
        ["old", "cart", "shipping", "reuse", "late", "fresh"],
      );
      for (const row of rows) {
        const { shown, carts, reads } = t.modes[row.mode];
        if (revoked) assert.equal(shown, null);
        const incomplete = ["restricted", "expired"].includes(t.name);
        const usesCoverage = ["reuse", "late", "fresh"].includes(row.mode);
        assert.equal(
          row.label === "정보 누락 · 보류",
          incomplete && usesCoverage,
        );
        if (t.name === "empty" && usesCoverage)
          assert.equal(row.label, "대상 없음");
        assert.equal(row.shown, shown ? pair(shown) : "표시 없음");
        assert.equal(row.counts, `목록 ${reads}회 · 카트 ${carts}회`);
        const match = shown && t.truth && pair(shown) === pair(t.truth);
        assert.equal(
          row.status,
          match ? "match" : !shown && (revoked || !t.truth) ? "hold" : "warn",
        );
      }
      if (["restricted", "expired"].includes(t.name))
        assert.match(await text("rank-delta"), /공개되지 않았습니다.*보류/);
      await fit();
    }
    await p.selectOption("#rank-case", "both");
    await p.click("#rank-calc summary");
    assert.equal(await p.inputValue("#rank-position"), "19");
    for (const prior of [false, true]) {
      await p.setChecked("#rank-prior", prior);
      const limit = prior ? 37 : 19;
      const earlier = prior ? 2 : 0;
      for (const rank of [1, limit - 1, limit, 100]) {
        await p.fill("#rank-position", String(rank));
        assert.equal(
          await text("rank-totals"),
          `순차 확인 ${1 + rank + earlier}회 · 적용 대상 공개 ${2 + earlier}회`,
        );
        const explanation = await text("rank-limit");
        assert.ok(explanation.includes(`${limit}번째`));
        assert.ok(
          explanation.includes(
            `${(1 + rank + earlier) / (2 + earlier)}배입니다`,
          ),
        );
        await fit();
      }
    }
    for (const invalid of ["", "0", "2.5", "101"]) {
      await p.fill("#rank-position", invalid);
      assert.match(await text("rank-totals"), /정수를 입력/);
      assert.equal(await text("rank-limit"), "");
    }
    await p.uncheck("#rank-prior");
    await p.fill("#rank-position", "19");
    await p.click("#rank-calc summary");
    await p.click("#rank-guide summary");
    await fit();
    const coverage = p.waitForEvent("download");
    await p.click("#coverage");
    const zip = await coverage;
    assert.equal(zip.suggestedFilename(), "offerwatch-coverage-0.1.0.zip");
    const contents = fs.readFileSync(await zip.path());
    assert.equal(contents.subarray(0, 2).toString(), "PK");
    assert.equal(
      contents.toString("base64"),
      await p.getAttribute("#coverage", "data-coverage"),
    );
    await p.click("#rank-guide summary");
    if (process.env.BOOKMARK_SHOTS) {
      for (const width of [375, 1280]) {
        await p.setViewportSize({ width, height: 960 });
        await p.locator("#recheck").screenshot({
          path: path.join(process.env.BOOKMARK_SHOTS, `recheck-${width}.png`),
        });
      }
      await p.setViewportSize({ width: 1280, height: 960 });
      await p.locator("#allowance").screenshot({
        path: path.join(process.env.BOOKMARK_SHOTS, "allowance.png"),
      });
    }
    assert.deepEqual(errors, []);
    console.log(
      "7 widths, 6 options + 5 wake scenarios, saved JSON, stale API rejection + 17 shipping conditions, 15 rechecks × 6 modes, calculator and three downloads passed",
    );
  } finally {
    await browser.close();
  }
}
main().catch((err) => {
  console.error(err);
  process.exitCode = 1;
});
