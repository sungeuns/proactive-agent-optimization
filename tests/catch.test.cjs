"use strict";

const { test } = require("node:test");
const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const { pathToFileURL } = require("node:url");
const { createHash } = require("node:crypto");
const vm = require("node:vm");

const file = join(__dirname, "..", "docs", "catch.ko.html");
const pageSource = readFileSync(file, "utf8");
const engine = Object.create(null);
vm.runInNewContext(pageSource.match(/<script>([\s\S]*?)<\/script>/)[1], engine);
const score = (...args) => structuredClone(engine.score(...args));
const ledger = (prices) =>
  "hour,total\n" + prices.map((p, t) => t + "," + (p || "")).join("\n");
const modes = ["periodic", "history", "hourly", "instant", "repeat"];

test("the standalone browser calculator uses only its sealed inline source", () => {
  assert.match(pageSource, /connect-src 'none'/);
  assert.doesNotMatch(
    pageSource,
    /\b(?:eval|fetch|XMLHttpRequest|localStorage|sessionStorage|innerHTML)\b/,
  );
  for (const name of ["script", "style"]) {
    const blocks = [
      ...pageSource.matchAll(
        new RegExp("<" + name + ">([\\s\\S]*?)</" + name + ">", "g"),
      ),
    ];
    assert.equal(blocks.length, 1);
    const digest = createHash("sha256").update(blocks[0][1]).digest("base64");
    assert.ok(pageSource.includes(name + "-src 'sha256-" + digest + "'"));
  }
});

// Model complete episode intervals independently. A drop is sent again
// only if the next price remains below the *pre-drop* price. One time slot
// may carry two reductions, independent of which one qualifies on this device.
function reference(prices, cap, offline) {
  const online = (t) => !offline.includes(t);
  const low = (t) => prices[t] > 0 && prices[t] <= cap;
  const episodes = [],
    initial = new Set(),
    retries = new Set();
  for (let t = 2; t < prices.length; t++) {
    if (!prices[t] || prices[t] >= prices[t - 1]) continue;
    initial.add(t);
    if (prices[t + 1] && prices[t + 1] < prices[t - 1]) retries.add(t + 1);
    if (prices[t - 1] <= cap || !low(t)) continue;
    let stop = t + 1;
    while (low(stop)) stop++;
    episodes.push({ t, stop });
  }
  function timer(interval, window) {
    const result = { valid: [], unsupported: 0, sent: 0 };
    const successful = [];
    for (let t = 1; t < prices.length; t += interval) {
      result.sent++;
      if (online(t)) successful.push(t);
    }
    for (let n = 1; n < successful.length; n++) {
      const [previous, t] = successful.slice(n - 1, n + 1);
      if (!low(t)) continue;
      const episode = episodes.find(
        (e) => previous < e.t && e.t <= t && t < e.stop,
      );
      if (window) {
        const evidence = prices.slice(t - 2, t + 1);
        const first =
          evidence[0] > cap && evidence[1] > 0 && evidence[1] <= cap;
        if (first || evidence[1] > cap) {
          assert.ok(episode);
          result.valid.push(episode.t);
        }
      } else if (prices[previous] > cap) {
        if (episode) result.valid.push(episode.t);
        else result.unsupported++;
      }
    }
    return result;
  }
  const target = episodes.map((e) => e.t);
  return {
    target,
    periodic: timer(2, false),
    history: timer(2, true),
    hourly: timer(1, false),
    instant: {
      sent: initial.size,
      valid: target.filter(online),
      unsupported: 0,
    },
    repeat: {
      sent: new Set([...initial, ...retries]).size,
      valid: episodes
        .filter((e) => online(e.t) || (e.stop > e.t + 1 && online(e.t + 1)))
        .map((e) => e.t),
      unsupported: 0,
    },
  };
}

// Extend each drop forward at most two hours, then grade the first time
// the device is online against the full episode (which can last longer).
function recovery(prices, cap, offline) {
  const sent = new Set(),
    valid = [];
  let reachable = 0;
  for (let t = 2; t < prices.length; t++) {
    const before = prices[t - 1];
    if (!prices[t] || prices[t] >= before) continue;
    for (let now = t; now < prices.length && now <= t + 2; now++) {
      if (!prices[now] || prices[now] >= before) break;
      sent.add(now);
    }
    if (before <= cap || prices[t] > cap) continue;
    let first = t;
    while (
      first < prices.length &&
      prices[first] &&
      prices[first] <= cap &&
      offline.includes(first)
    )
      first++;
    if (prices[first] && prices[first] <= cap) {
      reachable++;
      if (first <= t + 2) valid.push(t);
    }
  }
  return { valid, sent: sent.size, reachable };
}

