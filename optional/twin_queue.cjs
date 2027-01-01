"use strict";

// First-day enrollment, before looking at future missingness. All data are local.
// Source prices -> synthetic single-option shop rows -> real Twin comparison.
// The offline results contain only bitsets in shuffled order and aggregate counts.
const fs = require("node:fs");
const path = require("node:path");
const { createHash } = require("node:crypto");
const { deflateSync, inflateSync } = require("node:zlib");
const assert = require("node:assert/strict");
const { compare } = require("../tools/twin.js");
const { queue } = require("../tools/twin_agent.cjs");
const root = path.join(__dirname, "..");
const file = path.join(root, "results/twin-queue.json");
const pins = {
  "2025-07": "703c963b67a395aabf6949341d885513dc5491da292a6dc347aa26e6289b7a07",
  "2026-08": "98b66ef52a0d7833270e4ae4a83a8b61bf0a011fc940226c27cb6bc3733860d2",
  "2026-11": "254a8d5f5ffba19cfe6dd5547eb0410e725f253fc22e1b8951cf73265617f1f8",
};
const size = 10000,
  days = 14;
const sha = (s) => createHash("sha256").update(s).digest("hex");
const ids = Array.from({ length: size }, (_, i) => i + 1);
const maskDigest = "db329e6087c321529b2ceb4f4bb436ff216a95fce3c119d11454b0f1559427a1";

function source(month, digest) {
  assert.match(month, /^20\d{2}-(0[1-9]|1[0-2])$/);
  const raw = fs.readFileSync(
    path.join(root, "artifacts/prices-grocery/pricecatcher_" + month + ".csv"),
  );
  assert.equal(sha(raw), digest);
  const base = new Map(),
    chosen = new Map();
  let previous = 0;
  for (const line of raw.toString("utf8").trim().split(/\r?\n/).slice(1)) {
    const [stamp, shop, item, price] = line.split(",");
    const day = Number(stamp.slice(-2));
    assert.equal(stamp.slice(0, 7), month);
    assert.ok(day >= previous);
    if (day > days + 1) break;
    if (previous === 1 && day !== 1) {
      const sample = [...base.keys()]
        .map((k) => [sha("twin-v1/" + month + "/" + k), k])
        .sort((a, b) => (a[0] < b[0] ? -1 : a[0] > b[0] ? 1 : 0));
      for (const [, k] of sample.slice(0, size)) {
        const series = new Int32Array(days + 1);
        series[0] = base.get(k);
        chosen.set(k, series);
      }
    }
    previous = day;
    const key = shop + "/" + item;
    assert.match(price, /^\d+(?:\.\d{1,2})?$/);
    const [whole, part = ""] = price.split(".");
    const cents = Number(whole + part.padEnd(2, "0"));
    assert.ok(cents > 0 && cents < 2147483648);
    if (day === 1) {
      assert.ok(!base.has(key));
      base.set(key, cents);
    } else if (chosen.has(key)) {
      const cells = chosen.get(key);
      assert.equal(cells[day - 1], 0);
      cells[day - 1] = cents;
    }
  }
  assert.equal(chosen.size, size);
  assert.equal(previous, days + 1);
  return { initial: base.size, lines: [...chosen.values()] };
}

function csv(lines, day) {
  const heading =
    "URL handle,SKU,Option1 name,Option1 value,Price,Compare-at price,Status,Published on online store,Inventory tracker,Inventory quantity";
  const records = [heading];
  // Reverse the ordering on alternating days to catch accidental line joins.
  for (let j = 0; j < lines.length; j++) {
    const i = day % 2 ? lines.length - j - 1 : j;
    const p = lines[i][day];
    if (!p) continue;
    const amount = Math.floor(p / 100) + "." + String(p % 100).padStart(2, "0");
    records.push(`shop-item-${i},row-${i},Title,Default Title,${amount},,active,true,shopify,1`);
  }
  return records.join("\n");
}

function extract(month, digest = pins[month]) {
  const { initial, lines } = source(month, digest);
  const bytes = Buffer.alloc(6 * size);
  const first = csv(lines, 0);
  for (let d = 1; d <= days; d++) {
    const b = 1 << (d - 1);
    const { rows } = compare(first, csv(lines, d), "MYR");
    assert.equal(rows.length, size);
    for (const row of rows) {
      const i = row.before - 1,
        a = lines[i],
        pos = i * 6;
      assert.equal(row.kind, !a[d] ? "missing" : a[d] < a[0] ? "drop" : a[d] > a[0] ? "up" : "same");
      for (const [offset, flag] of [
        [0, !!a[d]],
        [2, row.kind === "drop"],
        [4, a[d] && a[d] < a[d - 1]],
      ]) {
        if (flag) bytes.writeUInt16LE(bytes.readUInt16LE(pos + offset) | b, pos + offset);
      }
    }
  }
  return { initial, flags: deflateSync(bytes, { level: 9 }).toString("base64") };
}

