"use strict";

// Additional preselected months only. Synthetic eligibility from public unit prices.
// No network, shop identifier, price, or original item key is persisted.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { createHash } = require("node:crypto");
const { deflateSync } = require("node:zlib");
const { queue } = require("../tools/twin_agent.cjs");
const { compare } = require("../tools/twin.js");
const { extract, unpack, csv } = require("./twin_queue.cjs");
const { replay } = require("./windowcap.cjs");

const pins = {
  "2025-01": "beaf17901b2d6ce371d242701e780606bdae1700aeb9e96a859b02d599deb348",
  "2026-06": "d4a527e4016a96f6bd14beaf63295fecca564aad8b836a42f15236fabee2511c",
  "2026-07": "2904d24f5b113751cf2dc58995e52779f137f4d9f4a65639acd1ec98ddfc15f5",
};
const out = path.join(__dirname, "..", "results", "windowcap-transfer.json");
const size = 10000,
  cap = 100,
  days = 14,
  permutations = 8;
const modes = ["round", "registration", "fresh", "unseen"];
const sha = (data) => createHash("sha256").update(data).digest("hex");
const has = (mask, d) => Boolean(mask & (1 << d));
const digest = "d726eed0f903678aa69a39bb895f296945ea206d684e52c4acbf516372bbf0ad";
const ids = Array.from({ length: size }, (_, i) => i + 1);

// June has no day 1 and too few records on day 2. Its separate exploratory
// sample starts on day 3 and includes the completely absent June 17.
function june() {
  const month = "2026-06";
  const raw = fs.readFileSync(
    path.join(__dirname, "..", "artifacts", "prices-grocery", "pricecatcher_2026-06.csv"),
  );
  assert.equal(sha(raw), pins[month]);
  const counts = Array(17).fill(0),
    base = new Map(),
    chosen = new Map();
  let previous = 0;
  for (const row of raw.toString("utf8").trim().split(/\r?\n/).slice(1)) {
    const [stamp, shop, item, price] = row.split(",");
    const d = Number(stamp.slice(-2));
    assert.ok(stamp === month + "-" + String(d).padStart(2, "0") && d >= previous);
    if (d > 17) break;
    counts[d - 1]++;
    if (previous === 3 && d !== 3) {
      const order = [...base.keys()]
        .map((k) => [sha("twin-v1/" + month + "/" + k), k])
        .sort((a, b) => (a[0] < b[0] ? -1 : a[0] > b[0] ? 1 : 0));
      for (const [, k] of order.slice(0, size)) {
        const prices = new Int32Array(days + 1);
        prices[0] = base.get(k);
        chosen.set(k, prices);
      }
    }
    previous = d;
    const key = shop + "/" + item;
    assert.match(price, /^\d+(?:\.\d{1,2})?$/);
    const [whole, part = ""] = price.split(".");
    const value = Number(whole + part.padEnd(2, "0"));
    assert.ok(value > 0 && value < 2147483648);
    if (d === 3) {
      assert.ok(!base.has(key));
      base.set(key, value);
    } else if (chosen.has(key)) {
      const cells = chosen.get(key);
      assert.equal(cells[d - 3], 0);
      cells[d - 3] = value;
    }
  }
  assert.equal(
    counts.findIndex((n) => n >= size),
    2,
  );
  assert.deepEqual([counts[0], counts[1], counts[16], chosen.size], [0, 6701, 0, size]);
  const lines = [...chosen.values()],
    baseline = csv(lines, 0),
    bytes = Buffer.alloc(size * 6);
  for (let d = 1; d <= days; d++) {
    if (!counts[d + 2]) {
      assert.ok(lines.every((row) => !row[d]));
      continue;
    }
    const { rows } = compare(baseline, csv(lines, d), "MYR");
    assert.equal(rows.length, size);
    for (const result of rows) {
      const i = result.before - 1,
        r = lines[i],
        pos = 6 * i;
      assert.equal(
        result.kind,
        !r[d] ? "missing" : r[d] < r[0] ? "drop" : r[d] === r[0] ? "same" : "up",
      );
      for (const [offset, on] of [
        [0, r[d]],
        [2, result.kind === "drop"],
        [4, r[d] && r[d] < r[d - 1]],
      ]) {
        if (on)
          bytes.writeUInt16LE(bytes.readUInt16LE(pos + offset) | (1 << (d - 1)), pos + offset);
      }
    }
  }
  return { initial: base.size, counts, flags: deflateSync(bytes, { level: 9 }).toString("base64") };
}

