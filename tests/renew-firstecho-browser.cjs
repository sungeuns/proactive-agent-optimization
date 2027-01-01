"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const { pathToFileURL } = require("node:url");
const file = path.resolve(__dirname, "../docs/renew-firstecho.ko.html");
const html = fs.readFileSync(file, "utf8");
assert.match(
  html,
  /default-src 'none';.*connect-src 'none';.*form-action 'none'/,
);
assert.doesNotMatch(
  html,
  /\b(?:fetch|WebSocket|sendBeacon|XMLHttpRequest|localStorage|eval|innerHTML|outerHTML|indexedDB|sessionStorage|EventSource|Notification|document\.write)\b|<iframe|<img |https?:\/\//i,
);
const m = {};
vm.runInNewContext(
  html.match(/<script id="model">([\s\S]*?)<\/script>/)[1] +
    "\nthis.base=initial;this.scenarios=presets;",
  m,
  { timeout: 2000 },
);
new vm.Script(html.match(/<script>([\s\S]*?)<\/script>/)[1]);
const copy = (x) => JSON.parse(JSON.stringify(x));
const modes = ["hint", "private", "current", "signal"];
const defaults = m.simulate(m.base).outcomes;
assert.deepEqual(
  modes.map((k) => [
    defaults[k].reads,
    defaults[k].carts,
    defaults[k].shown?.t,
  ]),
  [
    [3, 1, 6],
    [0, 3, 6],
    [3, 1, 6],
    [0, 0, undefined],
  ],
);
assert.equal(m.simulate({ ...m.base, step: 3 }).outcomes.current.shown, null);
assert.equal(m.simulate({ ...m.base, step: 3 }).outcomes.hint.shown.t, 6);
const preset = (name) => m.simulate({ ...m.base, ...m.scenarios[name] });
assert.equal(preset("late").outcomes.hint.shown.index, 1);
assert.equal(preset("asleep").outcomes.hint.shown.t, 7);
assert.equal(preset("same").outcomes.hint.shown, null);
assert.equal(preset("stale").outcomes.signal.shown, null);
assert.equal(preset("stale").outcomes.hint.shown.t, 6);
for (const key of Object.keys(m.base)) {
  for (const bad of [null, "1", Infinity, -1, 2.5, 200000]) {
    assert.throws(() => m.simulate({ ...m.base, [key]: bad }));
  }
}
assert.throws(() => m.simulate({ ...m.base, unknown: true }));
for (const cancel of [0, 6, 7, 8, 12]) {
  for (let t = 0; t <= 12; t++)
    assert.equal(
      m.canAcknowledge(defaults.hint.shown, t, cancel),
      t >= 6 && t < 8 && t < cancel,
    );
}
function oracle(c) {
  // Full hourly history with no publisher data structures or internal states from the page.
  const price = [];
  for (let t = 0; t < 12; t++)
    price.push(
      t === 4 ? 100001 : t >= c.close && (!c.second || t < 9) ? 101500 : 100000,
    );
  const entries = price
    .map((v, t) => t)
    .filter(
      (t) => t < c.cancel && price[t - 1] > c.limit && price[t] <= c.limit,
    );
  const out = {};
  for (const mode of modes) {
    let checks = 0,
      reads = 0,
      signals = 0,
      failures = 0,
      display = -1,
      index = -1;
    for (let t = 1; t < c.cancel; t++) {
      if (t >= 4 && t < c.resume) continue;
      const notice = price[t] < price[t - 1] && (t !== 5 || !c.lost);
      const crossing = entries.includes(t);
      const qualifies =
        price[t] <= c.limit && Math.max(...price.slice(0, t)) > c.limit;
      const due = t === c.resume || t % c.step === 0;
      if (notice) signals++;
      if (!notice || !crossing) {
        if (!due || mode === "signal") continue;
        if (mode === "current") {
          reads++;
          const prior = price.slice(1, t).some((v, i) => {
            const u = i + 1;
            if (u >= 4 && u < c.resume) return false;
            const due = u % c.step === 0 || u === c.resume;
            const notice = v < price[u - 1] && (u !== 5 || !c.lost);
            return (due && v > c.limit) || (notice && price[u - 1] > c.limit);
          });
          if (!(prior && price[t] <= c.limit)) continue;
        }
        if (mode === "hint") {
          reads++;
          if (!qualifies) continue;
        }
      }
      checks++;
      if (!qualifies) continue;
      if (c.stale && !failures) {
        failures++;
        continue;
      }
      display = t;
      index = entries.filter((e) => e <= t).length - 1;
      break;
    }
    out[mode] = [checks, reads, signals, failures, display, index];
  }
  return { out, entries };
}
const panel = Object.fromEntries(
  modes.map((k) => [
    k,
    {
      reads: 0,
      carts: 0,
      hits: 0,
      first: 0,
      second: 0,
      extras: 0,
      failures: 0,
    },
  ]),
);
let eligible = 0,
  matches = 0,
  hWins = 0,
  currentWins = 0;
let cases = 0,
  success = 0,
  second = 0,
  blocked = 0;
