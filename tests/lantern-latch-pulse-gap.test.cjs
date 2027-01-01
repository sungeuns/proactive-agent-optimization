"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");
const { createHash } = require("node:crypto");
const { execFileSync } = require("node:child_process");
const fs = require("node:fs");
const { tmpdir } = require("node:os");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const tail = require("../tools/lantern_latch_pulse_tail.js");

const root = path.resolve(__dirname, "..");
const file = path.join(root, "docs/lantern-latch-pulse-gap.ko.html");
const html = fs.readFileSync(file, "utf8");
const data = JSON.parse(html.match(/const measured=(\{[^\n]*\});/)[1]);
const archive = Buffer.from(
  html.match(/const archive="([A-Za-z0-9+/=]+)";/)[1],
  "base64",
);
const name = "OfferWatch-Gap.pyz";
const hash = (raw, fmt = "hex") => createHash("sha256").update(raw).digest(fmt);
const python = (...args) =>
  execFileSync("python3", args, {
    cwd: root,
    timeout: 30000,
    stdio: ["ignore", "pipe", "pipe"],
  });
const example = JSON.parse(
  python(
    "-B",
    "-c",
    "from tools import lantern_latch_pulse_gap_cli as c; import json; print(json.dumps([b.decode() for b in c.examples()]))",
  ),
);

test("the public six-row example and three-year input counts reproduce", () => {
  const raw = python(
    "-B",
    "-c",
    "from tools import lantern_latch_pulse_gap_cli as c; import sys; sys.stdout.buffer.write(c.example_changes())",
  );
  assert.deepEqual(Buffer.from(data.journal.csv), raw);
  assert.deepEqual(data.journal.complete, { through: 5, book: 110000 });
  assert.deepEqual(data.journal.blind, { through: 4, book: 99000 });
  assert.deepEqual(data.tracked, {
    daily: 11530,
    found: 11728,
    reachable: 11728,
    missed_intraday: 198,
    full_rows: 36390971,
    event_rows: 647891,
  });
});

function checkDownloadedJournal(program, csv) {
  const temp = fs.mkdtempSync(path.join(tmpdir(), "gap-"));
  try {
    const files = example.map((text, i) => {
      const file = path.join(temp, "day" + (i + 1) + ".csv");
      fs.writeFileSync(file, text);
      return file;
    });
    const publish = (count, journal) =>
      python(
        "-I",
        "-B",
        program,
        "events",
        "shop",
        "1",
        count,
        files[0],
        journal,
        files.at(-1),
      );
    const full = python("-I", "-B", program, "build", "shop", "1", ...files);
    assert.deepEqual(publish("6", csv), full);
    const [header, ...edits] = fs
      .readFileSync(csv, "ascii")
      .trimEnd()
      .split(/\r?\n/);
    const short = path.join(temp, "short.csv");
    const remaining = edits
      .filter((s) => !s.includes(",BOOK,"))
      .map((s, i) => s.replace(/^\d+/, String(i + 1)));
    fs.writeFileSync(short, [header, ...remaining, ""].join("\n"));
    assert.throws(
      () => publish("6", short),
      (e) => e.status === 2 && e.stdout.length === 0,
    );
    const { doc } = JSON.parse(publish("4", short));
    assert.equal(doc.high.BOOK, data.journal.blind.book);
    assert.equal(doc.last[0], data.journal.blind.through);
  } finally {
    fs.rmSync(temp, { recursive: true, force: true });
  }
}

