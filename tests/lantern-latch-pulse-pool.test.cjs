"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");
const { createHash } = require("node:crypto");
const { execFileSync } = require("node:child_process");
const fs = require("node:fs");
const path = require("node:path");
const { pathToFileURL } = require("node:url");

const root = path.resolve(__dirname, "..");
const file = path.join(root, "docs/lantern-latch-pulse-pool.ko.html");
const html = fs.readFileSync(file, "utf8");
const archive = Buffer.from(
  html.match(/const archive="([A-Za-z0-9+/=]+)";/)[1],
  "base64",
);
const data = JSON.parse(html.match(/const measured=(\{[^\n]*\});/)[1]);
const name = "OfferWatch-History.pyz";
const digest = (raw, fmt) => createHash("sha256").update(raw).digest(fmt);
const config = { cwd: root, timeout: 20000, stdio: ["ignore", "pipe", "pipe"] };

test("published page and offline program reproduce from source", () => {
  const rendered = execFileSync(
    "python3",
    [
      "-B",
      "-c",
      "from optional import lantern_latch_pulse_pool_page as p; import sys; sys.stdout.buffer.write(p.render())",
    ],
    config,
  );
  assert.equal(rendered.toString(), html);
  for (const folder of ["artifacts", ""]) {
    const p = path.join(root, folder, name);
    if (fs.existsSync(p)) assert.deepEqual(fs.readFileSync(p), archive);
  }
  assert.ok(html.includes(digest(archive, "hex")));
  const policy = html.match(
    /http-equiv="Content-Security-Policy" content="([^"]+)"/,
  )[1];
  const hashes = ["style", "script"].map((tag) => {
    const bodies = [
      ...html.matchAll(new RegExp("<" + tag + ">(.*?)</" + tag + ">", "gs")),
    ];
    assert.equal(bodies.length, 1);
    return tag + "-src 'sha256-" + digest(bodies[0][1], "base64") + "'";
  });
  assert.equal(
    policy,
    [
      "default-src 'none'",
      "connect-src 'none'",
      ...hashes,
      "base-uri 'none'",
      "form-action 'none'",
    ].join("; "),
  );
  assert.doesNotMatch(
    html,
    /innerHTML|localStorage|sessionStorage|XMLHttpRequest|fetch\(|<form|<iframe|sendBeacon/,
  );
});

test("lookup tables separate caps, sources, costs and screen controls", () => {
  const { market, screen, visits } = data;
  assert.equal(visits[20].ended, 11229);
  assert.equal(visits[20].shared, 9134);
  assert.equal(visits[5].shared, 15040);
  for (const [interval, group] of Object.entries(visits)) {
    assert.equal(group.episodes, 20366);
    assert.equal(group.ended + group.ceiling, group.episodes);
    assert.equal(group.reads * Number(interval), 81180);
  }
  assert.equal(market.primary.groups, 4059);
  for (const slots of [2, 4, 8, 32]) {
    for (const method of ["fixed", "shared", "oldest"]) {
      const combined = market.primary[slots][method];
      for (const field of ["space", "90", "95", "99"]) {
        const sums = market.feb[slots][method][field].map(
          (n, i) => n + market.sep[slots][method][field][i],
        );
        assert.deepEqual(combined[field], sums);
      }
    }
  }
  assert.deepEqual(
    market.primary[4].shared[95],
    [40590, 9137, 3, 1395, 1, 12, 498, 0, 429, 0],
  );
  assert.deepEqual(
    market.primary[4].fixed.space,
    [162360, 66674, 867529, 2958],
  );
  assert.deepEqual(
    market.primary[4].shared.space,
    [162360, 69353, 890057, 4048],
  );
  for (const group of Object.values(market)) {
    for (const k of [2, 4, 8, 32]) {
      for (const pct of [90, 95, 99]) {
        const row = group[k].shared[pct];
        assert.equal(row[7] + row[9], 0);
        assert.equal(row[2] + row[6], group[k].fixed[pct][2]);
      }
    }
  }
  for (const [key, hits] of Object.entries({
    4: [4, 4, 7, 9],
    8: [4, 9, 9, 9],
    stress: [0, 0, 1, 3],
  })) {
    const extra = key === "stress";
    for (const [i, arm] of [
      "current_html",
      "fixed",
      "shared",
      "history_html",
    ].entries()) {
      const [found, total, bytes, unwanted, controls, ...errors] =
        screen[key][arm];
      assert.equal(found, hits[i]);
      assert.equal(total, extra ? 3 : 9);
      assert.ok(bytes > 0);
      assert.equal(controls, extra ? 1 : 15);
      assert.deepEqual([unwanted, ...errors], [0, 0, 0, 0, 0]);
    }
  }
});