for (let step = 1; step <= 6; step++)
  for (let close = 6; close <= 8; close++)
    for (const resume of [0, 6, 7, 8, 10, 12])
      for (const cancel of [0, 5, 6, 7, 9, 10, 12])
        for (const limit of [100000, 100001, 101500])
          for (let bits = 0; bits < 8; bits++) {
            const cfg = {
              step,
              close,
              resume,
              cancel,
              limit,
              lost: !!(bits & 1),
              second: !!(bits & 2),
              stale: !!(bits & 4),
            };
            const result = m.simulate(cfg),
              truth = oracle(cfg),
              { outcomes } = result;
            assert.deepEqual(
              copy(result.opportunities.map((x) => x.t)),
              truth.entries,
            );
            eligible += Number(Boolean(truth.entries.length));
            const h = outcomes.hint.shown?.t ?? 13,
              a = outcomes.current.shown?.t ?? 13;
            if (h === a) matches++;
            else if (h < a) hWins++;
            else currentWins++;
            for (const mode of modes) {
              const r = outcomes[mode],
                s = r.shown;
              assert.deepEqual(
                [
                  r.carts,
                  r.reads,
                  r.signals,
                  r.failed,
                  s?.t ?? -1,
                  s?.index ?? -1,
                ],
                truth.out[mode],
              );
              assert.equal(r.extra, r.carts - Number(Boolean(s)));
              const row = panel[mode];
              row.reads += r.reads;
              row.carts += r.carts;
              row.hits += Number(!!s);
              row.first += Number(s?.index === 0);
              row.second += Number(s?.index === 1);
              row.extras += r.extra;
              row.failures += r.failed;
              assert.equal(
                r.log.filter((e) => e.status === "shown").length,
                Number(Boolean(s)),
              );
              assert.equal(new Set(r.log.map((e) => e.t)).size, r.log.length);
              for (const e of r.log) {
                assert(e.t < cancel && (e.t < 4 || e.t >= resume));
                if (s) assert(e.t <= s.t);
              }
              if (s) {
                assert(s.t < s.end && s.end <= cancel && s.t >= s.began);
                assert.equal(s.total, 100000);
              }
            }
            assert(outcomes.hint.carts <= outcomes.private.carts);
            cases++;
            success += Number(Boolean(outcomes.hint.shown));
            second += Number(outcomes.hint.shown?.index === 1);
            blocked += outcomes.hint.failed;
          }
assert.equal(cases, 18144);
console.log(
  "Policy totals",
  JSON.stringify({ eligible, panel, matches, hWins, currentWins }),
);
console.log(
  "FirstEcho settings",
  JSON.stringify({
    cases,
    compared: cases * modes.length,
    success,
    second,
    blocked,
  }),
);
let paths = 0,
  ambiguous = 0;
function pathCheck(values, k) {
  const rows = values.map((total, i) => ({ seq: i + 1, total }));
  const hint = m.publish(rows, k);
  const all = rows
    .filter((x, i) => rows.slice(i + 1).every((y) => y.total < x.total))
    .map((x) => [x.seq, x.total]);
  assert.deepEqual(copy(hint.recent), all.slice(-k));
  const past = all.slice(0, -k);
  assert.deepEqual(
    copy(hint.ends),
    past.length < 3 ? past : [past[0], past.at(-1)],
  );
  for (const limit of [2, 3, 4]) {
    const old = rows[1],
      real = values.at(-1) <= limit && Math.max(...values.slice(1)) > limit;
    const actual = m.route(old, hint, limit);
    if (actual === "uncertain") ambiguous++;
    else assert.equal(actual === "cart", real);
    paths++;
  }
}
for (let n = 0; n < 15625; n++) {
  const values = Array.from(
    { length: 6 },
    (_, i) => 1 + (Math.floor(n / 5 ** i) % 5),
  );
  pathCheck(values, 1);
}
for (let size = 1; size <= 40; size++) {
  pathCheck(
    [101, 2, 100, ...Array.from({ length: size }, (_, i) => 90 - i), 2],
    16,
  );
}
assert(ambiguous > 0);
console.log("FirstEcho peak checks", JSON.stringify({ paths, ambiguous }));

if (!process.argv.includes("--data-only"))
  live().catch((error) => {
    console.error(error);
    process.exitCode = 1;
  });