function capture() {
  return {
    "2025-01": extract("2025-01", pins["2025-01"]),
    "2026-06": june(),
    "2026-07": extract("2026-07", pins["2026-07"]),
  };
}

function order(month, seed) {
  if (seed === 0) return [...ids];
  return ids
    .map((id) => [sha("windowcap-transfer/v1/" + month + "/" + seed + "/" + id), id])
    .sort((a, b) => (a[0] < b[0] ? -1 : a[0] > b[0] ? 1 : 0))
    .map(([, id]) => id);
}

function run(rows, approved, mode, limit = cap, length = days) {
  assert.ok(modes.includes(mode));
  const tasks = queue(approved),
    all = new Set(approved),
    ever = new Set();
  let previous = new Set(),
    checks = 0,
    missing = 0;
  const found = new Int16Array(rows.length).fill(-1);
  for (let d = 0; d < length; d++) {
    const eligible = new Set();
    for (const id of all) {
      if (found[id - 1] < 0 && has(rows[id - 1].lower, d)) eligible.add(id);
    }
    const picks =
      mode === "round"
        ? tasks.choose(all, limit)
        : mode === "registration"
          ? tasks.choose(eligible, limit)
          : tasks.prioritize(eligible, limit, mode === "fresh" ? previous : ever);
    assert.ok(picks.length <= limit && new Set(picks).size === picks.length);
    for (const id of picks) {
      assert.equal(found[id - 1], -1);
      checks++;
      if (!has(rows[id - 1].seen, d)) missing++;
      if (eligible.has(id)) {
        found[id - 1] = d;
        assert.ok(tasks.remove(id));
      }
    }
    // Every observed low counts, even if no check remained. An absent observation
    // clears the one-day memory, never the cumulative history.
    previous = eligible;
    if (mode === "unseen") for (const id of eligible) ever.add(id);
  }
  return { found, checks, missing };
}

// Event labels are computed separately and are never passed to the queue.
function classify(row, n = days) {
  const path = Array.from({ length: n }, (_, i) =>
    !has(row.seen, i) ? "?" : has(row.lower, i) ? "L" : "N",
  ).join("");
  const start = path.indexOf("L");
  let end = start;
  if (start !== -1) while (path[end] === "L") end++;
  const low = start !== -1;
  const closed = low && path[end] === "N" && !path.slice(0, start).includes("?");
  return {
    low,
    closed,
    start,
    end,
    one: closed && end === start + 1,
    nextReturn: low && path[start + 1] === "N",
    gapFirst: low && path[start - 1] === "?",
    priorGap: low && path.slice(0, start).includes("?"),
    gapAtEnd: low && path[end] === "?",
    censored: low && end === n,
    withGap: path.includes("?"),
  };
}

function flags(event, d) {
  const any = d >= 0;
  const within = any && event.closed && d >= event.start && d < event.end;
  return {
    any,
    within,
    same: within && d === event.start,
    one: within && event.one,
    nextReturn: any && event.nextReturn && d === event.start,
    gapSame: any && event.gapFirst && d === event.start,
  };
}

function score(events, data, fresh) {
  const result = { checks: data.checks, missing: data.missing };
  const gain = {},
    loss = {};
  for (const [i, event] of events.entries()) {
    const hit = flags(event, data.found[i]),
      reference = flags(event, fresh.found[i]);
    for (const k of Object.keys(hit)) {
      result[k] = (result[k] || 0) + Number(hit[k]);
      gain[k] = (gain[k] || 0) + Number(hit[k] && !reference[k]);
      loss[k] = (loss[k] || 0) + Number(!hit[k] && reference[k]);
    }
  }
  assert.ok(
    result.one <= result.same &&
      result.one <= result.nextReturn &&
      result.same <= result.within &&
      result.within <= result.any &&
      result.any <= result.checks - result.missing,
  );
  return { ...result, gain, loss };
}

function verifyPicks(rows, approved, mode, data) {
  // Cross-check every selected day against the separate index-based worker.
  const ordered = approved.map((id) => rows[id - 1]);
  const reference = replay(ordered, mode, cap);
  assert.equal(reference.checks, data.checks);
  assert.equal(reference.missing, data.missing);
  for (const [j, id] of approved.entries()) assert.equal(reference.found[j], data.found[id - 1]);
}

