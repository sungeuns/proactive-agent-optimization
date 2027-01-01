"use strict";
const test = require("node:test"),
  assert = require("node:assert/strict"),
  fs = require("node:fs"),
  path = require("node:path"),
  { pathToFileURL } = require("node:url");
const root = path.join(__dirname, "..");
const read = (file) => fs.readFileSync(path.join(root, file), "utf8");
const {
  decision,
  tally,
  summary,
  study,
  effort,
} = require("../docs/lantern-peak.js");
const { keys, trace, panel, drops, strong, wake } = JSON.parse(
  read("docs/lantern-peak-data.js").match(
    /^window\.peakRecords\s*=\s*(\{.*\});\s*$/s,
  )[1],
);
const {
  case: { reads },
} = JSON.parse(read("results/measured/lantern-peak-final.json"));
const states = reads.map(({ steps }) =>
  steps.map(({ truth }) => Number(truth[1].after.totals.total_price)),
);
const counts = {
  shown: [3, 3, 7, 14, 14],
  reachable: [3, 3, 7, 14, 14],
  duplicate: [0, 0, 0, 0, 7],
  cart: [3, 3, 7, 14, 21],
  gzip: [9039, 12309, 12635, 12630, 9039],
  full: [14043, 17313, 24311, 35982, 44066],
};
function history(html) {
  const match = html.match(/id="ow-history">([^<]+)<\/script>/);
  return match && JSON.parse(match[1]);
}

test("replay all published cart totals, including windows that closed before a visit", () => {
  assert.deepEqual(keys, ["plain", "current", "two", "peaks", "every"]);
  assert.equal(reads.length, 27);
  assert.deepEqual(
    trace.map((r) => r.states),
    states,
  );
  let rev = 0,
    last;
  for (const [i, { steps }] of reads.entries()) {
    const row = trace[i],
      starts = [];
    for (const [j, { publish }] of steps.entries()) {
      assert.equal(publish[1].revision, ++rev);
      const value = states[i][j];
      if (last > 100000 && value <= 100000) starts.push(rev);
      last = value;
    }
    const live = starts.length > 0 && last <= 100000;
    assert.equal(row.end, rev);
    assert.deepEqual(row.new, starts);
    assert.equal(row.live, live);
    assert.equal(row.missed, starts.length - Number(live));
  }
  assert.equal(rev, 82);
  assert.deepEqual(summary(trace), { entries: 19, reachable: 14, ended: 5 });
});

test("local decisions match every crossing at and around every observed price", () => {
  const caps = new Set(states.flat().flatMap((v) => [v - 1, v, v + 1]));
  for (const [i, prices] of states.entries()) {
    const current = prices.at(-1),
      prev = i ? states[i - 1].at(-1) : null;
    for (const cap of caps) {
      const got = decision(trace, i, cap);
      const reason = !i
        ? "baseline"
        : current > cap
          ? "outside"
          : prev > cap
            ? "entered"
            : prices.some((v) => v > cap)
              ? "returned"
              : "inside";
      assert.deepEqual(
        [got.prev, got.current, got.reason],
        [prev, current, reason],
      );
      if (reason === "returned") {
        const [rev, v] = got.witness;
        assert.ok(rev > trace[i - 1].end && rev < trace[i].end && v > cap);
        assert.equal(prices[rev - trace[i - 1].end - 1], v);
      } else assert.equal(got.witness, null);
    }
  }
  // Truncation can make an apparent continuation undecidable.
  const sample = structuredClone(trace.slice(5, 7));
  const lane = sample[1].lanes.peaks;
  lane.cut = 12;
  lane.prior = [];
  assert.equal(decision(sample, 1, 100000).reason, "unknown");
  lane.cut = sample[0].end;
  assert.equal(decision(sample, 1, 100000).reason, "inside");
});