async function live() {
  const { chromium } = require("playwright");
  const browser = await chromium.launch({ args: ["--disable-gpu"] });
  try {
    const context = await browser.newContext({
      offline: true,
      locale: "ko-KR",
      serviceWorkers: "block",
      timezoneId: "America/New_York",
    });
    const url = pathToFileURL(file).href,
      errors = [];
    context.on("request", (r) => {
      if (r.url() !== url) errors.push(r.url());
    });
    await context.route("**/*", (r) =>
      r.request().url() === url ? r.continue() : r.abort(),
    );
    const p = await context.newPage();
    p.on("pageerror", (e) => errors.push(e.message));
    p.on("console", (e) => {
      if (e.type() === "error") errors.push(e.text());
    });
    p.on("dialog", async (d) => {
      errors.push(d.message());
      await d.dismiss();
    });
    p.setDefaultTimeout(3800);
    await p.goto(url);
    let layouts = 0;
    for (const width of [
      320, 360, 390, 480, 660, 661, 768, 980, 981, 1140, 1440,
    ]) {
      await p.setViewportSize({ width, height: width < 700 ? 740 : 900 });
      for (const key of Object.keys(m.scenarios)) {
        await p.click('[data-key="' + key + '"]');
        const expected = preset(key).outcomes.hint.shown;
        const layout = await p.evaluate(() => {
          const elems = [
            ...document.querySelectorAll(
              "button,select,input,.score,.receipt,.meter,.copy,.tally,summary",
            ),
          ];
          const rect = (n) => n.getBoundingClientRect();
          const clipped = elems.filter(
            (n) =>
              rect(n).right > innerWidth + 0.1 ||
              rect(n).left < -0.1 ||
              n.scrollWidth > n.clientWidth + 2,
          );
          const small = elems.filter(
            (n) => n.matches("button,select,.toggle") && rect(n).height < 43,
          );
          return {
            wide: document.documentElement.scrollWidth > innerWidth,
            clipped: clipped.map((n) => n.id || n.className || n.tagName),
            small: small.map((n) => n.textContent.slice(0, 20)),
            hours: document.querySelectorAll("#timeline button").length,
            active: document.querySelector("nav [aria-pressed=true]").dataset
              .key,
            action: !document.querySelector("#ack").disabled,
          };
        });
        assert.deepEqual(
          layout,
          {
            wide: false,
            clipped: [],
            small: [],
            hours: 12,
            active: key,
            action: Boolean(expected),
          },
          JSON.stringify({ width, key, layout }),
        );
        layouts++;
      }
    }
    await p.setViewportSize({ width: 390, height: 820 });
    const value = (selector) => p.locator(selector).innerText();
    const active = () => p.locator("#ack").isEnabled();
    await p.click("#reset");
    assert.equal(await value("#counts"), "3회 → 1회");
    assert.match(await value("#scores .score:nth-child(3)"), /15시/);
    await p.click("[data-hour='5']");
    assert.match(await value("#action"), /유실/);
    assert(!(await active()));
    await p.click("[data-hour='6']");
    assert(await active());
    await p.click("#ack");
    assert.match(await value("#receiptStatus"), /확인 완료/);
    assert(!(await active()));
    await p.click("[data-hour='7']");
    assert(!(await active()));
    await p.click("[data-hour='8']");
    assert(!(await active()));
    await p.selectOption("#close", "6");
    assert.match(await value("#outcome"), /놓쳤/);
    assert.equal(await value("#receiptStatus"), "");
    await p.check("#second");
    assert.match(await value("#outcome"), /다음 할인/);
    assert.match(await value("#explain"), /놓쳤/);
    await p.selectOption("#cancel", "9");
    assert(!(await active()));
    await p.selectOption("#cancel", "0");
    assert.equal(await value("#counts"), "0회 → 0회");
    await p.click("#reset");
    await p.selectOption("#resume", "7");
    assert.match(await value("#outcome"), /16시/);
    await p.selectOption("#resume", "8");
    assert.match(await value("#outcome"), /놓쳤/);
    await p.selectOption("#resume", "0");
    await p.selectOption("#limit", "100001");
    assert.match(await value("#outcome"), /다시 알리지 않/);
    await p.click("#reset");
    await p.focus("#step");
    await p.keyboard.press("ArrowRight");
    assert.equal(await value("#stepValue"), "3시간마다");
    assert.match(await value("#scores .score:nth-child(3)"), /놓침/);
    assert.match(await value("#scores .score:first-child"), /15시/);
    assert.match(await value("#costs"), /관측하지 못한/);
    await p.uncheck("#lost");
    assert.match(await value("#outcome"), /14시/);
    await p.check("#stale");
    await p.click("[data-hour='5']");
    assert.match(await value("#action"), /불일치/);
    assert(!(await active()));
    await p.click("[data-hour='6']");
    assert(await active());
    await p.evaluate(() =>
      Object.defineProperty(document, "visibilityState", {
        value: "hidden",
        configurable: true,
      }),
    );
    await p.click("#ack");
    assert.equal(await value("#receiptStatus"), "");
    await p.evaluate(() => delete document.visibilityState);
    await p.focus("#ack");
    await p.keyboard.press("Enter");
    assert.match(await value("#receiptStatus"), /완료/);
    await p.locator("summary").last().click();
    assert.match(await value("#details"), /불일치/);
    await p.reload();
    assert.equal(await value("#counts"), "3회 → 1회");
    assert.equal(await value("#receiptStatus"), "");
    assert.deepEqual(errors, []);
    console.log(
      "Chromium",
      browser.version(),
      layouts,
      "layouts, expiry, withdrawal, wake, quote mismatch, keyboard, hidden and one simulated acknowledgment, no external requests.",
    );
  } finally {
    await browser.close();
  }
}
