"use strict";
const assert = require("node:assert/strict"),
  vm = require("node:vm"),
  fs = require("node:fs"),
  path = require("node:path");
const read = (file) =>
  fs.readFileSync(path.resolve(__dirname, "..", file), "utf8");
const html = read("docs/renew-firstreturn.ko.html");
const raw = JSON.parse(
  read("results/measured/catch-renew-firstreturn.json"),
).rows;
const rows = JSON.parse(
  html.match(
    /<script type="application\/json" id="source">([\s\S]*?)<\/script>/,
  )[1],
);
const keys = ["html", "json", "history", "packed", "markup", "steps"];
const groups = ["all", "fresh", "again"];
const init = raw.findIndex(
  (r) => r.shop === 1 && r.state === "again" && r.rank === 60 && r.lag === 40,
);
assert(init >= 0);
assert.match(html, /default-src 'none';.*connect-src 'none'/);
assert.doesNotMatch(
  html,
  /\b(?:localStorage|sessionStorage|fetch|WebSocket|XMLHttpRequest|sendBeacon|innerHTML|indexedDB)\b|https?:\/\//,
);
const model = {};
vm.runInNewContext(
  html.match(/<script id="model">([\s\S]*?)<\/script>/)[1],
  model,
);
new vm.Script(html.match(/<script>([\s\S]*?)<\/script>/)[1]);
const positive = (r) => ["fresh", "again"].includes(r.state);
const sizes = JSON.parse(read("results/catch-renew-firstreturn-size.json"))
  .samples.again;
const crash = JSON.parse(read("results/catch-renew-firstreturn-crash.json"));
const inbox = JSON.parse(
  read("results/measured/catch-renew-firstreturn-inbox.json"),
).rows;
const recovered = inbox.filter((r) =>
  ["commit", "buffer", "received"].includes(r.stage),
);
assert.deepEqual([sizes.entries, sizes.full, sizes.summary], [3, 97, 102]);
assert.deepEqual(
  [crash.trials, crash.missing, inbox.length, recovered.length],
  [16, 6, 16, 6],
);
for (const r of recovered) {
  assert.deepEqual(r.before, []);
  assert.equal(r.first.length, 1);
  assert.deepEqual(r.first, r.repeat);
  assert.deepEqual(r.reopened, r.first);
  assert.deepEqual(r.final, []);
}
const normalized = html.replace(/\s+/g, " ");
assert.match(normalized, /전체 배열은 97B, 요약 JSON은 102B/);
assert.match(
  normalized,
  /장애 시험 16회 중.*6회는 카드가 빠졌습니다.*6건을 모두 복구/,
);
const selected = (r, g) => positive(r) && (g === "all" || g === r.state);
const limits = new Set([1, 449, 450, 451]);
const shown = (r, k) => r.arms[k].ms;
const timed = (r, k, d) => shown(r, k) !== null && shown(r, k) < d;
const sts = (r, k, d) =>
  !positive(r)
    ? "excluded"
    : shown(r, k) === null
      ? "none"
      : timed(r, k, d)
        ? "hit"
        : "late";
