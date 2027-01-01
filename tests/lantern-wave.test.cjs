"use strict";
const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const { costs, scenario } = require("../docs/lantern-wave.js");
const local = (ext) => path.join(__dirname, "../docs/lantern-wave." + ext);

test("first reads, private checks and initial inventory have distinct denominators", () => {
  assert.deepEqual(costs(100, 100, 1, false), {
    groups: 1,
    initial: 0,
    alone: 203,
    together: 5,
    saved: 198,
    ten: 6,
    hundred: 0,
  });
  assert.deepEqual(costs(100, 100, 1, true), {
    groups: 1,
    initial: 1,
    alone: 204,
    together: 6,
    saved: 198,
    ten: 6,
    hundred: null,
  });
  assert.deepEqual(costs(100, 8, 5, false), {
    groups: 13,
    initial: 0,
    alone: 215,
    together: 41,
    saved: 174,
    ten: null,
    hundred: null,
  });
  assert.deepEqual(costs(1, 100, 0, false), {
    groups: 1,
    initial: 0,
    alone: 2,
    together: 2,
    saved: 0,
    ten: null,
    hundred: null,
  });
  assert.equal(costs(100, 100, 100, false).together, 302);
  assert.equal(costs(100, 1, 100, false).saved, 0);
});

test("all integer inputs agree with independent packing and direct threshold counts", () => {
  for (let n = 1; n <= 100; n++) {
    for (let g = 1; g <= 100; g++) {
      let groups = 0;
      for (let remaining = n; remaining > 0; remaining -= g) groups++;
      for (const initial of [false, true]) {
        const base = Number(initial);
        let ten = null,
          hundred = null;
        for (let k = 0; k <= n; k++) {
          const row = costs(n, g, k, initial);
          const alone = n + n + k + k + k + base;
          const together = groups + groups + k + k + k + base;
          assert.equal(row.alone, alone);
          assert.equal(row.together, together);
          assert.equal(row.saved, alone - together);
          if (10 * together <= alone) ten = k;
          if (100 * together <= alone) hundred = k;
        }
        const top = costs(n, g, n, initial);
        assert.equal(top.ten, ten);
        assert.equal(top.hundred, hundred);
      }
    }
  }
});

test("invalid requests cannot silently change the displayed assumptions", () => {
  for (const bad of ["1", true, null, undefined, NaN, Infinity, -1, 101, 2.1]) {
    assert.throws(() => costs(bad, 2, 1, false), RangeError);
    assert.throws(() => costs(100, bad, 1, false), RangeError);
    assert.throws(() => costs(100, 1, bad, false), RangeError);
  }
  for (const tuple of [
    [0, 1, 0, false],
    [10, 0, 0, true],
    [9, 10, 10, false],
    [1, 1, 0, "true"],
    [1, 1, 0, 0],
  ])
    assert.throws(() => costs(...tuple), RangeError);
  for (const key of ["__proto__", "constructor", "", true, ["normal"], null])
    assert.throws(() => scenario(key), RangeError);
});

test("a real first opportunity is found exactly at budget", () => {
  const normal = scenario("normal");
  assert.equal(normal.error, "none");
  assert.equal(normal.quote, 297700);
  assert.deepEqual(normal.fresh, {
    amounts: [302700, 297700, 297700],
    checked: true,
    shown: true,
  });
  assert.deepEqual(normal.fresh, normal.reused);
  normal.fresh.amounts[0] = 0;
  assert.equal(scenario("normal").fresh.amounts[0], 302700);
});

test("stale enrollment invents an opportunity and a stale return suppresses one", () => {
  const enroll = scenario("enroll"),
    wake = scenario("wake");
  assert.equal(enroll.error, "wrong");
  assert.deepEqual(enroll.fresh, {
    amounts: [297700, 297700, 297700],
    checked: false,
    shown: false,
  });
  assert.deepEqual(enroll.reused, scenario("normal").fresh);
  assert.equal(wake.error, "missed");
  assert.deepEqual(wake.fresh, scenario("normal").fresh);
  assert.deepEqual(wake.reused, {
    amounts: [302700, 302700, 297700],
    checked: false,
    shown: false,
  });
});

test("a new public read after a private quote catches a reinstated limit", () => {
  const after = scenario("after");
  assert.equal(after.error, "wrong");
  assert.deepEqual(after.fresh, {
    amounts: [302700, 297700, 302700],
    checked: true,
    shown: false,
  });
  assert.deepEqual(after.reused, scenario("normal").fresh);
  assert.equal(after.fresh.amounts[2] - after.quote, 5000);
});

