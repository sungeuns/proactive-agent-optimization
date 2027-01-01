"use strict";
const { test } = require("node:test");
const assert = require("node:assert/strict");
const { createHash } = require("node:crypto");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const { pathToFileURL } = require("node:url");
const { execFileSync } = require("node:child_process");
const root = join(__dirname, "..");
const path = join(root, "docs", "catch-signal.ko.html");
const html = readFileSync(path, "utf8");
const payload = JSON.parse(
  Buffer.from(html.match(/data-kit="([a-zA-Z0-9+/=]+)"/)[1], "base64").toString(
    "utf8",
  ),
);
const group = (scope) => (scope === "ready" ? payload.staged : payload.initial);
const ids = (scope) => payload.orders[scope];
const num = (value) => value.toLocaleString("ko-KR");
const enabled = process.env.LANTERN_FEED_BROWSER === "1";

test("the offline material is byte-identical to the starter and executable", () => {
  assert.equal((html.match(/data-kit="/g) || []).length, 1);
  for (const tag of ["style", "script"]) {
    const [body] = Array.from(
      html.matchAll(new RegExp("<" + tag + ">([\\s\\S]+?)</" + tag + ">", "g")),
      (m) => m[1],
    );
    assert.ok(
      html.includes(
        tag +
          "-src 'sha256-" +
          createHash("sha256").update(body).digest("base64") +
          "'",
      ),
    );
  }
  for (const [key, call] of [
    ["zip", "signal_starter"],
    ["app", "signal_app"],
  ]) {
    const entry = payload.downloads[key];
    const expected = execFileSync(
      "python3",
      [
        "-B",
        "-S",
        "-c",
        "import sys; from optional import catch_kit as k; sys.stdout.buffer.write(k." +
          call +
          "())",
      ],
      { cwd: root },
    );
    assert.equal(entry.size, expected.length);
    assert.equal(
      entry.sha,
      createHash("sha256").update(expected).digest("hex"),
    );
    assert.ok(Buffer.from(entry.data, "base64").equals(expected));
  }
  assert.equal(
    createHash("sha256").update(payload.example).digest("hex"),
    "c99a6a6fea0dbb7a139d9841e91a7fa23208689b71810ec7a23a73a5f377a033",
  );
});
test("all 1,008 opportunities stay in their own trial including losses and outage", () => {
  let total = 0;
  for (const scope of ["solo", "ten", "ready"]) {
    const { groups, checks } = group(scope);
    const refs = ids(scope)
      .slice(0, 2)
      .map((id) => groups[id])
      .sort((a, b) => b.timely - a.timely || a.bytes - b.bytes);
    for (const [index, key] of ids(scope).entries()) {
      const data = groups[key];
      assert.equal(data.runs.length, 12);
      assert.ok(
        data.runs.every((row) => row.length === (scope === "solo" ? 1 : 10)),
      );
      const runs = data.runs.flat();
      total += runs.length;
      assert.equal(runs.length, data.opportunities);
      assert.equal(data.timely, runs.filter((item) => item.timely).length);
      assert.deepEqual(
        data.counts,
        data.runs.map((row) => row.filter((x) => x.timely).length),
      );
      for (const item of runs)
        if (item.timely) {
          assert.equal(item.sends, 1);
          assert.equal(item.runs, 1);
          assert.equal(item.wrong, 0);
          assert.ok(
            item.covered &&
              item.ms >= 3000 &&
              item.gap_ms <= 100 &&
              item.margin_ms > 0,
          );
          assert.ok(
            Number.isInteger(item.received) &&
              item.received >= 0 &&
              item.received <= item.first_ms,
          );
          assert.ok(item.first_ms + item.ms + item.margin_ms <= 5000);
          assert.ok(item.boundary >= 1 && item.boundary <= item.margin_ms);
        }
      if (index < 2) continue;
      const safe =
        data.timely >= refs[0].timely &&
        !data.wrong &&
        !data.unsafe &&
        !data.duplicates;
      const ref = checks[key];
      assert.equal(ref.ten, safe && refs[0].bytes >= 10 * data.bytes);
      assert.equal(ref.hundred, safe && refs[0].bytes >= 100 * data.bytes);
      if (scope === "ready") {
        const paired = group(scope).matched[key];
        const original = groups[ids(scope)[index - 2]];
        assert.equal(paired.best_bytes, original.bytes);
        assert.equal(paired.best_count, original.timely);
      }
      assert.equal(ref.cheapest, Math.min(...refs.map((r) => r.bytes)));
    }
  }
  assert.equal(total, 1008);
});
async function browserTest(action) {
  const browser = await require("playwright").chromium.launch();
  try {
    const page = await browser.newPage({
      offline: true,
      acceptDownloads: true,
      serviceWorkers: "block",
    });
    const errors = [];
    page.on("pageerror", (e) => errors.push(e.message));
    page.on("console", (m) => {
      if (m.type() === "error") errors.push(m.text());
    });
    page.on("request", (r) => {
      if (!/^(file|blob):/.test(r.url())) errors.push(r.url());
    });
    await page.goto(pathToFileURL(path).href);
    await action(page);
    assert.deepEqual(errors, []);
  } finally {
    await browser.close();
  }
}

test(
  "actual offline screen controls, timeline, all scopes, targets and downloads",
  { skip: !enabled },
  async () =>
    browserTest(async (page) => {
      const out = (id) => page.locator("#" + id).textContent();
      for (const width of [1280, 320]) {
        await page.setViewportSize({ width, height: 880 });
        for (const scope of ["solo", "ready", "ten"]) {
          await page.locator('[data-scope="' + scope + '"]').press("Enter");
          const order = ids(scope);
          const dataset = group(scope);
          for (const i of [0, 3, 7, 11]) {
            await page.locator("#waves button").nth(i).press("Space");
            for (const [j, key] of order.entries()) {
              const stats = dataset.groups[key];
              await page.locator("#modes button").nth(j).press("Enter");
              assert.equal(
                await out("success"),
                stats.timely + " / " + stats.opportunities + "건",
              );
              const target = dataset.checks[key];
              assert.equal(
                await page.locator("#matched").isVisible(),
                scope === "ready",
              );
              assert.equal(
                await out("target"),
                !target
                  ? "대조군"
                  : target.hundred
                    ? "100배 통과"
                    : target.ten
                      ? "10배 통과"
                      : "미달",
              );
              const index = scope === "solo" ? 0 : 9;
              await page.locator("#device").selectOption(String(index));
              const row = stats.runs[i][index];
              assert.equal(
                await page.locator(".rail").nth(j).locator(".ok").count(),
                stats.counts[i],
              );
              assert.equal(
                await page.locator(".rail").nth(j).locator(".focus").count(),
                1,
              );
              if (row.timely)
                assert.ok(
                  (await out("observed")).includes(num(row.first_ms) + "ms"),
                );
              assert.ok(
                await page.evaluate(
                  () => document.documentElement.scrollWidth <= innerWidth,
                ),
              );
            }
          }
        }
        await page.locator("#modes .rail").nth(2).locator("i").nth(6).click();
        assert.equal(await page.locator("#device").inputValue(), "6");
        assert.equal(await out("trackTitle"), "기본 구독 · 7번 기기");
        for (const ms of [0, 50, 100, 200, 400, 800, 1200, 1400]) {
          await page.locator("#delay").fill(String(ms));
          const text = await out("survival");
          const counts = [...text.matchAll(/(\d+)\/(\d+)건/g)].map((m) => [
            +m[1],
            +m[2],
          ]);
          assert.deepEqual(
            counts,
            ids("ten").map((k) => {
              const g = group("ten").groups[k];
              return [
                g.runs.flat().filter((r) => r.boundary > ms).length,
                g.opportunities,
              ];
            }),
          );
        }
        const range = page.locator("#width");
        await range.press("Home");
        for (const size of Object.keys(payload.spot)) {
          const h = payload.spot[size];
          assert.ok((await out("past")).includes(num(h.above_59) + "시간"));
          assert.ok(
            (await out("past")).includes(
              (h.cold_posts / h.stream_posts).toFixed(2) + "배",
            ),
          );
          await range.press("ArrowRight");
        }
      }
      for (const [key, entry] of Object.entries(payload.downloads)) {
        const [download] = await Promise.all([
          page.waitForEvent("download"),
          page.locator('[data-download="' + key + '"]').press("Enter"),
        ]);
        assert.equal(download.suggestedFilename(), entry.name);
        assert.match(download.url(), /^blob:/);
        assert.ok(
          readFileSync(await download.path()).equals(
            Buffer.from(entry.data, "base64"),
          ),
        );
      }
    }),
);

function sample(stamps) {
  let last = 0,
    source = "";
  for (const sec of stamps) {
    const t = 1700000000 + sec;
    source +=
      JSON.stringify([
        "OfferWatch-Pages-1",
        "Store",
        last,
        t,
        last ? [] : [[t, [["BOOK", 99000]]]],
      ]) + "\n";
    last = t;
  }
  return source;
}
test(
  "local price history accepts unchanged snapshots, one-hour boundaries, 59 vs 60 and no stale results",
  { skip: !enabled },
  async () =>
    browserTest(async (page) => {
      const send = async (data) => {
        await page.locator("#journal").setInputFiles({
          name: "input.jsonl",
          mimeType: "application/x-ndjson",
          buffer: Buffer.from(data),
        });
        await page.waitForFunction(
          () =>
            !document
              .getElementById("analysis")
              .textContent.includes("확인하고 있습니다"),
        );
        return page.locator("#analysis").textContent();
      };
      await page.locator("#sample").click();
      assert.match(await page.textContent("#analysis"), /후속 관측 2건/);
      for (const [stamps, n] of [
        [[0, 10, 3609], 2],
        [[0, 10, 3610], 1],
        [[0, 1, 10000, 10001, 10002], 3],
        ...[59, 60, 167].map((n) => [
          Array.from({ length: n + 1 }, (_, i) => i),
          n,
        ]),
      ]) {
        const message = await send(sample(stamps));
        assert.ok(message.includes("후속 관측 " + n + "건"), message);
        assert.ok(message.includes("조회 " + (61 + n) + "회"));
        assert.equal(message.includes("기준을 넘는 비용"), n > 59);
      }
      const raw = payload.example;
      const [a, b, c] = raw.trimEnd().split("\n");
      for (const input of [
        "",
        a + "\n",
        raw.trimEnd(),
        raw + "\n",
        "\ufeff" + raw,
        raw.replace("Store", "Other"),
        raw.replace("BOOK", "<img>"),
        raw.replace("WC-2", "ABC") + "!",
        raw.replace("PEN", "BOOK"),
        raw.replace("102000", "99000"),
        raw.replace("102000", "0"),
        raw.replace("99000", "null"),
        raw.replace("99000", "1.0"),
        raw.replace("99000", "NaN"),
        raw.replace('["BOOK",102000]', '["OTHER",null]'),
        a + "\n" + c + "\n",
        a + "\n" + b + "\n" + b + "\n",
        raw.replaceAll("1767225720", "9999999999"),
        sample(Array.from({ length: 169 }, (_, i) => i)),
        Buffer.from([0xfe, 0x00]),
      ]) {
        const message = await send(input);
        assert.match(message, /보류/);
        assert.ok(!message.includes("후속 관측"));
      }
      await page.locator("#clear").click();
      assert.equal(await page.locator("#journal").inputValue(), "");
      assert.match(await page.textContent("#analysis"), /준비하세요/);
      assert.deepEqual(
        await page.evaluate(() => [localStorage.length, sessionStorage.length]),
        [0, 0],
      );
    }),
);