test("each chart and detail card agrees with the captured page, cart and display frames", () => {
  for (const [i, { attempts, pages, epoch }] of reads.entries()) {
    const total = states[i].at(-1);
    for (const key of keys) {
      const lane = trace[i].lanes[key],
        {
          read: [, result],
          cart,
          screen,
        } = attempts[key];
      const { html } = pages[key === "every" ? "plain" : key][1],
        info = history(html);
      assert.equal(lane.html, Buffer.byteLength(html));
      assert.deepEqual(lane.prior, info?.prior ?? []);
      assert.equal(lane.cut, info?.cut ?? null);
      assert.equal(result.total, total);
      assert.equal(lane.status, result.status);
      assert.equal(lane.above, result.above);
      assert.equal(lane.cart, Number(result.check));
      assert.equal(lane.cart, Number(Boolean(cart)));
      assert.equal(
        lane.cart_gzip,
        cart ? cart[1].sizes.reduce((sum, [, , n]) => sum + n, 0) : 0,
      );
      assert.equal(lane.ok, Number(Boolean(screen)));
      assert.equal(lane.ok, lane.cart);
      assert.equal(lane.shown, Number(Boolean(screen) && trace[i].live));
      assert.equal(lane.duplicate, Number(Boolean(screen) && !trace[i].live));
      if (key === "peaks")
        assert.equal(lane.status, decision(trace, i, 100000).reason);
      if (!screen) continue;
      const { after } = cart[1];
      assert.equal(after.sku, "LOC01");
      assert.equal(Number(after.totals.total_price), total);
      const frames = screen[1];
      const first = frames.findIndex((f) => f[1] !== "blank"),
        last = frames.findLastIndex((f) => f[1] !== "blank");
      assert.ok(first >= 0 && last + 1 < frames.length);
      for (const [, label] of frames.slice(first, last + 1))
        assert.equal(label, "LOC01-" + total + "exact");
      assert.equal(lane.first, frames[first][2] - epoch);
      assert.equal(lane.visible, frames[last][0] - frames[first][2]);
      assert.equal(lane.cleared, frames[last + 1][2] - epoch);
      assert.equal(
        lane.gap,
        Math.max(...frames.slice(1).map((f, j) => f[2] - frames[j][0])),
      );
      assert.ok(lane.first >= 0 && lane.visible >= 500 && lane.cleared <= 5000);
    }
  }
  for (const [metric, expected] of Object.entries(counts))
    assert.deepEqual(
      keys.map((k) => tally(trace, k, metric)),
      expected,
    );
});

test("all historical controls use the complete 21-day cohorts", () => {
  const evidence = JSON.parse(read("results/lantern-peak-panel.json")).results;
  for (const interval of [1, 3, 7, 21])
    for (const cut of [0, 1, 5, 10]) {
      const expected = Object.values(evidence).map((year) => {
        const s = year["21"].schedules[interval][cut];
        return {
          tracks: s.tracks,
          open: s.open_at_visit,
          miss: s.merged,
          expired: s.expired,
          two: s.missed_by_history.total2,
          eight: s.missed_by_history.total8,
          peaks: s.missed_by_history.turn8,
        };
      });
      assert.deepEqual(study(panel, interval, cut), expected);
    }
});

