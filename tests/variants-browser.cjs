"use strict";
const { chromium } = require("playwright"),
  { pathToFileURL } = require("node:url"),
  { readFileSync } = require("node:fs"),
  { resolve, dirname } = require("node:path"),
  assert = require("node:assert/strict"),
  { execFileSync } = require("node:child_process");
const file = resolve(process.argv[2] || "docs/variants.ko.html"),
  root = resolve(dirname(file), ".."),
  src = resolve(root, "examples/variants");
const read = (f) => JSON.parse(readFileSync(resolve(src, f + ".json")));
(async () => {
  const browser = await chromium.launch({ headless: true });
  try {
    const p = await browser.newPage({ locale: "ko-KR" }),
      errors = [];
    p.on("pageerror", (e) => errors.push(e.message));
    p.on("console", (m) => {
      if (m.type() === "error") errors.push(m.text());
    });
    await p.route(/https?:/, (r) => {
      errors.push("network");
      return r.abort();
    });
    await p.goto(pathToFileURL(file).href);
    p.setDefaultTimeout(4500);
    const $ = (id) => p.locator("#" + id);
    const data = read("measured");
    assert.deepEqual(JSON.parse(await $("measurements").textContent()), data);
    const save = async () => {
      const [d] = await Promise.all([
        p.waitForEvent("download"),
        $("save").click(),
      ]);
      return d.path();
    };
    const check = async (v) => assert.equal(await $("choice").textContent(), v);
    const publicFile = await save();
    assert.deepEqual(JSON.parse(readFileSync(publicFile)), read("seller"));
    assert.deepEqual(
      execFileSync(
        "python3",
        [
          "-E",
          "-s",
          "-B",
          "-m",
          "tools.variants",
          "publish",
          publicFile,
          "--linked",
        ],
        { cwd: root },
      ),
      readFileSync(resolve(src, "notice.html")),
    );
    await $("ka").uncheck();
    await $("qa").uncheck();
    assert.deepEqual(readFileSync(await save()), readFileSync(publicFile));
    for (const width of [320, 360, 768, 1280]) {
      await p.setViewportSize({ width, height: 900 });
      await $("reset").click();
      await check("킹 · 90,000원");
      await $("ks").uncheck();
      await check("확인할 후보 없음");
      await $("qp").fill("94000");
      await check("퀸 · 99,000원");
      await $("ks").check();
      await check("킹 · 90,000원");
      await $("basis").selectOption("after");
      await check("퀸 · 99,000원");
      await $("qa").uncheck();
      await check("확인할 후보 없음");
      await $("kp").fill("110000");
      await check("킹 · 100,000원");
      await $("ka").uncheck();
      await check("확인할 후보 없음");
      await $("qa").check();
      await $("ka").check();
      await $("qp").fill("95000");
      await check("퀸 · 100,000원");
      for (const v of ["", "10000", "100001.5", "1000000"]) {
        await $("qp").fill(v);
        assert.equal(await $("save").isDisabled(), true);
        await check("상품가를 확인해 주세요");
      }
      await $("qp").fill("999999");
      await $("kp").fill("999998");
      await p.locator("details").evaluate((x) => (x.open = true));
      for (const group of ["normal", "extra"]) {
        await $("group").selectOption(group);
        const part = data.filter(
            (r) => (r.case[0] === "normal") === (group === "normal"),
          ),
          total = part.filter((r) => r.eligible).length;
        const keys = [
          "first",
          "html",
          "linked",
          "stored",
          "terms",
          "structured",
          "prefer",
          "pair",
        ];
        const expected = keys.map((k) => {
          const sum = (name) => part.reduce((n, r) => n + r.by[k][name], 0);
          return [
            String(sum("checks")),
            sum("confirmed") + "/" + total,
            sum("best") + "/" + total,
            String(sum("unknown")),
          ];
        });
        assert.deepEqual(
          await p
            .locator("#results tr")
            .evaluateAll((tr) =>
              tr.map((r) =>
                Array.from(r.querySelectorAll("td"), (td) => td.textContent),
              ),
            ),
          expected,
        );
        assert.equal(
          await p.evaluate(() => document.documentElement.scrollWidth),
          width,
        );
      }
    }
    assert.deepEqual(errors, []);
    console.log(
      "Variants · 4 widths, offline public export, 8 methods and 2 cohorts verified",
    );
  } finally {
    await browser.close();
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