function study(month, rows) {
  assert.equal(rows.length, size);
  const events = rows.map((r) => classify(r));
  for (const [i, e] of events.entries()) {
    const r = rows[i];
    assert.ok(
      e.closed === r.closed && (e.low ? e.start === r.start && e.end === r.end : r.start === days),
    );
  }
  const counts = {};
  for (const k of [
    "low",
    "closed",
    "one",
    "nextReturn",
    "gapFirst",
    "priorGap",
    "gapAtEnd",
    "censored",
    "withGap",
  ]) {
    counts[k] = events.filter((e) => e[k]).length;
  }
  const orders = [];
  for (let seed = 0; seed <= permutations; seed++) {
    const approved = order(month, seed);
    const fresh = run(rows, approved, "fresh");
    const trials = {};
    for (const mode of modes) {
      const data = mode === "fresh" ? fresh : run(rows, approved, mode);
      verifyPicks(rows, approved, mode, data);
      trials[mode] = score(events, data, fresh);
    }
    orders.push(trials);
  }
  const ranges = {};
  for (const mode of modes) {
    const range = {};
    for (const metric of [
      "checks",
      "missing",
      "any",
      "within",
      "same",
      "one",
      "nextReturn",
      "gapSame",
    ]) {
      const vals = orders.map((t) => t[mode][metric]);
      const vs = vals.map((v, i) => v - orders[i].fresh[metric]);
      range[metric] = {
        base: vals[0],
        min: Math.min(...vals),
        max: Math.max(...vals),
        total: vals.reduce((a, b) => a + b, 0),
        vsFresh: [
          vs.filter((v) => v > 0).length,
          vs.filter((v) => v === 0).length,
          vs.filter((v) => v < 0).length,
        ],
      };
    }
    ranges[mode] = range;
  }
  return { counts, orders, ranges };
}

function inspect(panels) {
  assert.deepEqual(Object.keys(panels), Object.keys(pins));
  const decoded = {},
    provenance = [];
  for (const [month, panel] of Object.entries(panels)) {
    const extra = month === "2026-06";
    assert.deepEqual(
      Object.keys(panel).sort(),
      extra ? ["counts", "flags", "initial"] : ["flags", "initial"],
    );
    const data = unpack(panel);
    if (extra) {
      assert.equal(panel.counts.length, 17);
      assert.equal(panel.counts[0], 0);
      assert.ok(
        panel.counts[1] < size && panel.counts[2] === panel.initial && panel.counts[16] === 0,
      );
      assert.ok(data.series.every((row) => !has(row.seen, days - 1)));
    }
    provenance.push([month, pins[month], panel.initial, panel.counts ?? null, data.digest]);
    decoded[month] = data.series;
  }
  assert.equal(sha(JSON.stringify(provenance)), digest);
  return decoded;
}

function build(panels) {
  const decoded = inspect(panels),
    summary = {};
  for (const [month, panel] of Object.entries(panels)) {
    const extra = month === "2026-06";
    summary[month] = {
      scope: extra ? "exploratory_only" : "primary",
      start: extra ? 3 : 1,
      initial: panel.initial,
      ...study(month, decoded[month]),
    };
  }
  return {
    source: "https://data.gov.my/data-catalogue/pricecatcher",
    license: "CC BY 4.0",
    pins,
    days,
    cap,
    size,
    permutations,
    digest,
    primary: {
      "2025-01": summary["2025-01"],
      "2026-06": { scope: "unavailable", initial: 0 },
      "2026-07": summary["2026-07"],
    },
    exploratory: { "2026-06": summary["2026-06"] },
    panels,
  };
}

if (require.main === module) {
  const action = process.argv[2] || "--check";
  assert.ok(["--record", "--check", "--replay"].includes(action) && process.argv.length <= 3);
  const saved = action === "--record" ? null : JSON.parse(fs.readFileSync(out, "utf8"));
  const data = build(action === "--check" ? saved.panels : capture());
  if (action === "--record") {
    fs.writeFileSync(out, JSON.stringify(data, null, 2) + "\n");
  } else {
    if (action === "--replay") inspect(saved.panels);
    assert.deepEqual({ ...data, panels: null }, { ...saved, panels: null });
  }
  console.log("Transfer", data.digest);
}
module.exports = {
  run,
  classify,
  flags,
  score,
  order,
  inspect,
  build,
  study,
  verifyPicks,
  pins,
  out,
  digest,
};