test("every strict decrease and the closing audit use the original carts", () => {
  const raw = JSON.parse(read("results/measured/lantern-peak-drop.json")).case
    .reads;
  assert.deepEqual(
    raw.flatMap((row) => row.steps.map((s) => s.truth[1])),
    reads.flatMap((row) => row.steps.map((s) => s.truth[1])),
  );
  const totals = states.flat();
  const schedule = totals.flatMap((v, i) =>
    !i || i === totals.length - 1 || v < totals[i - 1] ? [i + 1] : [],
  );
  assert.equal(schedule.length, 47);
  assert.deepEqual(
    drops.map((r) => r.end),
    schedule,
  );
  assert.deepEqual(summary(drops), { entries: 19, reachable: 19, ended: 0 });
  assert.equal(strong, 13);
  for (const [i, rev] of schedule.entries()) {
    const row = raw[i],
      d = drops[i];
    const newWindow =
      rev > 1 && totals[rev - 1] <= 100000 && totals[rev - 2] > 100000;
    assert.equal(d.live, newWindow);
    for (const k of keys) {
      const lane = d.lanes[k],
        arm = row.attempts[k];
      assert.equal(lane.shown, Number(!!arm.screen && newWindow));
      assert.equal(lane.duplicate, Number(!!arm.screen && !newWindow));
      assert.equal(lane.cart, Number(!!arm.cart));
      if (arm.screen) assert.equal(arm.claim[1].matched_krw, totals[rev - 1]);
    }
  }
  assert.deepEqual(
    keys.map((k) => tally(drops, k, "shown")),
    [1, 1, 19, 19, 19],
  );
  assert.deepEqual(
    keys.map((k) => tally(drops, k, "duplicate")),
    [0, 0, 0, 0, 26],
  );
});
test("the loss comparison keeps all four phases, including lost and late events", () => {
  const doc = JSON.parse(read("results/lantern-peak-wake.json"));
  for (const [i, key] of ["1", "2"].entries()) {
    const { motion, phases } = doc.samples[key],
      items = Object.values(phases);
    const sum = (k) => items.reduce((n, x) => n + x[k], 0);
    for (const mode of ["full", "loss", "backup"]) {
      const out = effort(wake[i], mode),
        n = mode === "full" ? 1 : 4;
      const onTime =
        n === 1
          ? motion.entries
          : sum("crossed") +
            (mode === "backup" ? sum("recovered_at_start") : 0);
      const checks =
        n === 1
          ? motion.drops
          : sum(mode === "loss" ? "received" : "combined_checks");
      assert.deepEqual(out, {
        total: n * motion.entries,
        today: onTime,
        late: mode === "backup" ? sum("late") : 0,
        checks,
        ratio: (n * motion.daily) / checks,
      });
    }
  }
});
if (process.env.LANTERN_PEAK_BROWSER === "1")
  test("static and single-file pages work offline on desktop and mobile", async () => {
    const browser = await require("playwright").chromium.launch();
    try {
      for (const single of [true, false]) {
        const page = await browser.newPage({
          offline: true,
          hasTouch: true,
          serviceWorkers: "block",
          locale: "ko-KR",
        });
        const errors = [],
          requests = [];
        page.on("pageerror", (e) => errors.push(e.message));
        page.on("console", (e) => {
          if (e.type() === "error") errors.push(e.text());
        });
        page.on("request", (r) => requests.push(r.url()));
        const file = pathToFileURL(
          path.join(
            root,
            single
              ? "artifacts/OfferWatch-Peak.ko.html"
              : "docs/lantern-peak.ko.html",
          ),
        ).href;
        await page.goto(file);
        const buttons = page.locator("#strip button");
        assert.equal(await buttons.count(), 27);
        assert.equal(await page.locator("#strip .offer").count(), 3);
        assert.equal(await page.locator("#strip .repeat").count(), 11);
        assert.equal(
          await page.locator("#return").getAttribute("aria-pressed"),
          "true",
        );
        for (const width of [1120, 375, 320]) {
          await page.setViewportSize({ width, height: 990 });
          const press = (locator) =>
            width >= 1000 ? locator.click() : locator.tap();
          const fits = async () =>
            assert.ok(
              await page.evaluate(
                () => document.documentElement.scrollWidth <= innerWidth,
              ),
              file + " at " + width,
            );
          const example = async () =>
            JSON.parse(await page.textContent("#example"));
          await press(page.locator("#return"));
          await page.selectOption("#metric", "shown");
          await page.selectOption("#cut", "5");
          await page.selectOption("#interval", "7");
          await page.evaluate(() => scrollTo(0, 0));
          assert.match(await page.textContent("#why"), /1원 넘었습니다/);
          assert.equal(
            await page.textContent("#path .kept strong"),
            "100,001원",
          );
          assert.match(await page.textContent("#status"), /19건.*14건.*5건/);
          await fits();
          if (single && process.env.PEAK_CAPTURE === "1")
            await page.screenshot({
              path: "/tmp/peak168-" + width + ".png",
              fullPage: true,
            });
          const more = page.locator("summary").first();
          await press(more);
          const published = history(reads[6].pages.peaks[1].html);
          assert.deepEqual(await example(), published);
          const cards = await page.textContent("#detail");
          for (const [budget, note] of [
            ["100001", /이어졌습니다/],
            ["97000", /예산 밖/],
            ["98000", /새로 한도/],
          ]) {
            await page.selectOption("#budget", budget);
            assert.match(await page.textContent("#cast"), note);
            assert.match(await page.textContent("#scope"), /10만 원으로 고정/);
            assert.deepEqual(await example(), published);
            assert.equal(await page.textContent("#detail"), cards);
            await fits();
          }
          await press(page.locator("#reset"));
          assert.equal(await page.inputValue("#budget"), "100000");
          await press(more);
          await press(page.locator("#stay"));
          assert.match(await page.textContent("#cast"), /이어졌습니다/);
          assert.match(await page.textContent("#detail .lost"), /중복 표시/);
          await press(page.locator("#ended"));
          assert.match(await page.textContent("#why"), /끝났습니다/);
          assert.match(await page.textContent("#visit"), /1건/);
          for (const [metric, expected] of Object.entries(counts)) {
            await page.selectOption("#metric", metric);
            const values = await page
              .locator("#chart .bar strong")
              .allTextContents();
            assert.deepEqual(
              values.map((x) => parseInt(x.replaceAll(",", ""), 10)),
              expected,
            );
            if (metric === "shown" || metric === "reachable")
              for (const x of values)
                assert.ok(x.endsWith(metric === "shown" ? "/ 19" : "/ 14"));
            await fits();
          }
          await page.selectOption("#schedule", "drops");
          assert.match(await page.textContent("#condition"), /13건/);
          for (const metric of Object.keys(counts)) {
            await page.selectOption("#metric", metric);
            const vals = await page
              .locator("#chart .bar strong")
              .allTextContents();
            assert.deepEqual(
              vals.map((v) => parseInt(v.replaceAll(",", ""), 10)),
              keys.map((k) => tally(drops, k, metric)),
            );
            await fits();
          }
          await page.selectOption("#schedule", "periodic");
          for (const mode of ["loss", "backup", "full"]) {
            await page.selectOption("#delivery", mode);
            const strings = await page
              .locator("#wake .story")
              .allTextContents();
            for (const [j, str] of strings.entries()) {
              const { ratio, today, late, total } = effort(wake[j], mode);
              assert.ok(str.includes(ratio.toFixed(2) + "분의 1"));
              assert.ok(
                str
                  .replaceAll(",", "")
                  .includes(today + late + " / " + total + "건"),
              );
            }
            assert.equal(strings.length, 2);
            await fits();
          }
          for (const i of [0, 1, 6, 16, 24, 26]) {
            await press(buttons.nth(i));
            assert.equal(
              await buttons.nth(i).getAttribute("aria-pressed"),
              "true",
            );
            assert.equal(
              await page.locator("#strip [aria-pressed=true]").count(),
              1,
            );
            assert.deepEqual(
              await example(),
              history(reads[i].pages.peaks[1].html),
            );
            const values = await page
              .locator("#detail .card span")
              .allTextContents();
            assert.deepEqual(
              values,
              keys.map((k) => {
                const lane = trace[i].lanes[k];
                return lane.duplicate
                  ? "중복 표시"
                  : lane.shown
                    ? lane.first.toLocaleString("ko-KR") + "ms 후 표시"
                    : trace[i].live
                      ? "놓침"
                      : "표시 없음";
              }),
            );
            if (i === 24) assert.match(await page.textContent("#visit"), /2건/);
            await fits();
          }
          for (const [interval, cut] of [
            [7, 5],
            [1, 5],
            [3, 10],
            [21, 0],
          ]) {
            await page.selectOption("#interval", String(interval));
            await page.selectOption("#cut", String(cut));
            const stories = page.locator("#estimate .story");
            assert.equal(await stories.count(), 2);
            for (const [j, row] of study(panel, interval, cut).entries()) {
              const text = await stories.nth(j).textContent();
              assert.deepEqual(
                text.replaceAll(",", "").match(/\d+/g).map(Number),
                [
                  2014 + j,
                  row.tracks,
                  row.open,
                  row.miss,
                  row.expired,
                  2,
                  row.two,
                  8,
                  row.eight,
                  8,
                  row.peaks,
                ],
              );
            }
            if (interval === 1)
              assert.match(
                await page.textContent("#advice"),
                /늘지 않았습니다/,
              );
            await fits();
          }
        }
        assert.deepEqual(errors, []);
        assert.deepEqual(
          requests.sort(),
          (single
            ? [file]
            : [
                file,
                file.replace(".ko.html", ".js"),
                file.replace(".ko.html", "-data.js"),
              ]
          ).sort(),
        );
        await page.close();
      }
    } finally {
      await browser.close();
    }
  });