assert.equal(raw.length, 34);
assert.equal(raw.filter(positive).length, 24);
for (const shop of [1, 2]) {
  const shopRows = raw.filter((r) => r.shop === shop);
  for (const rank of [1, 60, 101])
    for (const lag of [40, 120])
      for (const state of groups.slice(1))
        assert.equal(
          shopRows.filter(
            (r) => r.rank === rank && r.lag === lag && r.state === state,
          ).length,
          1,
        );
  for (const state of ["same", "lower", "fee", "stock", "off"])
    assert.equal(shopRows.filter((r) => r.state === state).length, 1);
}
const compact = raw.map(
  ({ shop, rank, lag, state, limit, arms, repeat, restart }) => {
    assert.equal(limit, 450);
    for (const k of keys) {
      const a = arms[k];
      assert.equal(
        a.pages,
        a.trace.filter((t) => !t[0].startsWith("cart/")).length,
      );
      assert.equal(
        a.bytes,
        a.trace.reduce((sum, t) => sum + t.at(-1), 0),
      );
      assert.notEqual(repeat[k].action.status, "card");
      if (state === "off") {
        assert.equal(a.trace.length, 0);
        assert.equal(repeat[k].trace.length, 0);
      }
      if (a.ms === null) {
        assert.notEqual(a.action.status, "card");
      } else {
        assert.equal(a.action.status, "card");
        assert.equal(a.display.shown - restart, a.ms);
        assert.match(a.display.text, /110,000원$/);
        assert(["again", "fresh"].includes(state));
        assert(Number.isSafeInteger(a.ms) && a.ms > 0);
        limits.add(a.ms);
        limits.add(a.ms + 1);
      }
    }
    return {
      shop,
      rank,
      lag,
      state,
      limit,
      arms: Object.fromEntries(
        keys.map((k) => {
          const { ms, bytes, pages } = arms[k];
          const priceBytes =
            bytes -
            arms[k].trace
              .filter((t) => t[0].startsWith("cart/"))
              .reduce((a, t) => a + t.at(-1), 0);
          return [k, { ms, bytes, pages, priceBytes }];
        }),
      ),
    };
  },
);
assert.deepEqual(rows, compact);
const pairs = keys.flatMap((a) =>
  keys.filter((b) => a !== b).map((b) => [a, b]),
);
function parts(g, a, b, d) {
  const rel = raw.flatMap((r, i) => (selected(r, g) ? [i] : []));
  const subset = (x, y) =>
    rel.filter((i) => timed(raw[i], a, d) === x && timed(raw[i], b, d) === y);
  return {
    both: subset(true, true),
    gain: subset(false, true),
    loss: subset(true, false),
    miss: subset(false, false),
  };
}
function totals(g, k, d) {
  const eligible = raw.filter((r) => selected(r, g));
  return {
    n: eligible.length,
    hits: eligible.filter((r) => timed(r, k, d)).length,
  };
}
const plain = (x) => JSON.parse(JSON.stringify(x));
for (const d of limits) {
  for (const r of rows)
    for (const k of keys) assert.equal(model.verdict(r, k, d), sts(r, k, d));
  for (const g of groups) {
    for (const k of keys)
      assert.deepEqual(plain(model.tally(rows, g, k, d)), totals(g, k, d));
    for (const [a, b] of pairs)
      assert.deepEqual(
        plain(model.paired(rows, g, a, b, d)),
        parts(g, a, b, d),
      );
  }
}
console.log(
  "FirstReturn verified",
  rows.length * keys.length,
  "restart records and repeats,",
  limits.size,
  "deadlines,",
  pairs.length * groups.length * limits.size,
  "paired comparisons.",
);
async function live() {
  const { chromium } = require("playwright");
  const browser = await chromium.launch({ args: ["--disable-gpu"] });
  try {
    const page = await browser.newPage({
      locale: "ko-KR",
      viewport: { width: 1240, height: 970 },
      serviceWorkers: "block",
    });
    const problems = [];
    page.on("request", (r) => problems.push(r.url()));
    page.on("pageerror", (e) => problems.push(e.message));
    page.setDefaultTimeout(3000);
    await page.setContent(html);
    const el = (id) => page.locator("#" + id),
      choose = (id, key) => el(id).selectOption(String(key)),
      click = (id) => el(id).click(),
      fmt = (n) => n.toLocaleString("ko-KR");
    async function inspect(i, d = 450, g = "all", a = "json", b = "steps") {
      const pair = parts(g, a, b, d);
      const r = raw[i];
      const found = await page.evaluate(() => {
        const id = (x) => document.getElementById(x),
          txt = (x) => id(x).textContent,
          val = (x) => id(x).value;
        return {
          scene: val("scene"),
          clock: txt("clock"),
          cut: val("cut"),
          local: val("replay"),
          before: val("before"),
          after: val("after"),
          group: document.querySelector('[data-state][aria-pressed="true"]')
            .dataset.state,
          plus: txt("plus"),
          minus: txt("minus"),
          gain: id("gain").disabled,
          loss: id("loss").disabled,
          price: txt("compare-text"),
          base: txt("price-bytes"),
          scores: Array.from(
            document.querySelectorAll("#scores progress"),
            (e) => [e.value, e.max],
          ),
          table: Array.from(document.querySelectorAll("#chart .line"), (e) => [
            e.dataset.arm,
            e.dataset.status,
            e.querySelector("time").textContent,
            e.querySelector(".cost").textContent,
            !!e.querySelector(".segment"),
          ]),
        };
      });
      const missed = (k) =>
        raw.filter((r) => selected(r, g) && r.arms[k].ms === null).length;
      const late = (k) =>
        raw.filter(
          (r) => selected(r, g) && r.arms[k].ms !== null && r.arms[k].ms >= d,
        ).length;
      assert.equal(
        await el("missNote").textContent(),
        "미표시 " +
          missed(a) +
          "건 → " +
          missed(b) +
          "건 · 지각 " +
          late(a) +
          "건 → " +
          late(b) +
          "건",
      );
      const base = (key) =>
        fmt(
          raw
            .filter((r) => selected(r, g))
            .flatMap((r) => r.arms[key].trace)
            .reduce(
              (sum, t) => sum + (t[0].startsWith("cart/") ? 0 : t.at(-1)),
              0,
            ),
        ) + "B";
      const bytes = (key) =>
        fmt(
          raw
            .filter((r) => selected(r, g))
            .reduce((s, r) => s + r.arms[key].bytes, 0),
        ) + "B";
      assert.deepEqual(found, {
        scene: String(i),
        clock: fmt(d) + "ms",
        cut: String(d),
        local: String(d),
        before: a,
        after: b,
        group: g,
        plus: pair.gain.length + "건",
        minus: pair.loss.length + "건",
        gain: !pair.gain.length,
        loss: !pair.loss.length,
        price: bytes(a) + " → " + bytes(b),
        base: base(a) + " → " + base(b),
        scores: keys.map((k) => {
          const { hits, n } = totals(g, k, d);
          return [hits, n];
        }),
        table: keys.map((k) => {
          const x = r.arms[k];
          return [
            k,
            sts(r, k, d),
            x.ms === null ? "—" : fmt(x.ms) + "ms",
            x.pages + "회 · " + fmt(x.bytes) + "B",
            x.ms !== null,
          ];
        }),
      });
    }
    await inspect(init);
    await click("more");
    await inspect(init, 451);
    await click("less");
    await inspect(init);
    await click("less");
    await inspect(init, 449);
    await click("restore");
    for (const [i, r] of raw.entries()) {
      await choose("scene", i);
      await inspect(i);
      const latest = Math.max(...keys.map((k) => r.arms[k].ms || 0));
      assert.equal(await el("edge").isDisabled(), latest === 0);
      assert.equal(await el("change").isDisabled(), !positive(r));
      if (latest) {
        await click("edge");
        await inspect(i, latest);
        await click("edgeNext");
        await inspect(i, latest + 1);
        await el("replay").press("ArrowLeft");
        await inspect(i, latest);
        await click("back");
      }
    }
    await click("reset");
    const counterpart = (i, s) =>
      raw.findIndex(
        (r) =>
          r.shop === raw[i].shop &&
          r.rank === raw[i].rank &&
          r.lag === raw[i].lag &&
          r.state === s,
      );
    await click("same");
    await inspect(raw.findIndex((r) => r.shop === 1 && r.state === "same"));
    await click("same");
    await inspect(init);
    await el("change").press("Enter");
    await inspect(counterpart(init, "fresh"));
    await page.locator('[data-state="again"]').click();
    await inspect(init, 450, "again");
    await page.locator('[data-state="fresh"]').click();
    await inspect(counterpart(init, "fresh"), 450, "fresh");
    await click("change");
    await inspect(init);
    for (const [a, b] of pairs) {
      await choose("before", a);
      await choose("after", b);
      await choose("scene", init);
      await inspect(init, 450, "all", a, b);
      for (const id of ["gain", "loss"]) {
        const indices = parts("all", a, b, 450)[id];
        if (!indices.length) continue;
        const current = Number(await el("scene").inputValue());
        await click(id);
        await inspect(
          indices.find((x) => x > current) ?? indices[0],
          450,
          "all",
          a,
          b,
        );
        assert.equal(
          await page.evaluate(() => document.activeElement.id),
          "scene",
        );
      }
    }
    await click("reset");
    await el("cut").press("Home");
    await inspect(init, 1);
    assert(await el("less").isDisabled());
    await el("cut").press("End");
    await inspect(init, Number(await el("cut").getAttribute("max")));
    assert(await el("more").isDisabled());
    const excluded = new Set();
    for (let n = 0; n < 10; n++) {
      await click("exclude");
      const k = Number(await el("scene").inputValue());
      assert(!positive(raw[k]));
      excluded.add(k);
    }
    assert.equal(excluded.size, 10);
    const widths = [
      280, 300, 310, 320, 340, 359, 360, 375, 389, 390, 391, 400, 430, 500, 539,
      540, 541, 650, 740, 800, 820, 849, 850, 851, 920, 1000, 1010, 1011, 1120,
      1280, 1440,
    ];
    for (const variant of ["init", "far", "off"]) {
      await click("reset");
      if (variant === "far") {
        await el("cut").press("End");
        await choose("before", "markup");
        await choose("after", "history");
      }
      if (variant === "off")
        await choose(
          "scene",
          raw.findIndex((r) => r.state === "off"),
        );
      for (const width of widths) {
        await page.setViewportSize({ width, height: 850 });
        const overflow = await page.evaluate(() =>
          Array.from(document.querySelectorAll("*:not(option)"))
            .filter((e) => e.clientWidth && e.scrollWidth > e.clientWidth + 1)
            .map((e) => [
              e.tagName,
              e.className,
              e.id,
              e.scrollWidth,
              e.clientWidth,
            ]),
        );
        assert.deepEqual(
          overflow,
          [],
          variant + " width=" + width + " " + JSON.stringify(overflow),
        );
      }
    }
    await page.locator("summary").press("Enter");
    assert.equal(await page.locator("details").evaluate((e) => e.open), true);
    assert.deepEqual(problems, []);
    console.log(
      "Offline Chromium verified",
      rows.length,
      "scenes,",
      pairs.length,
      "ordered pairs, keyboard, 3 states across",
      widths.length,
      "viewport widths.",
    );
  } finally {
    await browser.close();
  }
}
if (process.argv[2] !== "--data-only")
  live().catch((err) => {
    console.error(err);
    process.exitCode = 1;
  });
