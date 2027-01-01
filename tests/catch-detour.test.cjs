"use strict";
const { test } = require("node:test");
const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { createHash } = require("node:crypto");
const { execFileSync } = require("node:child_process");
const { pathToFileURL } = require("node:url");
const { join } = require("node:path");
const root = join(__dirname, ".."),
  path = join(root, "docs", "catch-detour.ko.html");
const html = readFileSync(path, "utf8");
const payload = JSON.parse(
  Buffer.from(html.match(/data-kit="([^"]+)"/)[1], "base64"),
);
const kit = Buffer.from(payload.kit, "base64");

test("the offline study is the audited one with the runnable kit", () => {
  assert.equal(createHash("sha256").update(kit).digest("hex"), payload.sha);
  assert.equal(kit.length, payload.bytes);
  const value = execFileSync(
    "python3",
    [
      "-B",
      "-c",
      "import json; from optional.catch_detour_portal import check; print(json.dumps(check()))",
    ],
    { cwd: root },
  );
  assert.deepEqual(JSON.parse(value), payload);
  assert.equal(payload.trials.length, 34);
  for (const wave of payload.trials.slice(28))
    assert(wave[3].every((row) => row[0] === 0));
});

test(
  "offline trial, real samples, exports and private budgets",
  { skip: process.env.LANTERN_FEED_BROWSER !== "1", timeout: 60000 },
  async () => {
    const browser = await require("playwright").chromium.launch();
    try {
      const page = await browser.newPage({
        offline: true,
        serviceWorkers: "block",
      });
      const errors = [];
      page.on("pageerror", (err) => errors.push(String(err)));
      page.on("console", (m) => {
        if (m.type() === "error") errors.push(m.text());
      });
      page.on("request", (r) => {
        if (!r.url().startsWith("file:")) errors.push(r.url());
      });
      await page.goto(pathToFileURL(path).href);
      await page.waitForSelector(".tick.focus", { timeout: 4000 });
      for (const width of [1280, 768, 480, 360, 320]) {
        await page.setViewportSize({ width, height: 865 });
        assert(
          await page.evaluate(
            () => document.documentElement.scrollWidth <= innerWidth,
          ),
          String(width),
        );
      }
      for (const [key, counts] of Object.entries({
        sleep: [0, 0, 0, 10, 10],
        seen: [0, 10, 10, 10, 10],
        normal: [4, 4, 4, 4, 4],
        both: [0, 0, 0, 0, 0],
        all: [4, 14, 14, 24, 24],
      })) {
        await page.locator("[data-key=" + key + "]").click();
        const items = await page
          .locator("#matrix .row")
          .evaluateAll((rows) =>
            rows.map((row) => row.querySelectorAll(".ok").length),
          );
        assert.deepEqual(items, counts);
      }
      await page.locator(".tick[data-arm='1'][data-wave='4']").click();
      assert.equal(await page.locator("#arm").inputValue(), "1");
      assert.equal(await page.locator("#wave").inputValue(), "4");
      assert.match(
        await page.locator("#observation").textContent(),
        /확인할 수 없/,
      );
      await page.locator("#arm").selectOption("4");
      assert.match(
        await page.locator("#observation").textContent(),
        /정확한 첫 화면/,
      );
      await page.locator("#wave").selectOption("27");
      assert.match(await page.locator("#observation").textContent(), /부족/);
      for (const h of ["6", "24", "72", "144"]) {
        await page.locator("#hours").selectOption(h);
        for (const l of ["equal", "below"]) {
          await page.locator("#level").selectOption(l);
          const values = await page.locator("#cards b").allTextContents();
          assert.deepEqual(
            values.map((n) => Number(n.replace(/\D/g, ""))),
            ["current", "two", "steps"].map(
              (k) => payload.history[h][l].hits[k],
            ),
          );
        }
      }
      const grab = async (id) => {
        const [d] = await Promise.all([
          page.waitForEvent("download", { timeout: 3000 }),
          page.locator("#" + id).click(),
        ]);
        return readFileSync(await d.path());
      };
      assert(kit.equals(await grab("zip")));
      const packet = await grab("public");
      assert.match(await page.locator("#result").textContent(), /11입니다/);
      await page.fill("#cap", "90000");
      assert.match(await page.locator("#result").textContent(), /13입니다/);
      assert(packet.equals(await grab("public")));
      const script = join(root, "tools", "offerwatch_catch_detour_steps.py");
      const run = (mode, data) =>
        JSON.parse(
          execFileSync("python3", ["-I", "-B", "-S", script, mode], {
            input: JSON.stringify(data),
          }),
        );
      assert.equal(
        run("review", ["StoreBOOK", 90000, 10, 14, JSON.parse(packet)])
          .review_at,
        13,
      );
      const samples = [
        [
          [1, 8],
          [2, 0],
          [3, 4],
        ],
        [
          [1, 12],
          [2, 10],
          [3, 10],
          [4, 1],
        ],
        [
          [1, 7],
          [2, 9],
          [3, 6],
        ],
        Array.from({ length: 1000 }, (_, i) => [i, 1000 - i]),
      ];
      for (const data of samples) {
        await page.fill("#prices", data.map((r) => r.join(",")).join("\n"));
        const file = await grab("public");
        assert.deepEqual(JSON.parse(file), run("publish", ["StoreBOOK", data]));
        assert(
          await page.evaluate(
            () => document.documentElement.scrollWidth <= innerWidth,
          ),
        );
      }
      for (const bad of [
        "",
        "1,1\n1,2",
        "2,1\n1,2",
        "3,4\n5,1e6",
        "1,1\n2,9007199254740993",
        "1,2\n2,3\n".repeat(501),
      ]) {
        await page.fill("#prices", bad);
        assert.equal(await page.textContent("#packet"), "");
        assert(await page.locator("#public").isDisabled());
      }
      assert.deepEqual(errors, []);
    } finally {
      await browser.close();
    }
  },
);