test("the exercise is local, does not persist user settings or send requests", () => {
  const html = fs.readFileSync(local("ko.html"), "utf8");
  const js = fs.readFileSync(local("js"), "utf8");
  for (const policy of [
    "default-src 'none'",
    "connect-src 'none'",
    "form-action 'none'",
  ])
    assert.ok(html.includes(policy));
  assert.deepEqual(
    [...html.matchAll(/(?:src|href)="([^"]+)"/g)].map((m) => m[1]),
    ["lantern-wave.js", "lantern-limit.ko.html"],
  );
  assert.doesNotMatch(
    js,
    /\b(fetch|Notification|XMLHttpRequest|localStorage|sessionStorage|indexedDB|innerHTML|outerHTML|DOMParser|insertAdjacentHTML|WebSocket|sendBeacon|eval)\b/,
  );
  const ids = [...html.matchAll(/\bid="([^"]+)"/g)].map((m) => m[1]);
  assert.equal(ids.length, new Set(ids).size);
  for (const [, id] of js.matchAll(/byId\("([^"]+)"\)/g))
    assert.ok(ids.includes(id), id);
});

if (process.env.LANTERN_WAVE_BROWSER === "1") {
  test("offline Chromium handles narrow screens, thresholds, keyboard and all timing changes", async (t) => {
    const { chromium } = require("playwright");
    const browser = await chromium.launch();
    t.after(() => browser.close());
    const page = await browser.newPage({
      offline: true,
      serviceWorkers: "block",
      locale: "ko-KR",
    });
    const received = [],
      errors = [];
    const files = ["ko.html", "js"].map(
      (ext) => pathToFileURL(local(ext)).href,
    );
    page.on("request", (r) => received.push(r.url()));
    page.on("pageerror", (e) => errors.push(e.message));
    await page.route("**/*", (r) =>
      files.includes(r.request().url()) ? r.continue() : r.abort(),
    );
    await page.goto(files[0]);
    const text = (id) => page.textContent("#" + id);
    const output = async (alone, batch, factor) => {
      assert.equal(await text("direct"), alone + "회");
      assert.equal(await text("merged"), batch + "회");
      assert.equal(await text("factor"), factor + "배");
      assert.equal(
        await text("compact"),
        `전체 ${alone}회 → ${batch}회 · ${factor}배`,
      );
    };
    const overflow = async () => {
      const extra = await page.evaluate(() =>
        [
          ...document.querySelectorAll(
            "html, main, section, table, fieldset, .grid, .guide, .summary",
          ),
        ]
          .filter((e) => e.scrollWidth > e.clientWidth + 1)
          .map((e) => e.tagName + "#" + e.id),
      );
      assert.deepEqual(extra, []);
    };
    for (const width of [320, 390, 800, 801, 1200]) {
      await page.setViewportSize({ width, height: 850 });
      await page.click("#reset");
      await output(203, 5, 40.6);
      assert.equal(await page.isVisible("#compact"), width <= 800);
      assert.equal(
        await page.getAttribute("#eligible", "aria-valuetext"),
        "1건",
      );
      assert.equal(await text("first"), "200회 → 2회 · 100배");
      await overflow();
      await page.click('button[value="0"]');
      await output(200, 2, 100);
      assert.equal(await page.getAttribute("#hundred", "data-met"), "true");
      await page.check("#catalog");
      await output(201, 3, 67);
      assert.equal(await page.getAttribute("#hundred", "data-met"), "false");
      await page.click('button[value="all"]');
      await output(501, 303, 1.65);
      await page.focus("#total");
      await page.keyboard.press("Home");
      await output(6, 6, 1);
      assert.equal(await page.inputValue("#eligible"), "1");
      assert.ok(await page.isDisabled('button[value="5"]'));
      await page.keyboard.press("End");
      await page.focus("#size");
      await page.keyboard.press("Home");
      await output(204, 204, 1);
      await page.keyboard.press("ArrowRight");
      await output(204, 104, 1.96);
      await page.locator("summary").click();
      await overflow();
      for (const [kind, fresh, reused] of [
        ["enroll", "알림 보류", "오알림"],
        ["wake", "첫 기회 알림", "기회 누락"],
        ["after", "알림 보류", "오알림"],
        ["normal", "첫 기회 알림", "첫 기회 알림"],
      ]) {
        await page.check('input[value="' + kind + '"]');
        assert.equal(await text("fresh"), fresh);
        assert.equal(await text("reused"), reused);
        assert.ok(await text("reason"));
        await overflow();
      }
      await page.click("#reset");
      await output(203, 5, 40.6);
      assert.ok(await page.isChecked("#normal"));
      assert.equal(
        await page.getAttribute("#solo-public", "width"),
        String(20000 / 203),
      );
    }
    assert.deepEqual(received, files);
    assert.deepEqual(errors, []);
  });
}