test("offline page, local examples, executable bytes and CSP reproduce", () => {
  const source = python(
    "-B",
    "-c",
    "from optional import lantern_latch_pulse_gap_page as p; import sys; sys.stdout.buffer.write(p.render())",
  );
  assert.equal(hash(source), hash(html));
  const blob = python(
    "-B",
    "-c",
    "from optional import lantern_latch_pulse_gap_kit as k; import sys; sys.stdout.buffer.write(k.build())",
  );
  assert.deepEqual(archive, blob);
  assert.ok(html.includes(hash(archive)));
  for (const folder of ["artifacts", ""]) {
    const kit = path.join(root, folder, name);
    if (fs.existsSync(kit)) assert.deepEqual(fs.readFileSync(kit), archive);
  }
  assert.deepEqual(tail.fromTexts([...example].reverse()), data.rows);
  const hashes = ["style", "script"].map((tag) => {
    const bodies = [
      ...html.matchAll(new RegExp("<" + tag + ">(.*?)</" + tag + ">", "gs")),
    ];
    assert.equal(bodies.length, 1);
    return tag + "-src 'sha256-" + hash(bodies[0][1], "base64") + "'";
  });
  assert.equal(
    html.match(/http-equiv="Content-Security-Policy" content="([^"]+)"/)[1],
    [
      "default-src 'none'",
      "connect-src 'none'",
      ...hashes,
      "base-uri 'none'",
      "form-action 'none'",
    ].join("; "),
  );
  assert.doesNotMatch(
    html,
    /innerHTML|localStorage|sessionStorage|XMLHttpRequest|fetch\(|<form|<iframe|sendBeacon|Notification\.|alert\(/,
  );
});

test("weekly early checks count only opportunities lost by the closing visit", () => {
  const records = JSON.parse(
    fs.readFileSync(
      path.join(root, "results/measured/lantern-latch-pulse-gap-early.json"),
      "utf8",
    ),
  );
  const rows = Object.values(records.panels).map((panel) => panel.rows["20"]);
  const sum = (fn) => rows.reduce((total, row) => total + fn(row), 0);
  assert.deepEqual(Object.keys(data.early), [
    "now",
    "m10",
    "h6",
    "lost",
    "h6_lost",
  ]);
  for (const [mode, plans] of Object.entries(data.early)) {
    assert.deepEqual(Object.keys(plans), ["1", "2", "4"]);
    for (const [budget, d] of Object.entries(plans)) {
      for (const key of ["visits", "episodes", "close", "sent"])
        assert.equal(
          d[key],
          sum((row) => row[key]),
        );
      assert.equal(d.ended, d.episodes - d.close);
      assert.equal(d.lost, d.sent - sum((row) => row.modes[mode].received));
      assert.equal(
        d.late,
        sum((row) => row.modes[mode].late),
      );
      for (const [name, arm] of Object.entries(d.arms)) {
        assert.deepEqual(
          arm,
          ["recovered", "wakes"].map((key) =>
            sum((row) => row.modes[mode].budgets[budget].arms[name][key]),
          ),
        );
        assert.ok(arm[0] <= d.ended && arm[0] <= arm[1]);
      }
      assert.equal(d.arms.fixed[1], Number(budget) * d.visits);
      assert.equal(d.arms.private[1], d.arms.private_matched[1]);
    }
  }
  assert.deepEqual(data.early.now[4].arms.private, [4981, 16650]);
  assert.deepEqual(data.early.now[4].arms.private_matched, [1585, 16650]);
});

test("five-year comparison separates catalog polling, item checks and overlapping recoveries", () => {
  const records = JSON.parse(
    fs.readFileSync(
      path.join(root, "results/measured/lantern-latch-pulse-gap-poll.json"),
      "utf8",
    ),
  );
  assert.deepEqual(Object.keys(records.panels).sort(), [
    "2019",
    "2022",
    "2023",
    "2024",
    "2025",
  ]);
  const panels = Object.values(records.panels);
  const sum = (fn) => panels.reduce((n, p) => n + fn(p), 0);
  const poll = data.poll;
  for (const key of ["episodes", "catalogs", "sent", "late"]) {
    assert.equal(
      poll[key],
      sum((p) => p.counts[key]),
    );
  }
  assert.equal(
    poll.wakes,
    sum((p) => p.push.guard.wakes),
  );
  assert.equal(poll.lost, poll.sent - sum((p) => p.counts.received));
  assert.equal(Object.keys(poll.schedules).length, 28);
  for (const [clock, r] of Object.entries(poll.schedules)) {
    const agg = (k) => sum((p) => p.rows[clock][k]);
    for (const metric of ["requests", "failed", "updated", "roundtrips"])
      assert.equal(r[metric], agg(metric));
    assert.equal(r.requests, r.updated + r.failed + r.unchanged);
    const closed = sum((p) => p.counts.close);
    assert.equal(
      r.missed.current,
      poll.episodes - agg("current_close") - agg("current_ended"),
    );
    assert.equal(
      r.missed.history,
      poll.episodes - closed - agg("history_ended"),
    );
    assert.equal(r.added, agg("guard"));
    assert.equal(r.missed.guard, r.missed.history - r.added);
    if (Number(clock.split("-")[0]) <= 360) assert.equal(r.added, 0);
  }
  assert.deepEqual(poll.schedules["60-ok-aligned"].missed, {
    current: 252,
    history: 97,
    guard: 97,
  });
  assert.equal(poll.schedules["1440-ok-aligned"].added, 1864);
});

test("signal modes preserve year groups, shared reads, and separate transmission costs", () => {
  const load = (key) =>
    JSON.parse(
      fs.readFileSync(
        path.join(
          root,
          "results/measured/lantern-latch-pulse-gap-" + key + ".json",
        ),
        "utf8",
      ),
    ).panels;
  const trigger = load("trigger");
  const allowance = load("allowance");
  const weekly = load("coalesce");
  const packets = load("packet");
  const cohorts = {
    main: [2019, 2021, 2022, 2023, 2024, 2025],
    extra: [2018, 2020],
  };
  assert.deepEqual(Object.keys(data.signals), Object.keys(cohorts));
  for (const [name, years] of Object.entries(cohorts)) {
    const d = data.signals[name];
    const sum = (fn) => years.reduce((n, year) => n + fn(year), 0);
    for (const field of ["episodes", "catalogs"])
      assert.equal(
        d[field],
        sum((y) => trigger[y].counts[field]),
      );
    for (const delay of ["now", "m10", "h1", "h6"]) {
      for (const suffix of ["", "_lost"]) {
        const mode = delay + suffix;
        const m = d.modes[mode];
        if (delay === "h6") {
          assert.equal(m.packets, undefined);
        } else {
          const minutes = { now: 0, m10: 10, h1: 60 }[delay];
          assert.deepEqual(Object.keys(m.packets), ["0", "15", "60", "120"]);
          for (const [window, row] of Object.entries(m.packets)) {
            const key = "w" + window + "_d" + minutes + suffix;
            for (const [field, count] of Object.entries(row))
              assert.equal(
                count,
                sum((y) => packets[y][key][field]),
              );
            assert.equal(row.frames, m.sent);
            assert.equal(row.bytes, m.sent_bytes);
          }
        }
        const daily = (key) => sum((y) => trigger[y].arms[mode][key]);
        assert.equal(m.sent, daily("sent"));
        assert.equal(m.sent_bytes, 16 * m.sent);
        assert.equal(m.lost, m.sent - daily("received"));
        assert.equal(
          m.intersection,
          sum((y) => allowance[y].arms[mode].intersection),
        );
        assert.deepEqual(Object.keys(m.rows), [
          "fixed",
          "public",
          "hourly",
          "trigger",
          "reserve",
          ...(delay === "h6" ? [] : ["weekly"]),
        ]);
        for (const [key, values] of Object.entries(m.rows)) {
          const source = key === "reserve" ? allowance : trigger;
          const arm = key === "reserve" || key === "trigger" ? mode : key;
          const count = (field) =>
            sum((y) =>
              key === "weekly"
                ? weekly[y].channels[mode].policies["0-capped"][field]
                : source[y].arms[arm][field],
            );
          if (key === "weekly")
            assert.equal(m.weekly_intersection, count("both_within3h"));
          assert.deepEqual(values, [
            count("requests"),
            count("within3h"),
            count("found") - count("within3h"),
            d.episodes - count("found"),
          ]);
        }
        assert.equal(
          m.rows.reserve[0] - m.rows.trigger[0],
          sum((y) => allowance[y].arms[mode].extra),
        );
      }
    }
  }
  assert.ok(html.includes("python3 -I -B OfferWatch-Gap.pyz compare-demo"));
});

test("scope distinguishes public fuel groups, censored retail weeks and measured HTTP", () => {
  const { retail, wire, sizes } = data.scope;
  const source = (name) =>
    JSON.parse(
      fs.readFileSync(
        path.join(
          root,
          "results/measured/lantern-latch-pulse-gap-" + name + ".json",
        ),
      ),
    ).panels;
  const market = source("market");
  for (const [year, d] of Object.entries(retail)) {
    const parts = Object.values(market[year].parts);
    const sum = (fn) => parts.reduce((total, p) => total + fn(p), 0);
    for (const k of ["catalogs", "silent", "episodes", "missing", "censored"])
      assert.equal(
        d[k],
        sum((p) => p.counts[k]),
      );
    assert.equal(d.slots, 168 * sum((p) => p.counts.registered));
    assert.equal(
      d.hourly,
      sum((p) => p.arms.hours_1.within3h),
    );
    assert.equal(
      d.both,
      sum((p) => p.arms.w60_d0.both_within3h),
    );
    assert.equal(
      d.actions,
      sum((p) => p.arms.w60_d0.sent + p.arms.w60_d0.requests),
    );
  }
  const density = source("density");
  for (const [size, choices] of Object.entries(sizes)) {
    for (const [watch, d] of Object.entries(choices)) {
      const sum = (fn) =>
        [2019, 2021, 2022, 2023, 2024, 2025].reduce(
          (total, y) => total + fn(density[y][size][watch]),
          0,
        );
      assert.equal(
        d.watched,
        sum((p) => p.counts.watched),
      );
      assert.equal(
        d.skipped,
        sum((p) => p.arms.public.skipped),
      );
      assert.equal(
        d.both,
        sum((p) => p.arms.public.both_within3h),
      );
      assert.equal(
        d.hourly,
        sum((p) => p.arms.hourly.within3h),
      );
    }
  }
  const measured = source("meter-http");
  for (const [key, d] of Object.entries(wire)) {
    const total = Object.values(measured).reduce(
      (sum, p) =>
        sum +
        Object.entries(p[key]).reduce(
          (n, [k, v]) => n + (/_body$|_headers$/.test(k) ? v : 0),
          0,
        ),
      0,
    );
    assert.equal(d.total, total);
  }
  assert.ok(html.includes('href="lantern-latch-pulse-gap-fit.ko.html"'));
  assert.ok(html.includes("python3 -I -B OfferWatch-Gap.pyz fit-demo --html"));
});

test("daily schedules use equal requests, prior windows, and a single retrospective fixed clock", () => {
  const raw = JSON.parse(
    fs.readFileSync(
      path.join(root, "results/measured/lantern-latch-pulse-gap-rhythm.json"),
      "utf8",
    ),
  );
  assert.deepEqual(Object.keys(raw.panels).sort(), [
    "2019",
    "2021",
    "2022",
    "2023",
    "2024",
    "2025",
  ]);
  const panels = Object.values(raw.panels);
  assert.equal(Object.keys(data.rhythm).length, 6);
  for (const k of [1, 2, 4]) {
    for (const mode of ["ok", "outage"]) {
      const d = data.rhythm[k + "-" + mode];
      const sum = (fn) => panels.reduce((n, p) => n + fn(p.rows[k][mode]), 0);
      assert.equal(d.episodes, d.ended + d.close);
      assert.equal(d.weeks, d.catalogs * 20);
      assert.equal(d.requests, (7 * k + 1) * d.weeks);
      assert.equal(
        d.requests,
        sum((row) => row.requests),
      );
      assert.equal(
        d.failed,
        sum((row) => row.failed),
      );
      const fixed = Array.from({ length: 24 / k }, (_, h) => ({
        h,
        score: sum((row) => row.fixed[h].within3h),
        found: sum((row) => row.fixed[h].found),
      }));
      fixed.sort((a, b) => b.score - a.score || b.found - a.found || a.h - b.h);
      const hour = { first: 0, mid: 12 / k, hindsight: fixed[0].h };
      for (const [name, arm] of Object.entries(d.arms)) {
        assert.equal(
          arm.phase_counts.reduce((a, b) => a + b, 0),
          d.weeks,
        );
        if (name in hour) assert.equal(arm.phase_counts[hour[name]], d.weeks);
        for (const key of [
          "current3h",
          "within3h",
          "current",
          "found",
          "ended",
        ]) {
          assert.equal(
            arm[key],
            sum(
              (row) => (name in hour ? row.fixed[hour[name]] : row[name])[key],
            ),
          );
        }
        assert.ok(arm.current3h <= arm.within3h && arm.within3h <= arm.found);
      }
    }
  }
});

function localTimes() {
  return JSON.parse(
    python(
      "-B",
      "-c",
      `
import json, random
from tools import lantern_latch_pulse_gap_rhythm as r
rng=random.Random(124)
cases=[[],[0],[30,210,210],[1439,0,29,31],[480,510,560],[30,750],[0,719,720,1439]]
cases += [[v] for v in range(1440)]
cases += [[rng.randrange(1440) for _ in range(rng.randrange(2,70))] for _ in range(64)]
def label(second):
    return f"{second//3600:02}:{second//60%60:02}"
def expected(values,k):
    samples=[v*60 for v in values]
    times=r.choose(samples,k)
    hits=sum(min((t-s)%86400 for t in times)<=10800 for s in samples)
    return [[label(t) for t in times],hits]
print(json.dumps([[" ".join(label(v*60) for v in values),
                   *[expected(values,k) for k in (1,2,4)]] for values in cases]))
`,
    ),
  );
}

test("diesel totals include ended intervals, and the 12 display scenarios reconcile", () => {
  const input = JSON.parse(
    fs.readFileSync(
      path.join(root, "results/measured/lantern-latch-pulse-gap.json"),
      "utf8",
    ),
  );
  assert.deepEqual(Object.keys(data.history), ["1", "3", "7", "14", "28"]);
  for (const [days, d] of Object.entries(data.history)) {
    const parts = Object.values(input.panels).map((p) => p.days[days]);
    const sum = (f) => parts.reduce((n, p) => n + f(p), 0);
    assert.equal(d.episodes, d.reachable + d.unreachable);
    for (const [k, v] of Object.entries(d))
      if (k !== "arms")
        assert.equal(
          v,
          sum((p) => p[k]),
        );
    for (const [k, row] of Object.entries(d.arms)) {
      assert.deepEqual(
        row,
        ["found", "missed", "reentries", "same_true"].map((metric) =>
          sum((p) => p.arms[k][metric]),
        ),
      );
      assert.equal(row[0] + row[1], d.episodes);
      assert.ok(row[3] <= row[2] && row[2] <= row[0]);
    }
    assert.deepEqual(d.arms.maximum, d.arms.full);
    assert.equal(d.arms.maximum[0], d.reachable);
  }
  assert.deepEqual(data.history[7].arms.maximum, [5831, 1259, 601, 33]);
  assert.deepEqual(data.daily, {
    catalogs: 55,
    direct: 5230,
    recovered: 488,
    found: 5718,
    reachable: 5831,
    missed_intraday: 113,
  });
  const { all, ...cases } = data.cases;
  assert.equal(Object.keys(cases).length, 12);
  for (const [k, row] of Object.entries(all)) {
    assert.deepEqual(
      row,
      row.map((_, i) => Object.values(cases).reduce((n, c) => n + c[k][i], 0)),
    );
  }
  for (const c of Object.values(data.cases)) {
    assert.deepEqual(c.proof_html.slice(0, 5), c.proof_int.slice(0, 5));
  }
  assert.deepEqual(all.current_html.slice(0, 5), [1, 5, 0, 19, 0]);
  assert.deepEqual(all.window_html.slice(0, 5), [5, 5, 3, 19, 0]);
  assert.deepEqual(all.proof_html.slice(0, 5), [5, 5, 0, 19, 18]);
});

function localFile(text, i) {
  const tsv = i % 2 === 1;
  return {
    name: "PRIVATE_FILE_" + i + (tsv ? ".tsv" : ".csv"),
    mimeType: tsv ? "text/tab-separated-values" : "text/csv",
    buffer: Buffer.from(tsv ? "\uFEFF" + text.replaceAll(",", "\t") : text),
  };
}
function matrix(paths) {
  return paths[0].map((_, i) =>
    localFile(
      "id,price,shipping,availability,observed_at\n" +
        paths
          .map(
            (p, k) =>
              "PRIVATE_SKU_" +
              k +
              "," +
              (p[i] - 4000) +
              " KRW,KR:::4000 KRW,in_stock,2025-01-01T09:" +
              String(i).padStart(2, "0") +
              ":00Z\n",
          )
          .join(""),
      i,
    ),
  );
}
// Independent scan of each path, retaining the last *transition* until it ends.
function expected(paths, anchor, mode, amount = 100000) {
  let entries = 0,
    current = 0,
    open = 0;
  for (const p of paths) {
    const cap =
      mode === "krw" ? amount : Math.floor((p[0] * Number(mode)) / 100);
    let pending = false;
    for (let i = anchor; i < p.length; i++) {
      if (p[i] > cap) pending = false;
      else if (p[i - 1] > cap) {
        entries++;
        pending = true;
      }
    }
    if (pending) open++;
    if (p[anchor - 1] > cap && p.at(-1) <= cap) current++;
  }
  return [entries, entries - open, current, open];
}

test(
  "Chromium offline: chart, equality, local replay, history, virtual screens, mobile and isolated kit",
  {
    skip: process.env.LANTERN_FEED_BROWSER !== "1",
    timeout: 90000,
  },
  async () => {
    const app = await require("playwright").chromium.launch();
    try {
      const page = await app.newPage({
        locale: "ko-KR",
        offline: true,
        serviceWorkers: "block",
      });
      page.setDefaultTimeout(7000);
      const errors = [];
      page.on("pageerror", (e) => errors.push(e.message));
      page.on("request", (r) => {
        if (!/^(file:|blob:)/.test(r.url())) errors.push(r.url());
      });
      page.on("console", (m) => {
        if (m.type() === "error") errors.push(m.text());
      });
      await page.goto(pathToFileURL(file).href);
      const text = (id) => page.textContent("#" + id);
      const cells = (id) =>
        page
          .locator("#" + id + " tr")
          .evaluateAll((rows) =>
            rows.map((row) =>
              Array.from(row.querySelectorAll("td")).flatMap((cell) =>
                cell.textContent.replaceAll(",", "").split("/").map(Number),
              ),
            ),
          );
      assert.equal(await page.locator("#plot circle").count(), 6);
      assert.match(await text("peak"), /110,000.*99,000/);
      const positive = await text("verdict");
      await page.locator("#equal").press("Enter");
      const steady = await text("verdict");
      assert.notEqual(positive, steady);
      assert.match(await text("why"), /같은/);
      await page.locator("#middle").press("ArrowRight");
      assert.equal(await text("verdict"), positive);
      await page.locator("#limit").press("ArrowRight");
      assert.equal(await text("verdict"), steady);
      await page.locator("#stay").click();
      assert.equal(await text("verdict"), steady);
      await page.locator("#over").click();
      const above = await text("verdict");
      assert.notEqual(above, steady);
      assert.notEqual(above, positive);
      const prices = await page.evaluate(() => {
        const results = [];
        const middle = document.querySelector("#middle"),
          limit = document.querySelector("#limit");
        for (let i = 90000; i <= 120000; i += 1000) {
          for (let cap = 90000; cap <= 120000; cap += 1000) {
            middle.value = i;
            limit.value = cap;
            middle.dispatchEvent(new Event("input", { bubbles: true }));
            results.push([
              i,
              cap,
              document.querySelector("#verdict").textContent,
              document.querySelector("#plot").getAttribute("aria-label"),
            ]);
          }
        }
        return results;
      });
      assert.equal(prices.length, 961);
      for (const [i, cap, actual, label] of prices) {
        assert.equal(actual, cap < 99000 ? above : i > cap ? positive : steady);
        assert.ok(
          label.includes(i.toLocaleString("ko-KR")) &&
            label.includes(cap.toLocaleString("ko-KR")),
        );
      }
      await page.locator("#return").click();
      assert.equal(await text("verdict"), positive);

      const counts = () =>
        page
          .locator("#results .stats b")
          .evaluateAll((els) =>
            els.map((el) => Number(el.textContent.replace(/\D/g, ""))),
          );
      const select = async (files) => {
        await page.setInputFiles("#files", files);
        await page.waitForFunction(
          () => !document.querySelector("#files").files.length,
        );
        assert.equal(await page.inputValue("#files"), "");
        assert.doesNotMatch(
          await page.innerText("body"),
          /PRIVATE_|undefined|NaN/,
        );
      };
      assert.deepEqual(await counts(), [4, 1, 2, 3]);
      await select(example.map(localFile).reverse());
      assert.match(await text("source"), /내 가격표/);
      assert.deepEqual(await counts(), [4, 1, 2, 3]);
      await page.fill("#amount", "112000");
      assert.deepEqual(await counts(), [0, 0, 0, 0]);
      for (const bad of ["", "0", "1.2", "1e5", "-1", "100,000"]) {
        await page.fill("#amount", bad);
        assert.ok(await page.locator("#results").isHidden());
        assert.ok(await page.locator("#problem").isVisible());
      }
      await page.selectOption("#mode", "100");
      assert.ok(await page.locator("#results").isVisible());
      assert.ok(await page.locator("#custom").isHidden());
      await page.locator("#reset").press("Enter");
      assert.equal(await text("status"), "");
      assert.deepEqual(await counts(), [4, 1, 2, 3]);

      const paths = Array.from({ length: 729 }, (_, k) =>
        Array.from(
          { length: 6 },
          (_, j) => [99000, 100000, 110000][Math.floor(k / 3 ** j) % 3],
        ),
      );
      const files = matrix(paths);
      await select([...files].reverse());
      // The example lab remains isolated even while private exports are loaded.
      await page.locator("#journal summary").press("Enter");
      assert.match(await text("journalCount"), /6행.*6행.*5회차/);
      assert.equal(await page.locator("#journalRows tr").count(), 6);
      assert.match(await text("journalRows"), /BOOK/);
      await page.selectOption("#journalMode", "lost");
      assert.match(await text("journalCount"), /6행.*4행.*중단/);
      assert.equal(await page.locator("#journalRows tr").count(), 4);
      assert.doesNotMatch(await text("journalRows"), /BOOK|PRIVATE_/);
      await page.selectOption("#journalMode", "blind");
      assert.match(await text("journalCount"), /4행.*4행.*4회차/);
      assert.match(await text("journalWhy"), /99,000원.*5회차/);
      assert.match(
        await text("tracked"),
        /11,530.*11,728.*36,390,971.*647,891/,
      );
      const csvPending = page.waitForEvent("download");
      await page.locator("#changes").press("Enter");
      const csv = await csvPending;
      assert.equal(csv.suggestedFilename(), "changes.csv");
      const csvPath = await csv.path();
      assert.deepEqual(fs.readFileSync(csvPath), Buffer.from(data.journal.csv));
      await page.selectOption("#journalMode", "complete");
      for (const mode of ["krw", "90", "95", "100", "105"]) {
        await page.selectOption("#mode", mode);
        for (let a = 1; a < 6; a++) {
          await page.selectOption("#anchor", String(a));
          assert.deepEqual(await counts(), expected(paths, a, mode));
        }
      }
      const long = [
        Array.from({ length: 33 }, (_, i) => (i % 2 === 0 ? 99000 : 110000)),
      ];
      await select(matrix(long));
      assert.deepEqual(await counts(), [16, 15, 0, 1]);
      await page.selectOption("#anchor", "32");
      assert.deepEqual(await counts(), [1, 0, 1, 1]);
      const short = matrix([[99000, 99000]]);
      for (const bad of [
        [files[0]],
        [files[0], files[0]],
        [...matrix(long), files[0]],
        [files[0], { ...files[1], buffer: Buffer.from([0xff]) }],
        [short[0], files[1]],
        [
          short[0],
          localFile(
            short[0].buffer
              .toString()
              .replace("09:00", "09:02")
              .replace("in_stock", "out_of_stock"),
            2,
          ),
        ],
      ]) {
        await select(short);
        assert.deepEqual(await counts(), [0, 0, 0, 0]);
        await select(bad);
        assert.ok(await page.locator("#status.error").isVisible());
        assert.deepEqual(await counts(), [4, 1, 2, 3]);
      }
      await page.locator("#reset").click();
      for (const [days, d] of Object.entries(data.history)) {
        await page.selectOption("#days", days);
        assert.deepEqual(
          await cells("field"),
          ["latest", "prior", "midpoint", "maximum", "full"].map(
            (k) => d.arms[k],
          ),
        );
      }
      for (const [name, arms] of Object.entries(data.cases)) {
        await page.selectOption("#scenario", name);
        assert.deepEqual(
          await cells("cases"),
          ["current_html", "window_html", "proof_html", "proof_int"].map(
            (k) => arms[k],
          ),
        );
      }
      await page.goto(pathToFileURL(file).href + "#early");
      await page.locator("#earlyRows").waitFor({ state: "visible" });
      const numbers = async (id) =>
        ((await text(id)).replaceAll(",", "").match(/\d+/g) || []).map(Number);
      assert.deepEqual(await numbers("earlyResult"), [5383, 4981]);
      for (const [mode, plans] of Object.entries(data.early)) {
        await page.selectOption("#earlyMode", mode);
        for (const [budget, d] of Object.entries(plans)) {
          await page.selectOption("#earlyBudget", budget);
          assert.deepEqual(await cells("earlyRows"), [
            d.arms.fixed,
            d.arms.public,
            d.arms.private,
          ]);
          assert.deepEqual(await numbers("earlyResult"), [
            d.ended,
            d.arms.private[0],
          ]);
          assert.deepEqual(await numbers("earlyMatch"), [
            d.arms.private[1],
            d.arms.private_matched[0],
          ]);
          assert.deepEqual(await numbers("earlySignals"), [
            d.visits,
            d.sent,
            d.lost,
            d.late,
          ]);
        }
      }
      await page.goto(pathToFileURL(file).href + "#poll");
      await page.locator("#pollRows").waitFor({ state: "visible" });
      assert.deepEqual(await numbers("pollGain"), [23618, 0]);
      await page.locator("#pollSwitch").press("Enter");
      assert.deepEqual(await numbers("pollGain"), [23618, 1864]);
      assert.equal(await page.inputValue("#pollMinutes"), "1440");
      await page.locator("#pollSwitch").press("Space");
      assert.equal(await page.inputValue("#pollMinutes"), "60");
      for (const [clock, d] of Object.entries(data.poll.schedules)) {
        const [minutes, outage, start] = clock.split("-");
        await page.selectOption("#pollMinutes", minutes);
        await page.selectOption("#pollOutage", outage);
        await page.selectOption("#pollStart", start);
        assert.deepEqual(
          await cells("pollRows"),
          ["current", "history", "guard"].map((k) => [
            data.poll.episodes - d.missed[k],
            d.missed[k],
          ]),
        );
        assert.deepEqual(await numbers("pollGain"), [data.poll.wakes, d.added]);
        assert.deepEqual(await numbers("pollRequests"), [
          d.requests,
          d.failed,
          d.updated,
          d.unchanged,
        ]);
        assert.deepEqual(await numbers("pollPush"), [
          data.poll.sent,
          data.poll.lost,
          data.poll.late,
          data.poll.wakes,
        ]);
        assert.deepEqual(await numbers("pollVersions"), [d.roundtrips]);
        assert.deepEqual(await numbers("pollBase"), [
          data.poll.catalogs,
          data.poll.episodes,
        ]);
      }
      assert.match(await text("pollStart"), /7분 30초/);
      await page.goto(pathToFileURL(file).href + "#signals");
      await page.locator("#signalRows").waitFor({ state: "visible" });
      await page.locator('#scopeNote a[href="#scope"]').press("Enter");
      await page.locator("#marketChoices").waitFor({ state: "visible" });
      assert.match(await text("scopeWarning"), /99\.7%.*65\.6%.*88\.9%/);
      for (const [year, d] of Object.entries(data.scope.retail)) {
        await page.selectOption("#marketYear", year);
        for (const group of ["all", "active"]) {
          await page.selectOption("#marketBase", group);
          const removed = group === "active" ? d.silent : 0;
          assert.deepEqual(await numbers("scopeCompare"), [
            169 * (d.catalogs - removed),
            d.actions - removed,
          ]);
          assert.deepEqual(await numbers("scopeLimits"), [
            d.slots,
            d.missing,
            d.episodes,
            d.censored,
            d.missed,
          ]);
          assert.deepEqual(await numbers("scopeDetail"), [d.hourly, d.both]);
        }
      }
      const chooseScope = async (id) => {
        const button = page.locator(
          '#scope button[aria-controls="' + id + '"]',
        );
        await button.press("Space");
        assert.equal(await button.getAttribute("aria-pressed"), "true");
        assert.ok(await page.locator("#" + id).isVisible());
      };
      await chooseScope("sizeChoices");
      for (const [size, choices] of Object.entries(data.scope.sizes)) {
        await page.selectOption("#scopeSize", size);
        for (const [watch, d] of Object.entries(choices)) {
          await page.selectOption("#scopeWatch", watch);
          assert.deepEqual(await numbers("scopeDetail"), [d.hourly, d.both]);
          assert.deepEqual(await numbers("scopeCompare"), [
            d.requests,
            d.actions,
          ]);
          assert.deepEqual(await numbers("scopeFacts"), [
            6,
            d.catalogs,
            d.watched,
            d.episodes,
            d.skipped,
          ]);
        }
      }
      await chooseScope("wireChoices");
      for (const clock of ["hours_1", "hours_3"]) {
        await page.selectOption("#wireClock", clock);
        for (const format of ["packet", "packet_html"]) {
          await page.selectOption("#wireFormat", format);
          const a = data.scope.wire[clock],
            b = data.scope.wire[format];
          assert.deepEqual(await numbers("scopeValue"), [b.total]);
          assert.deepEqual(await numbers("scopeCompare"), [
            a.requests,
            a.total,
          ]);
          assert.equal(
            await text("scopeRatio"),
            (a.total / b.total).toFixed(2) + "배",
          );
        }
      }
      assert.equal(await page.inputValue("#packetWindow"), "60");
      for (const [name, d] of Object.entries(data.signals)) {
        await page.selectOption("#signalCohort", name);
        for (const [mode, m] of Object.entries(d.modes)) {
          const [delay, loss] = mode.split("_");
          await page.selectOption("#signalDelay", delay);
          await page.selectOption("#signalLoss", loss || "ok");
          const { reserve, trigger, hourly } = m.rows;
          assert.deepEqual(await cells("signalRows"), Object.values(m.rows));
          assert.deepEqual(await numbers("signalBase"), [
            d.catalogs,
            d.episodes,
          ]);
          assert.deepEqual(await numbers("signalGain"), [
            reserve[0] - trigger[0],
            3,
            reserve[1] - trigger[1],
          ]);
          assert.deepEqual(await numbers("signalCost"), [
            m.sent,
            m.lost,
            m.sent_bytes,
          ]);
          assert.deepEqual(await numbers("signalOverlap"), [
            hourly[1],
            m.intersection,
            reserve[1] - m.intersection,
          ]);
          if (delay === "h6") {
            assert.ok(await page.isDisabled("#packetWindow"));
            assert.ok(await page.isHidden("#packetMetrics"));
            assert.ok(await page.isVisible("#packetUnavailable"));
            assert.match(
              await text("signalWeekly"),
              /360분.*측정하지 않았습니다/,
            );
          } else {
            assert.ok(await page.isEnabled("#packetWindow"));
            assert.ok(await page.isVisible("#packetMetrics"));
            assert.ok(await page.isHidden("#packetUnavailable"));
            for (const [window, p] of Object.entries(m.packets)) {
              await page.selectOption("#packetWindow", window);
              const total = p.requests + p.sent;
              assert.deepEqual(await numbers("packetCalc"), [
                p.sent,
                p.requests,
                total,
              ]);
              assert.deepEqual(await numbers("packetReach"), [
                3,
                p.within3h,
                hourly[1],
                p.both_within3h,
              ]);
              assert.deepEqual(await numbers("packetBody"), [
                p.frames,
                p.bytes,
                p.received,
              ]);
              assert.ok(
                (await text("packetFactor")).includes(
                  (hourly[0] / total).toFixed(2) + "배",
                ),
              );
            }
            assert.deepEqual(await numbers("signalWeekly"), [
              hourly[0] - m.rows.weekly[0],
              m.weekly_intersection,
            ]);
          }
        }
      }
      await page.selectOption("#signalCohort", "main");
      await page.selectOption("#signalDelay", "now");
      await page.goto(pathToFileURL(file).href + "#rhythm");
      await page.locator("#rhythmRows").waitFor({ state: "visible" });
      const schedule = () => page.locator("#dropSchedule b").allTextContents();
      assert.deepEqual(await schedule(), ["09:30"]);
      for (const [id, d] of Object.entries(data.rhythm)) {
        const [count, mode] = id.split("-");
        await page.selectOption("#rhythmCount", count);
        await page.selectOption("#rhythmOutage", mode);
        const a = d.arms;
        assert.deepEqual(
          await cells("rhythmRows"),
          ["first", "mid", "public", "private", "hindsight"].map((k) => [
            a[k].current3h,
            a[k].within3h,
          ]),
        );
        assert.deepEqual(await numbers("rhythmBase"), [
          d.episodes,
          3,
          d.requests,
          d.failed,
        ]);
        assert.deepEqual(await numbers("rhythmInfo"), [
          a.public.within3h - a.public.current3h,
        ]);
        const delta = a.public.within3h - a.mid.within3h;
        assert.deepEqual(await numbers("rhythmClock"), [
          12 / Number(count),
          30,
          ...(delta ? [Math.abs(delta)] : []),
        ]);
        assert.deepEqual(await numbers("rhythmAll"), [
          3,
          12 / Number(count),
          30,
          a.mid.found,
          a.public.found,
        ]);
        assert.deepEqual(await numbers("rhythmRequests"), [
          d.catalogs,
          3,
          a.public.found,
          a.public.ended,
        ]);
      }
      const samples = localTimes();
      for (const [i, count] of ["1", "2", "4"].entries()) {
        await page.selectOption("#rhythmCount", count);
        const actual = await page.evaluate(
          (examples) => {
            const field = document.getElementById("dropTimes");
            return examples.map((value) => {
              field.value = value;
              field.dispatchEvent(new Event("input", { bubbles: true }));
              const times = Array.from(
                document.querySelectorAll("#dropSchedule b"),
                (el) => el.textContent,
              );
              const hits = value
                ? Number(
                    document
                      .getElementById("dropCount")
                      .textContent.match(/\d+/g)[1],
                  )
                : 0;
              return [times, hits];
            });
          },
          samples.map((x) => x[0]),
        );
        for (const [j, test] of samples.entries())
          assert.deepEqual(
            actual[j],
            test[i + 1],
            "daily checks " + count + " for " + test[0],
          );
      }
      for (const invalid of [
        "8:00",
        "24:00",
        "09:60",
        "10.5",
        "09:00,12:30",
        "09:00 10:15:30",
        "<script>bad",
      ]) {
        await page.fill("#dropTimes", invalid);
        assert.deepEqual(await schedule(), []);
        assert.ok(await page.locator("#dropError").isVisible());
      }
      await page.fill("#dropTimes", "  23:59  00:00  00:00 ");
      assert.deepEqual(await schedule(), ["00:30", "06:30", "12:30", "18:30"]);
      await page.fill("#dropTimes", "");
      assert.deepEqual(await schedule(), ["03:30", "09:30", "15:30", "21:30"]);
      await page.locator("#dropReset").press("Enter");
      assert.equal(await page.inputValue("#dropTimes"), "08:00 08:30 09:20");
      assert.ok(await page.locator("#dropError").isHidden());
      await page.selectOption("#scenario", "all");
      await page.selectOption("#days", "7");
      await page.evaluate(() =>
        document.querySelectorAll("details").forEach((el) => (el.open = true)),
      );
      for (const width of [
        320, 360, 390, 500, 540, 541, 760, 840, 841, 900, 1100, 1440,
      ]) {
        await page.setViewportSize({ width, height: 800 });
        if (width === 320) {
          for (const panel of ["wireChoices", "sizeChoices", "marketChoices"]) {
            await chooseScope(panel);
            assert.ok(
              await page
                .locator("#scope")
                .evaluate(
                  (el) =>
                    el.scrollWidth <= el.clientWidth &&
                    document.documentElement.scrollWidth <= innerWidth,
                ),
              "narrow comparison " + panel,
            );
          }
        }
        await page.waitForFunction(() => {
          const el = document.querySelector("#plot");
          return el.clientWidth === el.viewBox.baseVal.width;
        });
        assert.ok(
          await page.evaluate(
            () => document.documentElement.scrollWidth <= innerWidth,
          ),
          "overflow at " + width,
        );
        assert.ok(
          await page
            .locator("#journal .scroll")
            .evaluate((element) => element.scrollWidth <= element.clientWidth),
          "journal table at " + width,
        );
        assert.ok(
          await page
            .locator("#early .scroll")
            .evaluate((element) => element.scrollWidth <= element.clientWidth),
          "weekly timing table at " + width,
        );
        assert.ok(
          await page
            .locator("#poll .scroll")
            .evaluate((element) => element.scrollWidth <= element.clientWidth),
          "polling table at " + width,
        );
        assert.ok(
          await page
            .locator("#rhythm .scroll")
            .evaluate((element) => element.scrollWidth <= element.clientWidth),
          "daily times table at " + width,
        );
        assert.ok(
          await page
            .locator("#signals")
            .evaluate((el) =>
              [...el.querySelectorAll(".scroll, select, td, th, pre")].every(
                (cell) => cell.scrollWidth <= cell.clientWidth + 1,
              ),
            ),
          "signal comparisons at " + width,
        );
        assert.ok(
          await page.locator("#plot").evaluate((plot) =>
            Array.from(plot.querySelectorAll("text")).every((el) => {
              const box = el.getBBox();
              return box.x >= 0 && box.x + box.width <= plot.clientWidth;
            }),
          ),
          "chart labels at " + width,
        );
      }
      const pending = page.waitForEvent("download");
      await page.locator("#download").press("Enter");
      const download = await pending;
      assert.equal(download.suggestedFilename(), name);
      const path = await download.path();
      assert.deepEqual(fs.readFileSync(path), archive);
      checkDownloadedJournal(path, csvPath);
      const result = JSON.parse(python("-I", "-B", path, "demo"));
      const hours = JSON.parse(python("-I", "-B", path, "hours-demo"));
      const trial = JSON.parse(python("-I", "-B", path, "compare-demo"));
      assert.equal(trial.arms.reserve.requests, 9);
      assert.equal(trial.arms.weekly.requests, 5);
      const immediate = JSON.parse(
        python("-I", "-B", path, "compare-demo", "--bundle", "0"),
      );
      for (const d of [trial, immediate]) {
        assert.equal(d.seller_batches, 5);
        assert.equal(d.arms.packet.requests, 5);
      }
      assert.equal(trial.arms.packet.within3h, 2);
      assert.equal(immediate.arms.packet.within3h, 5);
      assert.equal(trial.sent, false);
      assert.equal(trial.may_display, false);
      assert.equal(trial.scheduled, false);
      assert.deepEqual(hours.daily_kst, ["09:30"]);
      assert.equal(hours.sent, false);
      assert.equal(hours.scheduled, false);
      const resumed = JSON.parse(python("-I", "-B", path, "sync-demo"));
      assert.deepEqual(resumed.new_after_resume, ["MUG"]);
      assert.deepEqual(resumed.still_active, ["BAG", "BOOK", "MUG"]);
      assert.deepEqual(resumed.after_long_absence, resumed.still_active);
      assert.equal(resumed.retry, "duplicate");
      assert.ok(resumed.full_bytes > resumed.resumed_bytes);
      assert.equal(resumed.may_display, false);
      assert.equal(resumed.sent, false);
      assert.deepEqual(
        result,
        JSON.parse(
          python(
            "-B",
            "-c",
            "from tools import lantern_latch_pulse_gap_cli as c; import json; print(json.dumps(c.demo()))",
          ),
        ),
      );
      assert.equal(result.sent, false);
      assert.equal(result.may_display, false);
      assert.equal(result.current_only_100000.length, 2);
      assert.equal(result.recheck["100000"].length, 3);
      assert.equal(result.recheck["112000"].length, 0);
      await page.reload();
      assert.ok(await page.locator("#rhythmRows").isVisible());
      await page.goto(pathToFileURL(file).href + "#poll");
      assert.ok(await page.locator("#pollRows").isVisible());
      await page.goto(pathToFileURL(file).href + "#early");
      assert.ok(await page.locator("#earlyRows").isVisible());
      await page.goto(pathToFileURL(file).href + "#journal");
      assert.ok(await page.locator("#journalRows").isVisible());
      assert.deepEqual(errors, []);
    } finally {
      await app.close();
    }
  },
);
