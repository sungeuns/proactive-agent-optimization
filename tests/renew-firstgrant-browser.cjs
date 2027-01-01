"use strict";
// Run the actual stand-alone page logic with an independent bit-mask verifier.
const assert = require("node:assert/strict");
const path = require("node:path");
const fs = require("node:fs");
const vm = require("node:vm");
const { pathToFileURL } = require("node:url");
const file = path.resolve(__dirname, "../docs/renew-firstgrant.ko.html");
const html = fs.readFileSync(file, "utf8");
assert.match(
  html,
  /default-src 'none';.*connect-src 'none';.*form-action 'none'/,
);
assert.doesNotMatch(
  html,
  /\b(?:fetch|WebSocket|sendBeacon|XMLHttpRequest|localStorage|sessionStorage|eval|innerHTML|outerHTML|indexedDB|sessionStorage|EventSource|Notification|document\.write)\b|<iframe|<img |https?:\/\//i,
);
const model = {};
vm.runInNewContext(
  html.match(/<script id="model">([\s\S]*?)<\/script>/)[1],
  model,
  { timeout: 2000 },
);
new vm.Script(html.match(/<script>([\s\S]*?)<\/script>/)[1]);
const plain = (v) => JSON.parse(JSON.stringify(v));
const board = plain(model.presets());
function* scenarios() {
  // Twelve shopping groups at each size. Price ties and both scarce items are intentional.
  const pairs = [
    [1, 0],
    [0, 1],
    [1, 1],
  ];
  for (let n = 1; n <= 12; n++) {
    for (let seed = 0; seed < 12; seed++) {
      const rows = Array.from({ length: n }, (_, i) => [
        ...pairs[
          (seed + i + (seed % 2) * i + (seed % 3) * Math.floor(i / 3)) % 3
        ],
        [0, 1, 500, 1000, 1100, 1200, 1500, 2500, 4000, 5000, 99999, 100000][
          (seed + i * (1 + (seed % 5)) + Math.floor(i / 4)) % 12
        ],
      ]);
      for (const [a, b] of [
        [0, 1],
        [1, 1],
        [1, 0],
        [2, 3],
        [4, 2],
        [12, 12],
      ])
        for (const money of [0, 1500, 5000, 1000000]) yield [money, a, b, rows];
    }
  }
}
function* vectors() {
  for (const args of scenarios()) {
    const { first, small, best } = model.allocate(...args);
    yield [...args, first.ids, small.ids, best.ids];
  }
}
if (process.argv.includes("--cases")) {
  for (const row of vectors()) console.log(JSON.stringify(row));
  return;
}
const stats = {
  vectors: 0,
  exceptions: 0,
  flagSets: 0,
  compared: 0,
  extra: 0,
  subsets: 0,
  over: 0,
  improveOnFirst: 0,
  improveOnSmall: 0,
  cheaperForSame: 0,
  extraAgainstFirst: 0,
  extraAgainstSmall: 0,
  matchedSmallCost: 0,
  displacedPairs: 0,
  noFeasible: 0,
};
function reference(m, a, b, rows, flags = rows.map(() => "ready")) {
  const active = rows
    .map((_, i) => i)
    .filter((i) => ["ready", "retry"].includes(flags[i]));
  function totals(ids) {
    const [usedA, usedB, cost] = [0, 1, 2].map((k) =>
      ids.reduce((sum, id) => sum + rows[id][k], 0),
    );
    return {
      ids,
      cost,
      usedA,
      usedB,
      over: cost > m || usedA > a || usedB > b,
    };
  }
  function greedy(order) {
    const ids = [];
    for (const i of order) if (!totals(ids.concat(i)).over) ids.push(i);
    return totals(ids.sort((x, y) => x - y));
  }
  // A larger reversed mask gives an earlier list at equal cardinality.
  const forced = rows.map(() => null);
  const perCount = [];
  let best = totals([]);
  for (let mask = 0; mask < 2 ** active.length; mask++) {
    stats.subsets++;
    const ids = active.filter((id, i) => mask & (1 << (active.length - i - 1)));
    const option = totals(ids);
    if (option.cost <= 1000000) {
      const extra =
        Math.max(option.usedA - a, 0) + Math.max(option.usedB - b, 0);
      const prior = perCount[ids.length];
      if (
        !prior ||
        extra < prior.units ||
        (extra === prior.units && option.cost <= prior.cost)
      ) {
        perCount[ids.length] = {
          units: extra,
          cost: option.cost,
          limits: [
            Math.max(m, option.cost),
            Math.max(option.usedA, a),
            Math.max(option.usedB, b),
          ],
        };
      }
    }
    if (option.over) continue;
    for (const id of ids) forced[id] = Math.max(forced[id] || 0, ids.length);
    if (
      ids.length > best.ids.length ||
      (ids.length === best.ids.length && option.cost <= best.cost)
    )
      best = option;
  }
  return {
    active,
    repeats: flags.filter((x) => x === "retry").length,
    expired: flags.filter((x) => x === "expired").length,
    cancelled: flags.filter((x) => x === "cancel").length,
    separate: totals(active.filter((i) => !totals([i]).over)),
    first: greedy(active),
    small: greedy(
      active.slice().sort((x, y) => rows[x][2] - rows[y][2] || x - y),
    ),
    best,
    forced,
    next: perCount[best.ids.length + 1] || null,
  };
}
function verify(...args) {
  const before = JSON.stringify(args);
  const result = plain(model.allocate(...args));
  const { next, ...baseline } = reference(...args);
  assert.deepEqual(result, baseline);
  const more = plain(model.nextLimit(...args.slice(0, 4), result));
  assert.deepEqual(more, next);
  if (more) {
    stats.extra++;
    const alt = model.allocate(...more.limits, ...args.slice(3));
    assert.equal(alt.best.ids.length, result.best.ids.length + 1);
  }
  assert.equal(before, JSON.stringify(args));
  for (const key of ["first", "small", "best"]) assert.ok(!result[key].over);
  stats.compared++;
  return result;
}
const all = new Set();
for (const args of scenarios()) {
  all.add(JSON.stringify(args));
  stats.vectors++;
  const { separate, first, small, best } = verify(...args);
  stats.over += +separate.over;
  stats.extraAgainstFirst += best.ids.length - first.ids.length;
  stats.extraAgainstSmall += best.ids.length - small.ids.length;
  stats.matchedSmallCost += +(
    best.ids.length === small.ids.length && best.cost === small.cost
  );
  stats.noFeasible += +(best.ids.length === 0);
  const includesPair = (selection) =>
    selection.ids.some((i) => args[3][i][0] === 1 && args[3][i][1] === 1);
  stats.displacedPairs += +(includesPair(first) && !includesPair(best));
  stats.improveOnFirst += +(best.ids.length > first.ids.length);
  stats.improveOnSmall += +(best.ids.length > small.ids.length);
  stats.cheaperForSame += +(
    first.ids.length === best.ids.length && best.cost < first.cost
  );
}
assert.equal(all.size, 3456);
assert.equal(stats.vectors, 3456);
const { basic, last, again } = board;
assert.deepEqual(basic, [
  5000,
  2,
  2,
  [
    [1, 1, 4000],
    [1, 1, 500],
    [1, 0, 1000],
    [0, 1, 1200],
    [1, 0, 1100],
    [0, 1, 1300],
  ],
]);
assert.deepEqual(verify(...basic).best.ids, [2, 3, 4, 5]);
assert.deepEqual(verify(...last).best.ids, [1, 2]);
assert.deepEqual(verify(...again).best.ids, [2, 3]);
const choices = ["ready", "retry", "cancel", "expired"];
for (let i = 0; i < 4 ** 6; i++) {
  const flags = basic[3].map((_, j) => choices[(i >> (2 * j)) & 3]);
  verify(...basic, flags);
  stats.flagSets++;
}
const tieRows = Array.from({ length: 12 }, (_, i) => [i % 2, (i + 1) % 2, 1]);
assert.deepEqual(
  verify(11, 6, 6, tieRows).best.ids,
  Array.from({ length: 11 }, (_, i) => i),
);
assert.deepEqual(verify(1, 0, 1, tieRows).best.ids, [0]);
assert.deepEqual(verify(0, 0, 0, [[1, 1, 0]]).best.ids, []);
assert.deepEqual(
  verify(0, 1, 1, [
    [1, 1, 0],
    [1, 0, 0],
    [0, 1, 0],
  ]).best.ids,
  [1, 2],
);
function rejects(...params) {
  assert.throws(() => model.allocate(...params), /배정 입력/);
  stats.exceptions++;
}
for (const bad of [
  false,
  true,
  NaN,
  Infinity,
  -1,
  0.5,
  "0",
  null,
  {},
  [],
  undefined,
  1e9,
]) {
  for (let idx = 0; idx < 3; idx++) {
    const args = plain(basic);
    args[idx] = bad;
    rejects(...args);
    const row = [1, 1, 1];
    row[idx] = bad;
    rejects(1, 1, 1, [row]);
  }
}
rejects(1000001, 1, 1, [[1, 0, 1]]);
rejects(1, 13, 1, [[1, 0, 1]]);
rejects(1, 1, 13, [[1, 0, 1]]);
for (const r of [
  [],
  [0, 0, 1],
  [0, 0, 0],
  [1, 1],
  [1, 1, 100001],
  [2, 0, 0],
  [1, 2, 0],
  [1, 0, 1, 1],
  {},
])
  rejects(1, 1, 1, [r]);
