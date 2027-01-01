"use strict";
const assert = require("node:assert/strict"),
  fs = require("node:fs"),
  path = require("node:path"),
  crypto = require("node:crypto"),
  vm = require("node:vm");
const root = path.resolve(__dirname, "..");
const html = fs.readFileSync(
  path.join(root, "docs/renew-dropwave.ko.html"),
  "utf8",
);
const raw = fs.readFileSync(
  path.join(root, "results/measured/catch-renew-dropwave.json"),
);
const measured = JSON.parse(raw);
const data = JSON.parse(
  html.match(
    /<script type="application\/json" id="dataset">([\s\S]*?)<\/script>/,
  )[1],
);
assert.equal(data.sha, crypto.createHash("sha256").update(raw).digest("hex"));
assert.match(html, /default-src 'none';.*connect-src 'none'/);
assert.doesNotMatch(
  html,
  /\b(?:localStorage|sessionStorage|WebSocket|fetch|sendBeacon|XMLHttpRequest|innerHTML)\b/,
);
const context = { window: {} };
vm.runInNewContext(
  html.match(/<script id="model">([\s\S]*?)<\/script>/)[1],
  context,
);
new vm.Script(html.match(/<script>([\s\S]*?)<\/script>/)[1]);
const { modes, names, materialize, compare } = context.window.wave;
const order = ["own", "merge", "keep100", "keep1000", "attach"];
assert.deepEqual([...modes], order);
const plans = [
  [95000, 250, 100],
  [95000, 500, 100],
  [95000, 1200, 100],
  [107000, 500, 52],
  [114000, 500, 24],
  [119000, 500, 4],
  [119500, 500, 0],
  [95000, 1500, 100],
];
const shops = measured.boot.length;
assert.ok(shops === 1 || shops === 2);
const runs = measured.runs;
assert.equal(runs.length, 5 * 8 * shops);
assert.equal(data.runs.length, runs.length);
const all = [];
const terms = "Lab/OW-D/1/KRW/guest-virtual-no-extras";
for (const [i, r] of runs.entries()) {
  const record = data.runs[i];
  const [price, ms, eligible] = plans[r.case - 1];
  assert.equal(r.rev, i + 1);
  assert.equal(r.shop, 1 + Math.floor(i / 40));
  assert.equal(r.connections, 100);
  assert.equal(r.readers.length, 100);
  assert.equal(new Set(r.readers.map((a) => a.connection)).size, 100);
  assert.equal(r.price, price);
  assert.equal(r.duration, ms);
  assert.equal(r.until - r.open, ms);
  assert.ok(r.saved.html.includes(price.toLocaleString("ko-KR")));
  const stats = {
    carts: r.quotes.length,
    bytes: 0,
    requests: r.charges.length,
    audience: eligible,
    ok: 0,
    late: 0,
    high: 0,
  };
  const quotes = new Map(),
    charges = new Map(r.charges.map((v) => [v.connection, v]));
  assert.equal(charges.size, r.charges.length);
  assert.equal(
    r.charges.length,
    r.readers.filter((a) => a.asked !== null).length,
  );
  const view = materialize(record);
  for (const [j, q] of r.quotes.entries()) {
    assert.equal(q.id, j + 1);
    assert.equal(q.amount, r.price);
    assert.equal(q.terms, terms);
    assert.equal(q.rev, r.rev);
    assert.ok(
      q.asked >= r.open &&
        q.start <= q.begin &&
        q.begin <= q.end &&
        q.end <= q.returned,
    );
    quotes.set(q.id, q);
  }
  if (r.mode === "attach") assert.ok(r.quotes[0].returned <= r.sent);
  for (const [j, a] of r.readers.entries()) {
    assert.equal(a.id, j);
    assert.equal(a.cap, 95000 + (j % 25) * 1000);
    assert.equal(
      a.wait,
      Math.floor(
        (((j * 37 + r.case * 11) % 100) * (r.case === 8 ? 1300 : 300)) / 99,
      ),
    );
    assert.ok(
      r.open <= r.sent &&
        r.sent <= a.received &&
        a.received <= a.woke &&
        a.woke <= a.done,
    );
    const q = quotes.get(a.quote);
    const over = price > a.cap;
    const due = a.done >= r.until;
    const ask =
      !over &&
      a.woke < r.until &&
      (r.mode !== "attach" || a.woke - r.quotes[0].end >= 1000);
    assert.equal(a.asked !== null, ask);
    assert.equal(charges.has(a.connection), ask);
    if (ask) {
      assert.equal(charges.get(a.connection).quote, a.quote);
      assert.ok(a.woke <= a.asked && a.asked <= a.done);
    }
    if (q) assert.ok(q.returned <= a.done);
    const decision = over
      ? "high"
      : due
        ? "late"
        : !q || q.amount !== price
          ? "changed"
          : q.end > a.done || q.end < r.open || a.done - q.end >= 1000
            ? "expired"
            : "ok";
    assert.equal(a.status, decision);
    assert.equal(view[j].valid, decision === "ok");
    assert.equal(view[j].age, q ? a.done - q.end : null);
    assert.ok(a.tx > 0 && a.rx > 0);
    stats.bytes += a.tx + a.rx;
    if (decision in stats) stats[decision]++;
  }
  assert.equal(100 - stats.high, eligible);
  assert.deepEqual(record, {
    shop: r.shop,
    scenario: r.case,
    mode: r.mode,
    rev: r.rev,
    price,
    duration: ms,
    bytes: stats.bytes,
    quotes: r.quotes.map((q) => [q.id, q.end - r.open, q.amount]),
    readers: r.readers.map((a) => [
      a.id,
      a.cap,
      a.wait,
      a.received - r.open,
      a.asked === null ? null : a.asked - r.open,
      a.quote,
      a.done - r.open,
      a.status,
      a.woke - r.open,
    ]),
  });
  all.push({ r, record, stats });
}
function validate(group) {
  const result = compare(group.map((g) => g.record));
  const rows = order.map((k) => {
    const subset = group.filter((g) => g.r.mode === k);
    assert.equal(subset.length, group.length / 5);
    const row = Object.fromEntries(
      Object.keys(subset[0].stats).map((name) => [
        name,
        subset.reduce((n, g) => n + g.stats[name], 0),
      ]),
    );
    assert.deepEqual({ ...result[k] }, row);
    return row;
  });
  return rows;
}
const aggregate = validate(all);
assert.equal(aggregate[0].audience, 480 * shops);
const sets = Array.from({ length: 8 * shops }, (_, i) => {
  const group = all.filter(
    (g) => g.r.shop === Math.floor(i / 8) + 1 && g.r.case === (i % 8) + 1,
  );
  assert.equal(group.length, 5);
  return { group, rows: validate(group) };
});
for (const { group, rows } of sets) {
  if (group[0].r.case === 7) {
    assert.deepEqual(
      rows.map((t) => t.carts),
      [0, 0, 0, 0, 1],
    );
    assert.deepEqual(
      rows.map((t) => t.requests),
      [0, 0, 0, 0, 0],
    );
  }
  if (group[0].r.case === 8) assert.ok(rows[4].requests > 0);
}
// Hold the recorded status fixed. Current amount, inclusive age and end must still be checked.
const sample = structuredClone(
  data.runs.find((r) => r.mode === "attach" && r.scenario === 8),
);
const original = sample.readers.find((a) => a[7] === "ok" && a[5] === 1);
const idx = original[0],
  q = sample.quotes[0];