function unpack(raw) {
  const bytes = inflateSync(Buffer.from(raw.flags, "base64"), { maxOutputLength: size * 6 });
  assert.equal(bytes.length, 6 * size);
  const series = ids.map((id) => {
    const pos = (id - 1) * 6;
    const seen = bytes.readUInt16LE(pos),
      lower = bytes.readUInt16LE(pos + 2);
    const down = bytes.readUInt16LE(pos + 4);
    assert.ok(seen < 1 << days && !(lower & ~seen) && !(down & ~seen));
    assert.ok(!(down & ~((seen << 1) | 1)));
    assert.ok(!(lower & ~(lower << 1) & ((seen << 1) | 1) & ~down));
    let start = 0,
      end = 0;
    while (start < days && !((lower >> start) & 1)) start++;
    end = start;
    while (end < days && (lower >> end) & 1) end++;
    const closed = end < days && (seen & ((2 << end) - 1)) === (2 << end) - 1;
    return { seen, down, lower, start, end, closed };
  });
  return { series, digest: sha(bytes) };
}

function trial(series, cap, mode, reviewFailure = false) {
  const order = series.map((_, i) => i + 1);
  let previous = new Set();
  const watch = queue(order),
    all = new Set(order);
  const hit = new Map(),
    tried = new Set();
  let checks = 0,
    missing = 0,
    retries = 0;
  for (let day = 0; day < days; day++) {
    const hints = new Set();
    for (const id of order) {
      const s = series[id - 1];
      let signal;
      switch (mode) {
        case "round":
          signal = -1;
          break;
        case "seen":
          signal = s.seen;
          break;
        case "yesterday":
          signal = s.down;
          break;
        case "late":
          signal = s.lower << 1;
          break;
        case "registration":
          signal = s.lower;
          break;
        case "unseen":
        case "fresh":
          signal = s.lower;
          break;
        default:
          throw new Error("unknown policy");
      }
      if ((signal >> day) & 1) hints.add(id);
    }
    const picks =
      mode === "fresh" || mode === "unseen"
        ? watch.prioritize(hints, cap, previous)
        : watch.choose(hints, cap);
    if (mode === "unseen") {
      for (const id of hints) previous.add(id);
    } else previous = hints;
    assert.ok(picks.length <= cap && new Set(picks).size === picks.length);
    for (const id of picks) {
      assert.ok(all.has(id) && !hit.has(id));
      checks++;
      const row = series[id - 1];
      if (!((row.seen >> day) & 1)) missing++;
      if (!((row.lower >> day) & 1)) continue;
      // Stress test only. Every fourth registration fails its first qualifying recheck.
      if (reviewFailure && id % 4 === 0 && !tried.has(id)) {
        tried.add(id);
        retries++;
        continue;
      }
      hit.set(id, day);
      watch.remove(id);
    }
  }
  let same = 0,
    within = 0,
    one = 0;
  series.forEach((r, i) => {
    if (!r.closed) return;
    const d = hit.get(i + 1);
    if (d === r.start) same++;
    if (d < r.end) {
      within++;
      if (r.end - r.start === 1) one++;
    }
  });
  return { checks, missing, failed: retries, any: hit.size, same, within, one };
}

function summarize(series) {
  const n = (f) => series.filter(f).length;
  const report = {
    with_gap: n((s) => s.seen !== (1 << days) - 1),
    lower: n((s) => s.lower),
    closed: n((s) => s.closed),
    one: n((s) => s.closed && s.end - s.start === 1),
    runs: {},
  };
  for (const cap of [100, 1000, 10000]) {
    const rows = (report.runs[cap] = {});
    for (const mode of ["round", "seen", "yesterday", "late", "registration", "fresh", "unseen"]) {
      rows[mode] = trial(series, cap, mode);
      rows[mode + "_retry"] = trial(series, cap, mode, true);
    }
  }
  for (const mode of ["round", "seen", "yesterday", "registration", "fresh", "unseen"]) {
    assert.equal(report.runs[size][mode].within, report.closed);
  }
  return report;
}

function build(panels) {
  assert.deepEqual(Object.keys(panels), Object.keys(pins));
  const results = {},
    digests = [];
  for (const [month, data] of Object.entries(panels)) {
    const { series, digest } = unpack(data);
    results[month] = summarize(series);
    digests.push([month, data.initial, digest]);
  }
  return {
    source: "https://data.gov.my/data-catalogue/pricecatcher",
    license: "CC BY 4.0",
    days,
    size,
    pins,
    digest: sha(JSON.stringify(digests)),
    results,
    panels,
  };
}

if (require.main === module) {
  const option = process.argv[2] || "--check";
  assert.ok(["--record", "--replay", "--check"].includes(option));
  const panels =
    option === "--check"
      ? JSON.parse(fs.readFileSync(file, "utf8")).panels
      : Object.fromEntries(Object.keys(pins).map((m) => [m, extract(m)]));
  const out = build(panels);
  if (option === "--record") {
    assert.equal(out.digest, maskDigest);
    fs.writeFileSync(file, JSON.stringify(out, null, 2) + "\n");
  } else {
    assert.equal(out.digest, maskDigest);
    const expected = JSON.parse(fs.readFileSync(file, "utf8"));
    assert.deepEqual({ ...out, panels: null }, { ...expected, panels: null });
    if (option === "--replay") assert.equal(build(expected.panels).digest, maskDigest);
  }
  console.log("Queue checks", out.digest);
}
module.exports = { csv, extract, trial, unpack, summarize, source, pins };