test("all 32,768 six-slot paths and outages including gaps, threshold and second decreases", () => {
  let count = 0;
  for (let path = 0; path < 4 ** 5; path++) {
    const prices = [
      10,
      ...Array.from(
        path.toString(4).padStart(5, "0"),
        (c) => [0, 9, 10, 11][c],
      ),
    ];
    for (let mask = 0; mask < 16; mask++) {
      const offline = [2, 3, 4, 5].filter((t) => mask & (1 << (t - 2)));
      for (const cap of [9, 10]) {
        const actual = score(prices, cap, offline),
          expected = reference(prices, cap, offline);
        assert.deepEqual(actual, expected);
        const piggyback = expected.target.filter(
          (t) =>
            !offline.includes(t) ||
            (prices[t + 1] > 0 &&
              prices[t + 1] < prices[t] &&
              !offline.includes(t + 1)),
        );
        assert.deepEqual(engine.bundled(prices, actual), piggyback);
        assert.deepEqual(
          structuredClone(engine.secondRepair(prices, cap, offline)),
          recovery(prices, cap, offline),
        );
        count++;
      }
    }
  }
  assert.equal(count, 32768);
});

test("a longer outage can exceed the second retry window, and a second cut can carry it for free", () => {
  const testRepair = (p, down) =>
    structuredClone(engine.secondRepair(p, 100, down));
  assert.deepEqual(testRepair([98, 104, 90, 95, 100, 101], [2, 3]), {
    valid: [2],
    sent: 3,
    reachable: 1,
  });
  assert.deepEqual(testRepair([98, 104, 90, 95, 100, 100], [2, 3, 4]), {
    valid: [],
    sent: 3,
    reachable: 1,
  });
  assert.deepEqual(testRepair([98, 104, 90, 0, 95, 95], [2, 3]), {
    valid: [],
    sent: 1,
    reachable: 0,
  });
  const merged = [95, 111, 100, 100, 99];
  const twice = testRepair(merged, [2, 3]);
  assert.deepEqual(twice, { valid: [2], sent: 3, reachable: 1 });
  assert.equal(twice.sent, score(merged, 100, [2, 3]).repeat.sent);
  assert.equal(testRepair(merged, []).sent, twice.sent);
});

test("one hour of recovery never revives an expired or pre-registration opportunity", () => {
  const p = [120, 100, 99, 111, 97, 96, 114, 85, 0, 115, 91, 109, 97];
  const down = [4, 7, 10, 12];
  const a = score(p, 100, down);
  assert.deepEqual(a.target, [4, 7, 10, 12]);
  assert.deepEqual(a.instant.valid, []);
  assert.deepEqual(a.repeat.valid, [4]);
  assert.equal(a.repeat.sent, a.instant.sent + 1);
  const b = score(p, 90, []);
  assert.equal(a.repeat.sent, b.repeat.sent);
  assert.equal(a.instant.sent, b.instant.sent);
  assert.deepEqual(a, reference(p, 100, down));
  const interrupted = score([105, 102, 0, 88], 100, [2]);
  assert.deepEqual(interrupted.target, []);
  assert.equal(interrupted.periodic.unsupported, 1);
  assert.equal(interrupted.hourly.unsupported, 1);
  assert.equal(interrupted.history.unsupported, 0);
  const emptyAtStart = score([111, 0, 102, 85], 100, []);
  assert.deepEqual(emptyAtStart.history.valid, [3]);
  assert.deepEqual(emptyAtStart.periodic.valid, []);
  const stale = score([111, 105, 90, 90, 88, 87], 100, [2, 3]);
  assert.deepEqual(stale.history.valid, []);
  assert.deepEqual(stale.repeat.valid, []);
  assert.deepEqual(stale.periodic.valid, [2]);
});

