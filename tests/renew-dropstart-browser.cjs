"use strict";
const assert = require("node:assert/strict"),
  fs = require("node:fs"),
  path = require("node:path"),
  vm = require("node:vm"),
  crypto = require("node:crypto");
const root = path.resolve(__dirname, "..");
const html = fs.readFileSync(
  path.join(root, "docs/renew-dropstart.ko.html"),
  "utf8",
);
const raw = fs.readFileSync(
  path.join(root, "results/measured/catch-renew-dropstart.json"),
);
const source = JSON.parse(raw);
assert.match(html, /default-src 'none';.*connect-src 'none'/);
assert.doesNotMatch(
  html,
  /\b(?:sessionStorage|localStorage|fetch|WebSocket|XMLHttpRequest|sendBeacon|innerHTML)\b/,
);
const record = JSON.parse(
  html.match(
    /<script type="application\/json" id="record">([\s\S]*?)<\/script>/,
  )[1],
);
assert.equal(record.sha, crypto.createHash("sha256").update(raw).digest("hex"));
const ctx = { window: {} };
vm.runInNewContext(
  html.match(/<script id="model">([\s\S]*?)<\/script>/)[1],
  ctx,
);
new vm.Script(html.match(/<script>([\s\S]*?)<\/script>/)[1]);
const { analyze, card, names } = ctx.window.dropStart;
const { cases, stats } = analyze(record);
const plain = (x) => JSON.parse(JSON.stringify(x));
const modes = [
  "current",
  "basic",
  "dates",
  "sticker",
  "markup",
  "json",
  "firm",
];
const conditions = {
  clean: [105000, 1, 0],
  edge: [105000, 1, 5000],
  high: [105000, 1, 5001],
  sold: [105000, 0, 0],
  cancel: [120000, 1, 0],
  fee: [105000, 1, 5001],
  change: [105000, 1, 5000],
  out: [105000, 0, 0],
};
const terms = ({ price, stock, fee }) => [price, stock, fee];
const key = (c) => c.scene + (c.fixed ? "!" : "");
const identity = (c) => key(c) + ":" + c.gap;
const checks = [];
assert.equal(record.cap, 110000);
assert.equal(cases.length, 60);
assert.equal(source.runs.length, 2);
for (const [si, shop] of source.runs.entries()) {
  assert.equal(shop.shop, si + 1);
  assert.deepEqual(shop.modes, modes);
  assert.equal(shop.cases.length, 30);
  assert.equal(new Set(shop.cases.map(identity)).size, 30);
  for (const [i, c] of shop.cases.entries()) {
    const other = source.runs[1 - si].cases[29 - i];
    assert.equal(identity(c), identity(other));
    assert.notEqual(c.restart, other.restart);
    assert.ok([80, 450, 780].includes(c.gap));
    assert.deepEqual(c.errors, []);
    const p = c.plan,
      final = c.change || p,
      shift = (x) => (x === null ? null : x - p.open);
    const changed = ["cancel", "fee", "change", "out"].includes(c.scene);
    assert.equal(Boolean(c.change), changed);
    if (changed)
      assert.ok(!c.fixed && c.change.armed >= c.cut && c.change.armed < p.open);
    if (!changed && !c.fixed) assert.ok(["clean", "edge"].includes(c.scene));
    assert.deepEqual(terms(final), conditions[c.scene]);
    assert.deepEqual(
      terms(p),
      changed ? conditions.clean : conditions[c.scene],
    );
    assert.equal(p.close, p.open + 620);
    assert.equal(p.open, p.armed + 500);
    assert.equal(final.open, p.open);
    assert.equal(final.close, p.close);
    assert.equal(c.packet.current, p.html);
    assert.match(p.html, /120,000/);
    assert.deepEqual(JSON.parse(c.packet.basic), { price: 120000 });
    assert.deepEqual(c.packet.dates, { open: p.open, close: p.close });
    assert.deepEqual(c.packet.sticker, { ...c.packet.dates, price: p.price });
    assert.deepEqual(JSON.parse(c.packet.json), {
      ...c.packet.dates,
      total: p.price + p.fee,
      stock: p.stock,
      fixed: c.fixed,
      version: p.version,
      scope: "OW-D/1/guest/KRW",
    });
    assert.deepEqual(
      [...c.packet.markup.matchAll(/<time datetime="([^"]+)"/g)].map((m) =>
        Date.parse(m[1]),
      ),
      [p.open, p.close],
    );
    assert.deepEqual(
      [...c.packet.markup.matchAll(/<data value="(\d+)"/g)].map((m) =>
        Number(m[1]),
      ),
      [p.price + p.fee, p.stock, Number(c.fixed)],
    );
    assert.deepEqual(
      c.requests.map((r) => r.url),
      ["/plan", "/cart"],
    );
    assert.ok(
      c.requests[0].at <= c.cut &&
        c.cut < p.open &&
        c.resume > p.open &&
        c.resume <= c.requests[1].at &&
        c.stop > p.close,
    );
    const fails = c.worker.filter((w) => w.op === "failed");
    assert.equal(fails.length, c.restart ? 2 : 1);
    for (const w of fails)
      assert.ok(
        w.at >= c.cut && w.at <= c.resume && w.error === "ECONNREFUSED",
      );
    if (c.restart) {
      assert.ok(
        c.killed >= c.cut &&
          c.killed < p.open &&
          c.restored > p.open &&
          c.restored <= c.resume,
      );
      assert.notEqual(fails[0].pid, fails[1].pid);
    } else assert.deepEqual([c.killed, c.restored], [null, null]);
    assert.equal(c.pre.amount, 120000);
    assert.equal(c.post.amount, 120000);
    const actual = final.stock ? final.price + final.fee : null;
    assert.equal(c.check.version, final.version);
    assert.ok(p.open <= c.check.at && c.check.at < p.close);
    assert.equal(c.check.amount, actual);
    assert.equal(c.check.status, actual === null ? 400 : 201);
    assert.ok(c.fresh.at >= c.resume);
    assert.equal(c.fresh.amount, c.fresh.at < p.close ? actual : 120000);
    const eligible = c.check.amount !== null && c.check.amount <= 110000;
    const seen = modes.map(() => null);
    const transitions = [];
    let prior;
    for (const s of c.samples) {
      assert.ok(s.at <= c.stop && (!prior || prior.at <= s.at));
      assert.equal(s.values.length, 7);
      if (!prior || s.values.some((x, j) => x !== prior.values[j]))
        transitions.push([shift(s.at), s.values]);
      prior = s;
      for (const [j, x] of s.values.entries()) {
        if (seen[j]) assert.equal(x, seen[j].amount);
        else if (x !== null) {
          const ok =
            eligible &&
            x === c.check.amount &&
            s.at >= p.open &&
            s.at < p.close;
          seen[j] = {
            at: shift(s.at),
            amount: x,
            ok,
            offline: s.at < c.resume,
          };
        }
      }
    }
    assert.deepEqual(seen[4], seen[5]);
    assert.deepEqual(seen[0], seen[1]);
    const r = cases[checks.length];
    for (const k of ["scene", "gap", "fixed", "restart"])
      assert.equal(c[k], r[k]);
    assert.equal(r.shop, shop.shop);
    assert.equal(r.changed, changed);
    assert.equal(r.eligible, eligible);
    assert.deepEqual(terms(r.plan), terms(p));
    assert.deepEqual(terms(r.final), terms(final));
    assert.equal(r.check, actual);
    assert.equal(r.checked, shift(c.check.at));
    assert.equal(r.saved, shift(final.armed));
    assert.equal(r.start, shift(c.cut));
    assert.equal(r.end, 620);
    for (const k of ["resume", "stop", "killed", "restored"])
      assert.equal(r[k], shift(c[k]));
    assert.deepEqual(plain(r.samples), transitions);
    for (const [j, k] of modes.entries()) {
      const f = r.first[k];
      if (!seen[j]) assert.equal(f, null);
      else {
        const { reason, ...rest } = f;
        assert.deepEqual(rest, seen[j]);
        assert.equal(reason === "ok", seen[j].ok);
      }
      for (const t of [
        r.start,
        0,
        r.resume,
        r.end - 1,
        r.end,
        r.stop,
        ...(seen[j] ? [seen[j].at - 1, seen[j].at] : []),
      ]) {
        const at = card(r, k, t),
          expected = seen[j] && seen[j].at <= t ? seen[j] : null;
        assert.equal(at.value, expected?.amount ?? null);
        assert.equal(
          at.state,
          !expected ? "wait" : expected.ok ? "ok" : "wrong",
        );
      }
    }
    checks.push({
      key: key(c),
      shop: shop.shop,
      gap: c.gap,
      restart: c.restart,
      changed,
      fixed: c.fixed,
      eligible,
      seen,
      end: 620,
      start: shift(c.cut),
      resume: shift(c.resume),
      stop: shift(c.stop),
    });
  }
}
const sets = {
  all: checks,
  stable: checks.filter((x) => !x.changed),
  change: checks.filter((x) => x.changed),
  fixed: checks.filter((x) => x.fixed),
  loose: checks.filter((x) => !x.changed && !x.fixed),
};
assert.deepEqual(
  Object.values(sets).map((x) => x.length),
  [60, 36, 24, 24, 12],
);
const counts = {};
for (const [id, g] of Object.entries(sets)) {
  const got = stats[id];
  assert.equal(got.size, g.length);
  assert.equal(got.eligible, g.filter((x) => x.eligible).length);
  counts[id] = modes.map((_, i) => {
    const shown = g.map((x) => x.seen[i]).filter(Boolean),
      valid = shown.filter((x) => x.ok);
    const m = {
      ok: valid.length,
      before: valid.filter((x) => x.offline).length,
      wrong: shown.length - valid.length,
      none: g.length - shown.length,
    };
    assert.deepEqual(plain(got.data[modes[i]]), m);
    return m;
  });
  assert.equal(got.diff, 0);
  assert.equal(
    got.added,
    g.filter((x) => x.seen[4]?.ok && !x.seen[0]?.ok).length,
  );
  assert.equal(
    got.lost,
    g.filter((x) => !x.seen[4]?.ok && x.seen[0]?.ok).length,
  );
}
const synthetic = {
  ...record.cases[0],
  scene: "clean",
  final: { stock: 1, price: 110000, fee: 0 },
  resume: 310,
  end: 620,
  samples: [
    [0, [110000, 105000, null, null, null, null, null]],
    [310, [110000, 110000, 110000, null, null, null, null]],
    [620, [110000, 110000, 110000, 110000, null, null, null]],
  ],
};
assert.equal(
  checks.filter((x) => x.seen[6]?.ok && !x.seen[5]?.ok && x.key === "change")
    .length,
  4,
);
assert.equal(
  checks.filter(
    (x) => !x.seen[6]?.ok && x.seen[5]?.ok && !x.fixed && !x.changed,
  ).length,
  4,
);
const boundary = analyze({ cap: 110000, cases: [synthetic] }).cases[0].first;
assert.equal(boundary.current.ok, true);
assert.equal(boundary.basic.ok, false);
assert.equal(boundary.dates.offline, false);
assert.equal(boundary.sticker.reason, "late");
console.log("DropStart verified two shops, 60 cases, 420 outcomes", counts.all);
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
      viewport: { width: 1280, height: 900 },
    });
    const errors = [];
    page.on("pageerror", (e) => errors.push(e.message));
    page.on("request", (r) => errors.push(r.url()));
    page.setDefaultTimeout(4800);
    await page.setContent(html);
    const loc = (id) => page.locator("#" + id),
      txt = (id) => loc(id).textContent();
    const enter = (id) => loc(id).press("Enter");
    assert.equal(
      await txt("aResult"),
      counts.all[0].ok + " / " + stats.all.eligible + "건",
    );
    assert.equal(
      await txt("bResult"),
      counts.all[4].ok + " / " + stats.all.eligible + "건",
    );
    assert.equal(await loc("choices").inputValue(), "markup");
    const fmt = (n) =>
      (n < 0 ? "−" : n === 0 ? "" : "+") +
      Math.abs(n).toLocaleString("ko-KR") +
      "ms";
    await enter("broken");
    assert.equal(await loc("bCard").getAttribute("data-state"), "wrong");
    await loc("choices").selectOption("firm");
    assert.equal(await loc("bCard").getAttribute("data-state"), "wait");
    await enter("restart");
    assert.match(await txt("terms"), /비서 재시작/);
    await enter("success");
    await enter("atFirst");
    const row = checks.find(
      (x) => x.key === "clean!" && x.gap === 780 && !x.restart,
    );
    assert.equal(await txt("clock"), fmt(row.seen[4].at));
    await loc("moment").press("ArrowLeft");
    assert.equal(await txt("bPrice"), "알림 없음");
    await loc("moment").press("ArrowRight");
    assert.equal(await txt("bPrice"), "105,000원");
    await loc("moment").press("Home");
    assert.equal(await txt("clock"), fmt(row.start));
    await enter("play");
    await page.waitForFunction(
      (t) => Number(document.getElementById("moment").value) > t,
      row.start,
    );
    await enter("play");
    await enter("atBack");
    assert.equal(await txt("clock"), fmt(row.resume));
    await enter("atClose");
    assert.equal(await txt("clock"), fmt(619));
    const table = page.locator("#stats button");
    const widths = [
      320, 340, 359, 360, 375, 376, 390, 415, 480, 500, 525, 526, 555, 625, 700,
      765, 766, 820, 900, 920, 921, 1024, 1140, 1280,
    ];
    async function fit() {
      for (const width of widths) {
        await page.setViewportSize({ width, height: 900 });
        const errs = await page.evaluate(() => [
          innerWidth === document.documentElement.scrollWidth,
          [
            ...document.querySelectorAll(
              "button,select,output,h1,h2,h3,p:not(.sr),dd,dt,.metric span,.surface strong,.cardtop,.badge,.tag,.brand",
            ),
          ]
            .filter(
              (n) => n.offsetWidth > 0 && n.scrollWidth > n.clientWidth + 1,
            )
            .map((e) => e.textContent.slice(0, 75)),
        ]);
        assert.deepEqual(
          errs,
          [true, []],
          "width " + width + " " + JSON.stringify(errs),
        );
      }
    }
    await fit();
    for (const [id, g] of Object.entries(sets)) {
      const control = page.getByRole("button", {
        name: ctx.window.dropStart.types[id],
        exact: true,
      });
      await control.press("Space");
      assert.equal(await control.getAttribute("aria-pressed"), "true");
      const n = g.filter((x) => x.eligible).length;
      for (const [j, k] of modes.entries()) {
        const b = table.nth(j),
          m = counts[id][j];
        assert.deepEqual(await b.locator(":scope > span").allTextContents(), [
          names[k],
          m.ok + " / " + n,
          String(m.before),
          String(m.wrong),
          String(m.none),
        ]);
        await b.press("Enter");
        assert.equal(await loc("choices").inputValue(), k);
        assert.equal(await b.getAttribute("aria-pressed"), "true");
      }
    }
    await enter("back");
    assert.equal(
      await page.evaluate(() => document.activeElement.id),
      "choices",
    );
    assert.ok(
      (await loc("scene").inputValue()) === "edge" ||
        (await loc("scene").inputValue()) === "clean",
    );
    await enter("broken");
    await fit();
    const issues = await page.evaluate(
      ({ checks, modes }) => {
        const get = (id) => document.getElementById(id),
          set = (id, val, event = "change") => {
            const e = get(id);
            e.value = String(val);
            e.dispatchEvent(new Event(event));
          };
        const issues = [];
        for (const x of checks) {
          set("scene", x.key);
          set("gap", x.gap);
          set("shop", x.shop);
          for (const [j, k] of modes.entries()) {
            set("choices", k);
            const a = x.seen[0],
              b = x.seen[j];
            if (get("atFirst").disabled !== (!a && !b))
              issues.push(["first", x.key, j]);
            if (get("bDot").hidden !== !b) issues.push(["marker", x.key, j]);
            const moments = [
              x.start,
              0,
              x.end - 1,
              x.end,
              x.resume,
              x.stop,
              ...[a, b].filter(Boolean).flatMap((e) => [e.at - 1, e.at]),
            ];
            for (const t of new Set(moments)) {
              set("moment", t, "input");
              for (const [side, e] of [
                ["a", a],
                ["b", b],
              ]) {
                const f = e && t >= e.at ? e : null;
                const text = f
                  ? f.amount.toLocaleString("ko-KR") + "원"
                  : "알림 없음";
                const state = f ? (f.ok ? "ok" : "wrong") : "wait";
                if (
                  get(side + "Price").textContent !== text ||
                  get(side + "Card").dataset.state !== state
                )
                  issues.push(["card", x.key, x.shop, j, t, side]);
              }
              if (
                get("connection").textContent !==
                (t < x.resume ? "연결 끊김" : "연결 복구")
              )
                issues.push(["resume", x.key, x.shop, j, t]);
            }
          }
        }
        return issues.slice(0, 5);
      },
      { checks, modes },
    );
    assert.deepEqual(issues, []);
    assert.deepEqual(errors, []);
    console.log(
      "DropStart Chromium passed 420 replay combinations and " +
        widths.length +
        " widths",
    );
  } finally {
    await browser.close();
  }
}
browserTest().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