for (const [age, ok] of [
  [-1, false],
  [999, true],
  [1000, false],
]) {
  original[6] = q[1] + age;
  assert.equal(materialize(sample)[idx].valid, ok);
}
original[6] = q[1] + 900;
sample.duration = original[6];
assert.equal(materialize(sample)[idx].valid, false);
sample.duration++;
assert.equal(materialize(sample)[idx].valid, true);
q[2]++;
assert.equal(materialize(sample)[idx].valid, false);
console.log(
  "DropWave verified",
  runs.length,
  "runs,",
  runs.length * 100,
  "receipts",
);
// Separate HTTP/2 study. A late-arriving second line is a delivery, even if
// local budget or a previous request had already determined the outcome.
const h2raw = fs.readFileSync(
  path.join(root, "results/measured/catch-renew-dropwave-stream.json"),
);
const h2 = JSON.parse(h2raw);
const summary = JSON.parse(
  html.match(
    /<script type="application\/json" id="h2data">([\s\S]*?)<\/script>/,
  )[1],
);
const h2modes = ["keep1000", "attach", "wave"];
assert.equal(
  summary.sha,
  crypto.createHash("sha256").update(h2raw).digest("hex"),
);
assert.equal(h2.runs.length, 48);
const checks = h2.runs.map((r, i) => {
  const [price, duration, audience] = plans[r.case - 1];
  assert.equal(r.shop, 1 + Math.floor(i / 24));
  assert.equal(r.rev, i + 1);
  assert.equal(r.price, price);
  assert.equal(r.duration, duration);
  assert.equal(r.until, r.open + duration);
  assert.equal(r.connections, 100);
  assert.equal(r.readers.length, 100);
  assert.equal(new Set(r.readers.map((v) => v.connection)).size, 100);
  const charges = new Map(r.charges.map((c) => [c.connection, c]));
  assert.equal(charges.size, r.charges.length);
  for (const [idx, q] of r.quotes.entries()) {
    assert.equal(q.id, idx + 1);
    assert.equal(q.rev, r.rev);
    assert.equal(q.amount, price);
    assert.equal(q.terms, terms);
    assert.ok(
      r.open <= q.asked &&
        q.asked <= q.start &&
        q.start <= q.begin &&
        q.begin <= q.end &&
        q.end <= q.returned,
    );
  }
  if (r.mode === "attach") assert.ok(r.quotes[0].returned <= r.sent);
  if (r.mode === "wave" && audience > 0)
    assert.ok(r.issued >= r.quotes[0].end && r.issued < r.until);
  else assert.equal(r.issued, null);
  let bytes = 0,
    ok = 0,
    requests = 0,
    push = 0,
    participants = 0;
  for (const [j, v] of r.readers.entries()) {
    assert.equal(v.id, j);
    assert.equal(v.cap, 95000 + (j % 25) * 1000);
    assert.equal(
      v.wait,
      Math.floor(
        (((j * 37 + r.case * 11) % 100) * (r.case === 8 ? 1300 : 300)) / 99,
      ),
    );
    assert.ok(
      v.received >= r.sent &&
        v.received <= v.woke &&
        v.woke <= v.done &&
        v.finished >= v.done,
    );
    assert.ok(v.rx > 0 && v.tx > 0);
    bytes += v.rx + v.tx;
    assert.equal(v.pushAt !== null, r.issued !== null);
    if (v.pushAt !== null) {
      assert.ok(
        v.pushAt >= r.issued &&
          v.pushAt >= v.received &&
          v.pushAt <= v.finished,
      );
      push++;
    }
    const eligible = v.cap >= price;
    if (eligible) participants++;
    const q = v.quote === null ? null : r.quotes[v.quote - 1];
    assert.equal(charges.has(v.connection), v.asked !== null);
    if (v.asked !== null) {
      assert.ok(eligible && v.woke < r.until);
      assert.equal(charges.get(v.connection).quote, v.quote);
      requests++;
    } else if (eligible && v.woke < r.until) {
      assert.ok(
        r.mode === "attach" || (v.pushAt !== null && v.pushAt <= v.woke),
      );
      assert.ok(q && q.id === 1 && v.woke - q.end < 1000);
    }
    const status = !eligible
      ? "high"
      : v.done >= r.until
        ? "late"
        : !q || q.amount !== price
          ? "changed"
          : q.end > v.done || q.end < r.open || v.done - q.end >= 1000
            ? "expired"
            : "ok";
    assert.equal(status, v.status);
    if (status === "ok") ok++;
  }
  assert.equal(participants, audience);
  return {
    shop: r.shop,
    scenario: r.case,
    mode: r.mode,
    carts: r.quotes.length,
    requests,
    audience,
    ok,
    push,
    bytes,
  };
});
assert.deepEqual(summary.runs, checks);
const selections = [0, 2, 6, 7];
const expectedH2 = selections.map((choice) =>
  h2modes.map((mode) => {
    const subset = checks.filter(
      (r) => r.mode === mode && (!choice || r.scenario === choice),
    );
    assert.equal(subset.length, choice ? 2 : 16);
    assert.equal(
      new Set(subset.map((r) => r.shop + "-" + r.scenario)).size,
      subset.length,
    );
    const sum = (k) => subset.reduce((n, r) => n + r[k], 0);
    return ["ok", "audience", "carts", "requests", "push", "bytes"].map(sum);
  }),
);
assert.deepEqual(expectedH2[0], [
  [920, 960, 16, 920, 0, 839752],
  [916, 960, 18, 48, 0, 882664],
  [924, 960, 16, 92, 1400, 870367],
]);
const unequal = checks.filter(
  (r) =>
    r.mode === "wave" &&
    checks.some(
      (s) =>
        s.mode === "keep1000" &&
        s.shop === r.shop &&
        s.scenario === r.scenario &&
        s.ok !== r.ok,
    ),
);
assert.equal(unequal.length, 1);
assert.equal(unequal[0].scenario, 1);
console.log(
  "DropWave HTTP/2 verified 48 runs, 4,800 receipts and 1,400 second lines",
);
if (process.argv.includes("--data-only")) process.exit(0);
async function browserTest() {
  const browser = await require("playwright").chromium.launch({
    args: ["--disable-gpu"],
    ignoreDefaultArgs: ["--disable-dev-shm-usage"],
  });
  try {
    const page = await browser.newPage({
      offline: true,
      serviceWorkers: "block",
      locale: "ko-KR",
    });
    page.setDefaultTimeout(4000);
    const errors = [];
    page.on("request", (r) => errors.push(r.url()));
    page.on("pageerror", (e) => errors.push(e.message));
    await page.setContent(html);
    const txt = (id) => page.locator("#" + id).textContent();
    const fmt = (n) => n.toLocaleString("ko-KR");
    async function sizes() {
      for (const width of [
        320, 340, 360, 375, 415, 450, 525, 526, 675, 755, 756, 800, 950, 951,
        1040, 1280,
      ]) {
        await page.setViewportSize({ width, height: 930 });
        const result = await page.evaluate(() => [
          document.documentElement.scrollWidth === innerWidth,
          [
            ...document.querySelectorAll(
              "button,h1,h2,h3,.board,.board span,.board strong,#agent,article,section,select,.streamCard",
            ),
          ]
            .filter((el) => el.scrollWidth > el.clientWidth + 1)
            .map((el) => el.textContent.slice(0, 150)),
        ]);
        assert.deepEqual(
          result,
          [true, []],
          "width " + width + " " + JSON.stringify(result),
        );
      }
    }
    async function table(rows) {
      const amounts = await page.locator("#methods strong").allTextContents();
      assert.deepEqual(
        amounts,
        rows.flatMap((t) => [t.carts, t.requests, t.ok].map(fmt)),
      );
    }
    const choices = page.locator("#methods button"),
      cells = page.locator("#matrix button");
    assert.equal(await choices.count(), 5);
    assert.equal(await cells.count(), 100);
    assert.equal(
      await txt("finding"),
      "카트 " +
        fmt(aggregate[0].carts) +
        "회 → " +
        fmt(aggregate[3].carts) +
        "회",
    );
    assert.ok((await txt("why")).includes(fmt(aggregate[3].ok) + "건"));
    await table(aggregate);
    await sizes();
    await cells.first().press("ArrowDown");
    await cells.nth(10).press("ArrowRight");
    assert.equal(await cells.nth(11).getAttribute("aria-pressed"), "true");
    await cells.nth(11).press("End");
    assert.match(await txt("selected"), /비서 100/);
    await cells.last().press("Home");
    assert.match(await txt("selected"), /비서 01/);
    for (const [i, { rows, group }] of sets.entries()) {
      await page.locator("#episode").selectOption(String(i));
      await table(rows);
      for (const [j, mode] of order.entries()) {
        await choices.nth(j).press("Enter");
        const { r, stats } = group.find((g) => g.r.mode === mode);
        assert.equal(await txt("focus"), names[j]);
        assert.ok((await txt("story")).includes(fmt(r.price) + "원"));
        assert.ok((await txt("bytes")).includes(fmt(stats.bytes) + "바이트"));
        assert.equal(await choices.nth(j).getAttribute("aria-pressed"), "true");
        assert.deepEqual(
          await cells.allTextContents(),
          r.readers.map(
            (a) =>
              ({ ok: "✓", high: "–", late: "×", changed: "≠", expired: "!" })[
                a.status
              ],
          ),
        );
        const example =
          r.readers.find((a) => mode === "attach" && a.asked !== null) ??
          r.readers[i];
        await cells.nth(example.id).press("Space");
        const detail = await txt("receipt");
        assert.ok(detail.includes("판정 " + fmt(example.done - r.open) + "ms"));
        if (example.quote !== null)
          assert.ok(
            detail.includes(
              "검산 후 " +
                fmt(example.done - r.quotes[example.quote - 1].end) +
                "ms",
            ),
          );
      }
    }
    await page.locator("#empty").press("Enter");
    assert.ok((await txt("range")).includes("예산에 맞는 비서가 없"));
    await table(sets[6].rows);
    await page.locator("#expiring").press("Space");
    assert.match(await txt("receipt"), /첨부 만료로 재요청/);
    await table(sets[7].rows);
    await page.locator("#all").press("Enter");
    await table(aggregate);
    for (const [j, choice] of selections.entries()) {
      await page.locator("#subset").selectOption(String(choice));
      const rows = expectedH2[j];
      assert.deepEqual(
        await page.locator(".streamCard b").allTextContents(),
        rows.flatMap((row) => row.slice(2).map(fmt)),
      );
      assert.deepEqual(
        await page.locator(".streamCard strong").allTextContents(),
        rows.map(([ok, audience]) =>
          audience
            ? "제때 수신 " + ok + " / " + audience + "건"
            : "예산 충족 0건",
        ),
      );
      const lesson = await txt("lesson");
      assert.ok(
        lesson.includes(fmt(Math.abs(rows[0][5] - rows[2][5])) + "바이트"),
      );
    }
    await page.locator("#subset").press("Home");
    assert.equal(await page.locator("#subset").inputValue(), "0");
    await page.locator("summary").press("Enter");
    await sizes();
    assert.deepEqual(errors, []);
    console.log(
      "DropWave offline Chromium passed: keyboard, 320–1280px,",
      runs.length * 100,
      "cells",
    );
  } finally {
    await browser.close();
  }
}
browserTest().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
