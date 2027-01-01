"use strict";

const { test } = require("node:test");
const assert = require("node:assert/strict");
const { readFileSync, mkdtempSync, rmSync } = require("node:fs");
const { join } = require("node:path");
const { pathToFileURL } = require("node:url");
const { createHash } = require("node:crypto");
const { tmpdir } = require("node:os");
const { execFileSync } = require("node:child_process");
const base = join(__dirname, "..");
const file = join(base, "docs", "catch-inbox.ko.html");
const body = readFileSync(file, "utf8");
const measured = JSON.parse(body.match(/const experiment = (\{[^\n]*\});/)[1]);
const payload = Buffer.from(
  body.match(/const kit = "([a-zA-Z0-9+/=]+)";/)[1],
  "base64",
);

test("inbox results and download are sealed with the executable", () => {
  const artifacts = [...body.matchAll(/<(style|script)>([\s\S]*?)<\/\1>/g)];
  assert.equal(artifacts.length, 2);
  for (const [, tag, content] of artifacts)
    assert.ok(
      body.includes(
        tag +
          "-src 'sha256-" +
          createHash("sha256").update(content).digest("base64") +
          "'",
      ),
    );
  assert.match(body, /connect-src 'none'/);
  assert.doesNotMatch(
    body,
    /\b(innerHTML|fetch|localStorage|sessionStorage|eval|WebSocket|XMLHttpRequest)\b/,
  );
  assert.equal(Object.keys(measured.cases).length, 15);
  assert.deepEqual(
    measured.tally.map((v) => v.timely),
    [5, 5, 8, 8, 8, 10, 7, 8],
  );
  assert.equal(measured.unwanted, 0);
  assert.deepEqual(measured.review.timely, [2, 2, 4, 4, 4, 4, 7, 7]);
  assert.equal(measured.review.eligible, 8);
  assert.equal(measured.review.unwanted, 0);
  assert.equal(Object.keys(measured.review.rows).length, 12);
  assert.equal(Object.keys(measured.requests).length, 8);
  assert.equal(measured.requests["2014-1-a"].calls.pending, 14452);
  assert.equal(measured.requests["2015-2-ab"].calls.every, 2153442);
  assert.deepEqual(
    measured.cards.map((r) => r.median),
    [400, 76, 73],
  );
  assert.deepEqual(measured.cards[2].counts[11], [7, 0]);
  assert.equal(
    createHash("sha256").update(payload).digest("hex"),
    measured.sha,
  );
  // The complete offline bundle can exceed Node's default 1 MiB pipe limit.
  const data = execFileSync(
    "python3",
    [
      "-B",
      "-c",
      "from optional.catch_kit import build; import sys; sys.stdout.buffer.write(build())",
    ],
    {
      cwd: base,
      stdio: ["ignore", "pipe", "pipe"],
      maxBuffer: payload.length + 65536,
      timeout: 30000,
    },
  );
  assert.deepEqual(data, payload);
});