const browser = process.env.LANTERN_FEED_BROWSER === "1";
test(
  "local seller files, all 72 views, failure handling, keyboard download and no outgoing requests",
  { skip: !browser, timeout: 90000 },
  async () => {
    const app = await require("playwright").chromium.launch();
    try {
      const page = await app.newPage({
        locale: "ko-KR",
        offline: true,
        serviceWorkers: "block",
      });
      page.setDefaultTimeout(6000);
      const errors = [];
      page.on("pageerror", (e) => errors.push(e.message));
      page.on("request", (r) => {
        if (!/^(file:|blob:)/.test(r.url())) errors.push(r.url());
      });
      page.on("console", (m) => {
        if (m.type() === "error") errors.push(m.text());
      });
      await page.goto(pathToFileURL(file).href);
      const text = (sel) => page.textContent("#" + sel);
      const output = page.locator("#output");
      const result = async (size, choice) => {
        assert.equal(await text("fixedSpace"), "10칸 필요");
        assert.equal(await text("sharedSpace"), size + "칸 필요");
        assert.equal(
          await text("sharedChoice"),
          "상품당 " + choice + "칸 단계",
        );
      };
      await result(6, 4);
      await page.locator("#together").press("Enter");
      await result(10, 8);
      assert.equal(await text("sharedExample"), "0 / 2건 복원");
      assert.match(await text("breakpoint"), /2칸이면 4번째.*4칸이면 6번째/);
      await page.selectOption("#early", "4");
      assert.match(await text("breakpoint"), /4칸이면 6번째.*8칸이면 끝까지/);
      await page.locator("#try").press("Space");
      await result(6, 4);
      await page.evaluate(() =>
        document.querySelectorAll("details").forEach((el) => (el.open = true)),
      );
      for (const width of [
        320, 360, 375, 390, 540, 760, 761, 900, 1100, 1440,
      ]) {
        await page.setViewportSize({ width, height: 800 });
        assert.ok(
          await page.evaluate(
            () => document.documentElement.scrollWidth <= innerWidth,
          ),
          "overflow at " + width,
        );
      }
      const sheets = [99000, 102000, 100000, 99900, 99000, 98000].map(
        (n, i) => {
          const at = "2026-01-0" + (1 + i) + "T09:00:00+09:00";
          const csv =
            "id,price,shipping,availability,observed_at\nPRIVATE998," +
            (n - 4000) +
            " KRW,KR:::4000 KRW,in_stock," +
            at +
            "\nTEA,98000 KRW,KR:::4000 KRW,in_stock," +
            at +
            "\n";
          return {
            name: "confidential" + i + ".csv",
            mimeType: "text/csv",
            buffer: Buffer.from(csv),
          };
        },
      );
      const select = (files) => page.setInputFiles("#files", files);
      await select([...sheets].reverse());
      await output.waitFor({ state: "visible" });
      await result(6, 4);
      assert.match(await text("status"), /내 가격표.*6장/);
      assert.equal(await page.inputValue("#files"), "");
      assert.match(await text("breakpoint"), /2칸이면 5번째.*4칸이면 끝까지/);
      assert.doesNotMatch(
        await page.innerText("body"),
        /PRIVATE998|confidential/,
      );
      for (const bad of [
        [sheets[0]],
        [sheets[0], sheets[0]],
        [sheets[0], { ...sheets[1], buffer: Buffer.from([255]) }],
      ]) {
        await select(bad);
        await page.waitForSelector("#status.error");
        assert.ok(await output.isHidden());
        assert.equal(await text("fixedSpace"), "");
      }
      await select(sheets);
      await output.waitFor({ state: "visible" });
      await result(6, 4);
      await page.locator("#clear").press("Enter");
      assert.equal(await text("breakpoint"), "");
      assert.equal(await text("early"), "");
      await select(sheets.slice(0, 2));
      await output.waitFor({ state: "visible" });
      assert.ok(await page.locator("#forecast").isHidden());
      await page.locator("#clear").press("Enter");
      assert.ok(await output.isHidden());
      assert.equal(await text("status"), "");
      assert.match(await text("change"), /501건 → 3건.*167배/);
      const bars = (sel) =>
        page
          .locator(sel + " progress")
          .evaluateAll((els) => els.map((p) => [p.value, p.max]));
      assert.match(await text("costNote"), /4,059회.*최대 3건/);
      for (const [gap, group] of Object.entries(data.visits)) {
        await page.selectOption("#interval", gap);
        assert.deepEqual(
          await bars("#visitGrid"),
          ["current_only", "fixed", "shared", "ceiling"].map((key) => [
            group[key],
            20366,
          ]),
        );
        if (gap === "5")
          assert.match(await text("costNote"), /16,236회.*4배.*5,906건/);
      }
      for (const [id, table] of Object.entries(data.market)) {
        await page.selectOption("#dataset", id);
        for (const k of ["2", "4", "8", "32"]) {
          await page.selectOption("#limit", k);
          for (const pct of ["90", "95", "99"]) {
            await page.selectOption("#cap", pct);
            assert.deepEqual(
              await bars("#evidence"),
              ["fixed", "shared"].map((key) => {
                const [, n, miss] = table[k][key][pct];
                return [n - miss, Math.max(1, n)];
              }),
            );
          }
        }
      }
      for (const [id, group] of Object.entries(data.screen)) {
        await page.selectOption("#trial", id);
        assert.deepEqual(
          await bars("#screenGrid"),
          ["current_html", "fixed", "shared", "history_html"].map((key) =>
            group[key].slice(0, 2),
          ),
        );
      }
      const pending = page.waitForEvent("download");
      await page.locator("#download").press("Enter");
      const download = await pending;
      assert.equal(download.suggestedFilename(), name);
      const saved = await download.path();
      assert.deepEqual(fs.readFileSync(saved), archive);
      const demo = JSON.parse(
        execFileSync("python3", ["-I", "-B", saved, "demo"], config),
      );
      assert.equal(demo.shared.sent, false);
      assert.equal(demo.shared.may_display, false);
      assert.deepEqual(demo.shared.pending.BOOK, {
        origin: 3,
        through: 6,
        total: 98000,
      });
      assert.deepEqual(demo.fixed.unknown, ["BOOK"]);
      assert.deepEqual(errors, []);
    } finally {
      await app.close();
    }
  },
);
