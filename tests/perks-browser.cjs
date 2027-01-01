"use strict";
const { chromium } = require("playwright"),
  { pathToFileURL } = require("node:url"),
  { readFileSync } = require("node:fs"),
  { resolve, dirname } = require("node:path"),
  assert = require("node:assert/strict"),
  { execFileSync } = require("node:child_process");
const file = resolve(process.argv[2] || "docs/perks.ko.html"),
  root = resolve(dirname(file), ".."),
  src = resolve(root, "examples/perks");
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
    await p.locator('a[href="#resume"]').click();
    assert.equal(new URL(p.url()).hash, "#resume");
    assert(await $("resume").isVisible());
    assert(
      await $("resume").evaluate(
        (el) => Math.abs(el.getBoundingClientRect().top) < 20,
      ),
    );
    const data = read("measured");
    assert.deepEqual(JSON.parse(await $("measurements").textContent()), data);
    const save = async (id = "save") => {
      const [d] = await Promise.all([
        p.waitForEvent("download"),
        $(id).click(),
      ]);
      return d.path();
    };
    const check = async (v) => assert.equal(await $("choice").textContent(), v);
    const original = await save();
    assert.deepEqual(JSON.parse(readFileSync(original)), read("seller"));
    assert.deepEqual(
      execFileSync(
        "python3",
        ["-E", "-s", "-B", "-m", "tools.perks", "publish", original, "--typed"],
        { cwd: root },
      ),
      readFileSync(resolve(src, "notice.html")),
    );
    const fixtures = JSON.parse(
      readFileSync(resolve(root, "examples/resend/measured.json")),
    );
    assert.deepEqual(JSON.parse(await $("resumption").textContent()), fixtures);
    await p.locator("section:first-child details summary").first().click();
    const lag = JSON.parse(
      readFileSync(resolve(root, "examples/resend/lag.json")),
    );
    assert.deepEqual(JSON.parse(await $("delays").textContent()), lag);
    const issued = await save("issue");
    assert.deepEqual(
      readFileSync(issued),
      execFileSync(
        "python3",
        [
          "-B",
          "-m",
          "tools.resend",
          "publish",
          original,
          "--campaign",
          "LAMP-DEMO",
          "--revision",
          "1",
        ],
        { cwd: root },
      ),
    );
    await $("budget").fill("91000");
    await $("a3").uncheck();
    assert.deepEqual(readFileSync(await save()), readFileSync(original));
    assert.deepEqual(readFileSync(await save("issue")), readFileSync(issued));
    await $("flip").click();
    const changed = await save();
    const revised = await save("issue");
    assert.deepEqual(
      readFileSync(revised),
      execFileSync(
        "python3",
        ["-B", "-m", "tools.resend", "revise", issued, changed],
        { cwd: root },
      ),
    );
    await p.locator("section:first-child details summary").first().click();
    for (const width of [320, 360, 768, 1280]) {
      await p.setViewportSize({ width, height: 900 });
      await $("reset").click();
      await check("perk04 · 95,000원");
      await $("flip").click();
      await check("perk03 · 100,000원");
      await $("a2").uncheck();
      await check("확인할 후보 없음");
      await $("budget").fill("105000");
      await check("perk01 · 105,000원");
      await $("m1").fill("110000");
      await check("perk02 · 85,000원");
      await $("d1").fill("110000");
      await check("입력을 확인해 주세요");
      assert(await $("save").isDisabled());
      await $("reset").click();
      await $("fee").fill("0");
      await check("perk01 · 90,000원");
      await $("fee").fill("");
      assert(await $("save").isDisabled());
      await $("reset").click();
      for (let i = 0; i < 4; i++) await $("a" + i).uncheck();
      await check("확인할 후보 없음");
      assert.deepEqual(readFileSync(await save()), readFileSync(original));
      await $("reset").click();
      for (const v of ["base", "2", "4", "12", "extra", "fresh"]) {
        await $("range").selectOption(v);
        const part =
          v === "fresh"
            ? data.slice(32)
            : v === "extra"
              ? data.slice(24, 32)
              : data
                  .slice(0, 24)
                  .filter((x) => v === "base" || x.case[1] === Number(v));
        const n = part.filter((x) => x.eligible).length;
        const expected = (
          v === "fresh"
            ? [
                "price",
                "face",
                "html",
                "typed",
                "retry",
                "latest",
                "latest_json",
                "all",
              ]
            : [
                "price",
                "first",
                "face",
                "limits",
                "html",
                "typed",
                "retry",
                "all",
              ]
        ).map((k) => {
          const sum = (field) => part.reduce((s, r) => s + r.by[k][field], 0);
          return [
            String(sum("checks")),
            sum("saved") + "/" + n,
            sum("confirmed") + "/" + n,
            String(sum("unknown")),
          ];
        });
        assert.deepEqual(
          await p
            .locator("#results tr")
            .evaluateAll((rows) =>
              rows.map((row) =>
                Array.from(row.querySelectorAll("td"), (td) => td.textContent),
              ),
            ),
          expected,
        );
        assert.equal(
          await p.evaluate(() => document.documentElement.scrollWidth),
          width,
        );
      }
      async function compare(rows) {
        const n = rows.filter((r) => r.eligible).length;
        const expected = [
          "first",
          "last",
          "typed",
          "revision",
          "page",
          "merge",
          "retry",
          "all",
        ].map((key) => {
          const sum = (field) => rows.reduce((a, b) => a + b.by[key][field], 0);
          return [
            String(sum("checks")),
            n ? sum("confirmed") + "/" + n : "—",
            n ? sum("lowest") + "/" + n : "—",
            String(sum("unknown")),
          ];
        });
        assert.deepEqual(
          await p
            .locator("#outcomes tr")
            .evaluateAll((rows) =>
              rows.map((row) =>
                Array.from(row.querySelectorAll("td"), (td) => td.textContent),
              ),
            ),
          expected,
        );
        assert.equal(
          await p.evaluate(() => document.documentElement.scrollWidth),
          width,
        );
      }
      for (const row of fixtures.slice(0, 20)) {
        await $("change").selectOption(row.case[0]);
        await $("delivery").selectOption(row.case[1]);
        await compare([row]);
        assert.equal(
          await $("live").textContent(),
          row.winner === "perk01"
            ? "1번 · 90,000원"
            : row.winner === "perk02"
              ? "2번 · 95,000원"
              : "조건 충족 없음",
        );
      }
      await $("scope").selectOption("common");
      await compare(fixtures.slice(0, 20));
      await $("scope").selectOption("extra");
      await compare(fixtures.slice(20));
      await p.locator("#delay summary").click();
      assert.equal(await p.locator("#delayRows tr").count(), 8);
      assert.equal(
        await p.evaluate(() => document.documentElement.scrollWidth),
        width,
      );
      assert.equal(
        await p
          .locator("#delayRows tr")
          .last()
          .locator("td")
          .nth(1)
          .textContent(),
        "144",
      );
      await p.locator("#delay summary").click();
    }
    assert.deepEqual(errors, []);
    console.log(
      "Perks · 4 widths, private approval, public export, revision numbers, 6 cohorts and 22 resumption tables verified",
    );
  } finally {
    await browser.close();
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