test("a single-item ledger requires consecutive slots, with an explicit blank for unknown totals", () => {
  const valid = ledger([11, 0, 12, 9]);
  const parse = (raw) => structuredClone(engine.parseLedger(raw));
  assert.deepEqual(
    parse("\uFEFF" + valid.replaceAll("\n", "\r\n") + "\r\n"),
    [11, 0, 12, 9],
  );
  const edge = Array.from({ length: 168 }, (_, t) =>
    t % 2 ? 999999999999 : 0,
  );
  assert.deepEqual(parse(ledger(edge)), edge);
  for (const bad of [
    valid.slice(1),
    valid + "\n\n",
    ledger([11, 12, 13]),
    ledger([...edge, 1]),
    "a".repeat(8193),
    ...[
      "2,0",
      "2,01",
      "2,5.2",
      "2,-1",
      "2, 2",
      "2,1e3",
      "2,1000000000000",
      "3,8",
      "02,5",
      "2,1,2",
      "2,=A1",
      "2,<svg>",
    ].map((row) => valid.replace("2,12", row)),
  ])
    assert.throws(() => parse(bad));
  const data = [11, 14, 0, 10];
  for (const cap of ["2", NaN, 1.5, -1, 1e12])
    assert.throws(() => score(data, cap, []));
  for (const cold of [[0], [1], [2.1], ["3"], [4], null])
    assert.throws(() => score(data, 10, cold));
  for (const price of [-1, "11", null, 3.14, 1e12])
    assert.throws(() => score([11, 14, price, 10], 10, []));
});