for (const rows of [[...tieRows, [1, 1, 1]], [], null, {}, Array(2)])
  rejects(1, 1, 1, rows);
for (const f of [
  [],
  ["cancel"],
  Array(6),
  Array(6).fill("ok"),
  null,
  1,
  "",
  {},
])
  rejects(...basic, f);
console.log("FirstGrant", JSON.stringify(stats));
if (!process.argv.includes("--data-only")) {
  live().catch((e) => {
    console.error(e);
    process.exitCode = 1;
  });
}
async function live() {
  const { chromium } = require("playwright");
  const browser = await chromium.launch({ args: ["--disable-gpu"] });
  try {
    const context = await browser.newContext({
      offline: true,
      locale: "ko-KR",
      serviceWorkers: "block",
      timezoneId: "Asia/Seoul",
    });
    const url = pathToFileURL(file).href;
    const errors = [];
    context.on("request", (r) => {
      if (r.url() !== url) errors.push(r.url());
    });
    await context.route("**/*", (r) =>
      r.request().url() === url ? r.continue() : r.abort(),
    );
    const p = await context.newPage();
    p.on("pageerror", (e) => errors.push(e.message));
    p.on("console", (m) => {
      if (m.type() === "error") errors.push(m.text());
    });
    p.on("dialog", (d) => {
      errors.push(d.message());
      void d.dismiss();
    });
    p.setDefaultTimeout(4000);
    await p.goto(url);
    const click = (id) => p.locator("#" + id).click();
    const read = (id) => p.textContent("#" + id);
    const fill = (id, value) => p.locator("#" + id).fill(String(value));
    const row = (i) => p.locator(".request").nth(i);
    const status = (i, flag) =>
      row(i).locator(".status select").selectOption(flag);
    const amount = (i, value) =>
      row(i).locator(".amount input").fill(String(value));
    const result = async (mode, k, ids, amount, over = false) => {
      assert.equal(
        await p.locator("input[name=policy]:checked").inputValue(),
        mode,
      );
      assert.equal(await read("granted"), k + "건");
      assert.equal(
        await p.locator("#board").getAttribute("data-state"),
        over ? "over" : "ok",
      );
      assert.deepEqual(
        await p
          .locator(".request")
          .evaluateAll((rows) =>
            rows
              .map((x, i) =>
                ["grant", "danger"].includes(x.dataset.kind) ? i : -1,
              )
              .filter((i) => i !== -1),
          ),
        ids,
      );
      assert.equal(
        await p.textContent("#option-" + mode + " .money"),
        amount.toLocaleString("ko-KR") + "원",
      );
      assert.match(await read("live"), new RegExp(k + "건"));
    };
    let layouts = 0;
    async function layout() {
      const bounds = await p.evaluate(() => {
        const visible = (sel) =>
          Array.from(document.querySelectorAll(sel)).filter(
            (n) => n.getBoundingClientRect().width > 0,
          );
        const info = (n) => [
          n.id,
          n.tagName,
          n.className,
          n.textContent.trim().slice(0, 23),
          n.scrollWidth,
          n.clientWidth,
        ];
        return {
          width: innerWidth,
          overflow: document.documentElement.scrollWidth - innerWidth,
          clipped: visible(
            "button,select,label,.mobile,.verdict,.verdict strong,dd,dt,h1,h2,p,.grid,summary,.choice-grid,.number,.money,.headline,.unit,.seq,.presets,.setting,#big,#state",
          )
            .filter((n) => n.clientWidth && n.scrollWidth > n.clientWidth + 2)
            .map(info),
          tiny: visible("button,select,input[type=text],summary,.option")
            .filter((n) => n.offsetHeight < 44)
            .map(info),
          missingLabel: visible("input,select")
            .filter((n) => !n.labels.length)
            .map(info),
          repeatedIds: visible("[id]")
            .filter((n) => document.getElementById(n.id) !== n)
            .map(info),
        };
      });
      assert.deepEqual(
        bounds,
        {
          width: bounds.width,
          overflow: 0,
          clipped: [],
          tiny: [],
          missingLabel: [],
          repeatedIds: [],
        },
        JSON.stringify(bounds),
      );
      layouts++;
    }
    async function sweep() {
      for (const width of [
        320, 338, 349, 360, 375, 390, 410, 411, 412, 480, 540, 541, 640, 740,
        800, 860, 861, 890, 980, 1000, 1001, 1024, 1280, 1440,
      ]) {
        await p.setViewportSize({ width, height: 834 });
        await layout();
      }
    }
    await result("best", 4, [2, 3, 4, 5], 4600);
    assert.equal(await read("left"), "400원");
    assert.equal(await read("leftA"), "0개");
    assert.equal(await read("leftB"), "0개");
    assert.match(await row(0).textContent(), /포함 시 최대 2건/);
    assert.match(await row(1).textContent(), /포함 시 최대 3건/);
    await sweep();
    await p.keyboard.press("Tab");
    assert.equal(await p.evaluate(() => document.activeElement.id), "reset");
    await p.keyboard.press("Tab");
    assert.equal(await p.evaluate(() => document.activeElement.id), "budget");
    await p.locator("#pick-best").focus();
    await p.keyboard.press("ArrowUp");
    await result("small", 3, [1, 2, 3], 2700);
    await p.keyboard.press("ArrowUp");
    await result("first", 2, [0, 1], 4500);
    await p.keyboard.press("ArrowUp");
    await result("separate", 6, [0, 1, 2, 3, 4, 5], 9100, true);
    assert.equal(await read("left"), "4,100원 초과");
    assert.equal(await read("leftA"), "2개 초과");
    assert.equal(await read("leftB"), "2개 초과");
    await sweep();
    await click("basic");
    assert.match(await read("proposal"), /커피 1개, 우유 1개, 쿠폰 예산 100원/);
    await click("expand");
    await result("best", 5, [1, 2, 3, 4, 5], 5100);
    assert.equal(await p.inputValue("#stockA"), "3");
    assert.equal(await p.inputValue("#stockB"), "3");
    await click("expand");
    await result("best", 6, [0, 1, 2, 3, 4, 5], 9100);
    assert.ok(await p.isHidden("#expand"));
    await click("undo");
    await result("best", 5, [1, 2, 3, 4, 5], 5100);
    assert.ok(await p.isHidden("#undo"));
    await click("last");
    await result("best", 2, [1, 2], 3000);
    await click("again");
    await result("best", 2, [2, 3], 4000);
    assert.equal(
      await read("readout"),
      "수신 6회 · 중복 1회 · 만료 1건 · 취소 1건 · 유효 3건",
    );
    await click("pick-first");
    await result("first", 1, [1], 1000);
    assert.match(await row(1).textContent(), /한 번만 차감/);
    await status(1, "cancel");
    await result("first", 2, [2, 3], 4000);
    await status(2, "expired");
    await status(3, "cancel");
    assert.equal(await read("state"), "유효 요청 없음");
    await sweep();
    await click("basic");
    await fill("budget", 0);
    await result("best", 0, [], 0);
    await amount(3, 0);
    await result("best", 1, [3], 0);
    await fill("stockB", 0);
    await result("best", 0, [], 0);
    await row(3).locator(".product select").selectOption("A");
    await result("best", 1, [3], 0);
    for (const [id, bad] of [
      ["budget", ""],
      ["budget", 1000001],
      ["budget", "1.5"],
      ["budget", "1e3"],
      ["stockA", "08"],
      ["stockA", -1],
      ["stockB", 13],
      ["stockB", "1,0"],
      ["stockB", "<em>"],
    ]) {
      await fill(id, bad);
      assert.equal(await p.getAttribute("#" + id, "aria-invalid"), "true");
      assert.equal(await read("granted"), "—");
      assert.equal(await read("left"), "—");
      assert.equal(await p.locator(".request[data-kind=grant]").count(), 0);
      await click("basic");
    }
    await amount(1, 100001);
    assert.match(await read("errors"), /2번 최소 쿠폰/);
    await sweep();
    await click("reset");
    for (let i = 6; i < 12; i++) {
      await click("add");
      assert.equal(
        await p.evaluate(() =>
          document.activeElement.getAttribute("aria-label"),
        ),
        i + 1 + "번 상품",
      );
    }
    assert.ok(await p.isDisabled("#add"));
    await fill("budget", 1000000);
    await fill("stockA", 12);
    await fill("stockB", 12);
    for (let i = 0; i < 12; i++) await amount(i, 100000);
    await result("best", 10, [0, 1, 2, 3, 4, 5, 6, 7, 8, 9], 1000000);
    assert.ok(await p.isHidden("#expand"));
    assert.match(await read("proposal"), /100만 원/);
    await click("pick-separate");
    await result(
      "separate",
      12,
      Array.from({ length: 12 }, (_, i) => i),
      1200000,
      true,
    );
    await p.locator("#explainer summary").click();
    assert.ok(await p.locator("#explainer p").first().isVisible());
    await sweep();
    for (let i = 11; i > 0; i--) await row(i).locator(".remove").click();
    assert.ok(await row(0).locator(".remove").isDisabled());
    await row(0).locator("select").first().selectOption("A");
    await result("separate", 1, [0], 100000);
    await click("reset");
    await result("best", 4, [2, 3, 4, 5], 4600);
    await p.emulateMedia({ forcedColors: "active", reducedMotion: "reduce" });
    await p.setViewportSize({ width: 390, height: 820 });
    await layout();
    await p.emulateMedia({ forcedColors: "none" });
    await p.evaluate(() => {
      document.documentElement.style.fontSize = "125%";
    });
    await layout();
    assert.deepEqual(errors, []);
    console.log(
      "Chromium",
      browser.version(),
      layouts,
      "offline layouts verified. Selection, keyboard, limits, replay, expiry, cancellation, tie-breaking, empty state, invalid inputs, reset and no external requests.",
    );
  } finally {
    await browser.close();
  }
}