test(
  "all measured cases, mobile controls, and downloaded kit in an offline browser",
  { skip: process.env.LANTERN_FEED_BROWSER !== "1", timeout: 55000 },
  async () => {
    const { chromium } = require("playwright");
    const browser = await chromium.launch();
    const place = mkdtempSync(join(tmpdir(), "offer-inbox-"));
    try {
      const page = await browser.newPage({
        offline: true,
        acceptDownloads: true,
        locale: "ko-KR",
        serviceWorkers: "block",
      });
      const errors = [];
      page.on("pageerror", (e) => errors.push(e.message));
      page.on("request", (r) => {
        if (!r.url().startsWith("file:")) errors.push(r.url());
      });
      page.on("console", (m) => {
        if (m.type() === "error") errors.push(m.text());
      });
      await page.goto(pathToFileURL(file).href);
      assert.equal(await page.inputValue("#case"), "crash_hidden");
      assert.equal(await page.locator("#case option").count(), 15);
      assert.equal(await page.locator("#all tr").count(), 8);
      assert.equal(await page.inputValue("#restart"), "hidden_crash");
      assert.equal(await page.locator("#restart option").count(), 12);
      assert.equal(await page.locator("#totals tr").count(), 4);
      assert.equal(await page.inputValue("#breakpoint"), "owner_before");
      assert.equal(await page.inputValue("#variant"), "2");
      assert.equal(await page.inputValue("#kind"), "3");
      for (const [v, run] of measured.cards.entries()) {
        await page.selectOption("#variant", String(v));
        for (let k = 0; k < 4; k++) {
          await page.selectOption("#kind", String(k));
          for (const [key, results] of Object.entries(run.rows)) {
            await page.selectOption("#breakpoint", key);
            const cells = await page.locator("#events td").allTextContents();
            const held = ["shipping", "late", "equal", "withdrawn"].includes(
              key,
            );
            assert.equal(cells.length, 9);
            for (let i = 0; i < 3; i++) {
              const [n, ms, peak] = results[k * 3 + i];
              const [ok, extra] = run.counts[k * 3 + i];
              const display =
                n > 1
                  ? peak === 2
                    ? "동시에 2장"
                    : "두 번 표시"
                  : n
                    ? ms >= 3000
                      ? "1장"
                      : "3초 미만"
                    : held
                      ? "표시 안 함"
                      : "놓침";
              assert.deepEqual(cells.slice(i * 3, i * 3 + 3), [
                display,
                ok + "/8",
                extra + "장",
              ]);
            }
          }
        }
      }
      assert.equal(await page.inputValue("#filter"), "affordable");
      for (const [key, r] of Object.entries(measured.requests)) {
        await page.selectOption("#week", key.slice(0, 4));
        await page.selectOption("#gap", key.slice(5));
        assert.equal(await page.locator("#checks tr").count(), 7);
        const avg = (n) =>
          (n / r.n).toLocaleString("ko-KR", {
            minimumFractionDigits: 2,
            maximumFractionDigits: 2,
          });
        for (const [filter, calls] of Object.entries(r.calls)) {
          if (filter === "pending") continue;
          await page.selectOption("#filter", filter);
          const savings = await page.locator("#savings").textContent();
          assert.equal(
            await page.locator("#checks .selected td").textContent(),
            avg(calls) + "회",
          );
          assert.equal(
            await page.locator("#checks .good td").textContent(),
            avg(r.calls.pending) + "회",
          );
          assert.ok(savings.includes(avg(calls - r.calls.pending) + "회"));
          assert.ok(
            savings.includes((calls / r.calls.pending).toFixed(2) + "배"),
          );
        }
      }
      for (const [key, v] of Object.entries(measured.review.rows)) {
        await page.selectOption("#restart", key);
        const labels = await page.locator("#seconds td").allTextContents();
        const expect = [0, 4, 1, 5, 2, 6, 3, 7].map((i) =>
          v.ms[i] === null
            ? v.eligible
              ? "놓침"
              : "표시 안 함"
            : (v.ms[i] / 1000).toFixed(3) + "초",
        );
        assert.deepEqual(labels, expect);
        assert.equal(
          await page.locator("#trail").textContent(),
          v.prices.map((t) => t.toLocaleString("ko-KR") + "원").join(" → "),
        );
        assert.ok((await page.locator("#why").textContent()).length > 10);
      }
      for (const [key, data] of Object.entries(measured.cases)) {
        await page.selectOption("#case", key);
        const actual = await page
          .locator("#out tr")
          .evaluateAll((rs) =>
            rs.map((r) => Array.from(r.cells, (c) => c.textContent)),
          );
        assert.equal(actual.length, 8);
        for (const [i, v] of data.outcomes.entries()) {
          const price = v.timely
            ? v.total.toLocaleString("ko-KR") + "원"
            : v.eligible
              ? "놓침"
              : "표시 안 함";
          const delay =
            v.latency === null ? "—" : (v.latency / 1000).toFixed(3) + "초";
          assert.deepEqual(actual[i].slice(1), [price, delay]);
        }
      }
      await page.locator("[data-case=short_a]").focus();
      await page.keyboard.press("Enter");
      assert.equal(await page.inputValue("#case"), "short_a");
      for (const width of [
        320, 360, 390, 440, 480, 650, 820, 920, 1200, 1440,
      ]) {
        await page.setViewportSize({ width, height: 860 });
        for (const key of [
          "crash_hidden",
          "short_a",
          "rebound_both",
          "shipping",
        ]) {
          await page.selectOption("#case", key);
          await page.selectOption(
            "#restart",
            {
              crash_hidden: "hidden_crash",
              short_a: "read_crash",
              rebound_both: "final_crash",
              shipping: "shipping",
            }[key],
          );
          const clipped = await page.evaluate(() =>
            Array.from(
              document.querySelectorAll(
                "body,main,section,code,p,th,td,select,button,li,div",
              ),
            )
              .filter((el) => el.scrollWidth > el.clientWidth + 1)
              .map((el) => el.id || el.tagName),
          );
          assert.deepEqual(clipped, [], width + " " + key);
        }
      }
      const download = page.waitForEvent("download", { timeout: 8000 });
      await page.click("#download");
      const item = await download;
      assert.equal(item.suggestedFilename(), "OfferWatch-Catch.zip");
      const dest = join(place, item.suggestedFilename());
      await item.saveAs(dest);
      assert.deepEqual(readFileSync(dest), payload);
      const status = JSON.parse(
        execFileSync("python3", ["-I", "-B", "-S", dest, "inbox", "demo"], {
          cwd: place,
          timeout: 8000,
        }),
      );
      assert.deepEqual(status.reviews, {
        html: "empty",
        json: "empty",
        run: "review",
      });
      assert.equal(status.sent, false);
      const sample = await page.locator(".install code").textContent();
      const prices = JSON.parse(sample.match(/'(\[\[.*\]\])'/)[1]);
      for (const [amount, shouldFind] of [
        [120000, true],
        [100000, false],
      ]) {
        prices[1][1].BOOK = amount;
        const local = JSON.parse(
          execFileSync(
            "python3",
            [
              "-I",
              "-B",
              "-S",
              dest,
              "inbox",
              "compare",
              "Store",
              "BOOK",
              "100000",
            ],
            { cwd: place, timeout: 8000, input: JSON.stringify(prices) },
          ),
        );
        assert.equal(local.sent, false);
        for (const [k, result] of Object.entries(local.forms)) {
          assert.equal(
            result.review.status,
            shouldFind && ["table", "run"].includes(k) ? "review" : "empty",
          );
          assert.equal(result.review.may_display, false);
        }
      }
      await page.locator("header a").click();
      assert.ok(await page.locator("#pathResult").isVisible());
      assert.deepEqual(errors, []);
    } finally {
      await browser.close();
      rmSync(place, { force: true, recursive: true });
    }
  },
);