test(
  "offline seller interaction, time controls, recovery and invalid file handling",
  {
    skip: process.env.LANTERN_FEED_BROWSER !== "1",
    timeout: 60000,
  },
  async () => {
    const browser = await require("playwright").chromium.launch();
    try {
      const page = await browser.newPage({
        offline: true,
        locale: "ko-KR",
        serviceWorkers: "block",
      });
      page.setDefaultTimeout(4000);
      const issues = [];
      page.on("pageerror", (e) => issues.push(e.message));
      page.on("console", (m) => {
        if (m.type() === "error") issues.push(m.text());
      });
      page.on("request", (r) => {
        if (!r.url().startsWith("file:")) issues.push(r.url());
      });
      await page.goto(pathToFileURL(file).href);
      const $ = (id) => page.locator("#" + id);
      const demo = [
        112000, 108000, 99000, 99000, 105000, 103000, 89000, 110000, 97000,
        104000, 90000, 86000,
      ];
      async function check(prices, cap, offline) {
        assert.ok(await $("results").isVisible());
        assert.ok(await $("error").isHidden());
        const answer = reference(prices, cap, offline);
        assert.equal(
          await $("before").textContent(),
          String(answer.instant.valid.length),
        );
        assert.equal(
          await $("after").textContent(),
          String(answer.repeat.valid.length),
        );
        const extra = recovery(prices, cap, offline);
        assert.equal(
          await $("onceCount").textContent(),
          answer.repeat.valid.length + "건",
        );
        assert.equal(
          await $("twiceCount").textContent(),
          extra.valid.length + "건",
        );
        assert.equal(
          await $("onceSent").textContent(),
          "발행 " + answer.repeat.sent + "회",
        );
        assert.equal(
          await $("twiceSent").textContent(),
          "발행 " + extra.sent + "회",
        );
        assert.equal(
          await $("reachable").textContent(),
          extra.reachable + "건",
        );
        for (const mode of modes) {
          const row = answer[mode],
            size = answer.target.length;
          assert.deepEqual(await $(mode).locator("td").allTextContents(), [
            size ? row.valid.length + " / " + size : "0건",
            row.unsupported + "건",
            row.sent + "회",
          ]);
        }
        assert.ok(await $("slot-0").isDisabled());
        assert.ok(await $("slot-1").isDisabled());
      }
      async function layout(width) {
        await page.setViewportSize({ width, height: 830 });
        await page.evaluate(
          () =>
            new Promise((done) =>
              requestAnimationFrame(() => requestAnimationFrame(done)),
            ),
        );
        const snapshot = await page.evaluate(() => {
          const plot = document.getElementById("plot");
          const overflow =
            document.documentElement.scrollWidth - window.innerWidth;
          const invalid = [...document.querySelectorAll("svg#plot text")].some(
            (el) => {
              const box = el.getBBox();
              return (
                box.x < 0 ||
                box.x + box.width > plot.clientWidth ||
                box.y < 0 ||
                box.y + box.height > plot.clientHeight
              );
            },
          );
          return { overflow, invalid };
        });
        assert.deepEqual(
          snapshot,
          { overflow: 0, invalid: false },
          "viewport " + width,
        );
      }
      await check(demo, 100000, [2, 6, 10]);
      assert.match(
        await $("repairDecision").textContent(),
        /필요하지 않습니다/,
      );
      await $("paired").press("Space");
      await check(demo, 100000, [2, 3, 10, 11]);
      await $("cap").fill("105000");
      await check(demo, 105000, [2, 3, 10, 11]);
      assert.match(await $("repairDecision").textContent(), /1건을 더/);
      assert.equal(await $("paired").getAttribute("aria-pressed"), "true");
      await $("single").press("Enter");
      await check(demo, 105000, [2, 6, 10]);
      await $("cap").fill("100000");
      await check(demo, 100000, [2, 6, 10]);
      assert.equal(await $("rescued").textContent(), "2시간째, 10시간째");
      assert.match(await $("missed").textContent(), /6시간째.*한도 초과/);
      assert.match(await $("bundle").textContent(), /6회.*총 2건/);
      assert.match(await $("spread").textContent(), /0~2건/);
      for (const phase of [3, 4, 5, 2]) {
        await $("phase" + phase).click();
        await check(
          demo,
          100000,
          demo.flatMap((_, t) =>
            t >= phase && (t - phase) % 4 === 0 ? [t] : [],
          ),
        );
        assert.equal(
          await $("phase" + phase).getAttribute("aria-pressed"),
          "true",
        );
      }
      for (const width of [320, 375, 429, 550, 720, 768, 1020, 1021, 1280])
        await layout(width);
      await $("online").click();
      await check(demo, 100000, []);
      await $("slot-2").press("Space");
      assert.equal(
        await page.evaluate(() => document.activeElement.id),
        "slot-2",
      );
      await check(demo, 100000, [2]);
      await $("slot-3").press("Enter");
      await check(demo, 100000, [2, 3]);
      assert.match(await $("missed").textContent(), /연결 끊김 지속/);
      await $("quarter").click();
      await $("cap").fill("1");
      await check(demo, 1, [2, 6, 10]);
      for (const invalid of ["", "1e3", "0", "1000000000000"]) {
        await $("cap").fill(invalid);
        assert.ok(await $("error").isVisible());
        assert.ok(await $("results").isHidden());
      }
      await $("cap").fill("100");
      await page.locator("summary").click();
      await $("ledger").fill("hour,total\n");
      assert.ok(await $("results").isHidden());
      const extended = [98, 104, 90, 95, 100, 100];
      await $("ledger").fill(ledger(extended));
      await $("paired").click();
      await $("slot-4").click();
      await check(extended, 100, [2, 3, 4]);
      assert.match(
        await $("repairLimit").textContent(),
        /1건은 두 번째 재발행 뒤/,
      );
      await $("single").click();
      await $("ledger").fill(ledger([0, 101, 100, 99]));
      await check([0, 101, 100, 99], 100, [2]);
      assert.ok(await $("phase4").isDisabled());
      assert.ok(await $("phase5").isDisabled());
      assert.match(await $("bundle").textContent(), /총 1건/);
      const custom = [112, 109, 0, 94, 103, 109, 82];
      await $("ledger").fill(ledger(custom));
      await check(custom, 100, [2, 6]);
      assert.match(await $("missed").textContent(), /6시간째.*기록 끝/);
      const upload = (bytes) =>
        $("file").setInputFiles({
          name: "private.csv",
          mimeType: "text/csv",
          buffer: Buffer.from(bytes),
        });
      for (const invalid of [
        Buffer.from([255]),
        "x".repeat(8193),
        ledger([2, 3, 1, 4]).replace("3,4", "3,=A1"),
      ]) {
        await upload(invalid);
        await $("error").waitFor({ state: "visible" });
        await page.waitForFunction(
          () => !document.querySelector("#error").textContent.includes("읽고"),
        );
        assert.ok(await $("results").isHidden());
      }
      const long = Array.from({ length: 168 }, (_, t) =>
        t % 2 ? 999999999999 : 98,
      );
      await upload(ledger(long));
      await $("results").waitFor({ state: "visible" });
      await check(
        long,
        100,
        long.flatMap((_, t) => (t % 4 === 2 ? [t] : [])),
      );
      await layout(320);
      await $("next").click();
      assert.equal(await $("range").textContent(), "5~9시간째");
      await $("slot-6").click();
      assert.equal(await $("slot-6").getAttribute("aria-pressed"), "false");
      await $("prev").click();
      await layout(1280);
      await $("reset").click();
      await check(demo, 100000, [2, 6, 10]);
      assert.equal(await $("ledger").inputValue(), ledger(demo));
      assert.deepEqual(issues, []);
    } finally {
      await browser.close();
    }
  },
);
