"use strict";

// Local day-one shop statistics only. Anonymous masks retain a month-local
// shop group for coalescing policy reads, never source shop/item identifiers.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { createHash } = require("node:crypto");
const { deflateSync, inflateSync } = require("node:zlib");
const { source, pins: original } = require("./twin_queue.cjs");
const { pins: additional } = require("./windowcap_transfer.cjs");
const { queue } = require("../tools/twin_agent.cjs");
const { rule } = require("../tools/patience.js");
const { order } = require("./patience_target.cjs");
const root = path.join(__dirname, "..");
const out = path.join(root, "results/postage-history.json");
const months = ["2025-07", "2026-08", "2026-11", "2025-01", "2026-07"];
const pins = Object.fromEntries(months.map((m) => [m, original[m] || additional[m]]));
const size = 10000,
  days = 14;
const lowerDays = [3, 6, 9, 12],
  missingDays = [3, 7, 11];
const asMask = (dates) => dates.reduce((v, d) => v | (1 << (d - 1)), 0);
const lowerMask = asMask(lowerDays),
  missingMask = asMask(missingDays);
const arms = [
  "price",
  "lastFailed",
  "current",
  "itemChanged",
  "shopChanged",
  "missingZero",
  "missingKeep",
];
const fields = [
  "shop",
  "seen",
  "changed",
  "paid",
  "relaxed",
  "price10",
  "fee10",
  "price20",
  "fee20",
];
const stride = fields.length * 2;
const range = (n) => Array.from({ length: n }, (_, i) => i);
const has = (mask, d) => Boolean(mask & (1 << d));
const sha = (x) => createHash("sha256").update(x).digest("hex");
const pin = "360001ceb4f1533ba46d26e3a5b2350780e77288e87bc51fc45e18f2b24aff62";
const money = (n) => Math.floor(n / 100) + "." + String(n % 100).padStart(2, "0");

function policy(prices) {
  assert.ok(prices.length && prices.every((p) => Number.isSafeInteger(p) && p > 0));
  const sorted = prices.slice().sort((a, b) => a - b);
  const mid = Math.floor((sorted[(prices.length - 1) >> 1] + sorted[prices.length >> 1]) / 2);
  return {
    mid,
    fee: Math.max(1, Math.floor((mid + 5) / 10)),
    standard: Math.ceil((3 * mid) / 2),
    special: Math.ceil((3 * mid) / 4),
  };
}

// The previous sample extractor intentionally discards shop identifiers.
// Rebuild its day-one ordering and statistic, then discard all identifiers.
function dayOne(month, raw) {
  assert.equal(sha(raw), pins[month]);
  const shops = new Map(),
    ranked = [];
  let pos = raw.indexOf(10) + 1;
  while (pos < raw.length) {
    const stop = raw.indexOf(10, pos);
    const [when, shop, item, text] = raw
      .toString("utf8", pos, stop < 0 ? raw.length : stop)
      .trim()
      .split(",");
    if (when !== month + "-01") break;
    assert.match(text, /^\d+(?:\.\d{1,2})?$/);
    const [whole, fraction = ""] = text.split(".");
    const initial = Number(whole + fraction.padEnd(2, "0"));
    if (!shops.has(shop)) shops.set(shop, []);
    shops.get(shop).push(initial);
    ranked.push({ shop, initial, rank: sha("twin-v1/" + month + "/" + shop + "/" + item) });
    if (stop < 0) break;
    pos = stop + 1;
  }
  ranked.sort((a, b) => (a.rank < b.rank ? -1 : a.rank > b.rank ? 1 : 0));
  const groups = new Map();
  const chosen = ranked.slice(0, size).map(({ shop, initial }) => {
    if (!groups.has(shop)) groups.set(shop, { shop: groups.size, ...policy(shops.get(shop)) });
    return { initial, ...groups.get(shop) };
  });
  return { chosen, initial: ranked.length };
}

function encode(prices, tariff) {
  assert.equal(prices.length, days + 1);
  assert.equal(prices[0], tariff.initial);
  const row = Object.fromEntries(fields.map((f) => [f, 0]));
  row.shop = tariff.shop;
  const goals = [10, 20].map((p) => {
    const ceiling = Math.floor((prices[0] * (100 - p)) / 100);
    return { p, ceiling, bound: rule("MYR", { ceiling: money(ceiling) }) };
  });
  const feeText = money(tariff.fee);
  let previous = prices[0];
  for (let d = 0; d < days; d++) {
    const price = prices[d + 1],
      b = 1 << d;
    if (!price) continue;
    row.seen |= b;
    if (price !== previous) row.changed |= b;
    previous = price;
    if (price < tariff.standard) row.paid |= b;
    if (price < tariff.special) row.relaxed |= b;
    if (price >= prices[0]) continue;
    const text = money(price);
    for (const { p, ceiling, bound } of goals) {
      const affordable = bound.permits(text),
        withFee = bound.permitsAt(text, feeText);
      assert.equal(affordable, price <= ceiling);
      assert.equal(withFee, price + tariff.fee <= ceiling);
      if (affordable) row["price" + p] |= b;
      if (withFee) row["fee" + p] |= b;
    }
  }
  return row;
}

function extract(month) {
  const { initial, lines } = source(month, pins[month]);
  const raw = fs.readFileSync(
    path.join(root, "artifacts/prices-grocery", "pricecatcher_" + month + ".csv"),
  );
  const mapping = dayOne(month, raw);
  assert.equal(initial, mapping.initial);
  const bytes = Buffer.alloc(size * stride);
  mapping.chosen.forEach((policy, i) => {
    const row = encode(lines[i], policy);
    fields.forEach((k, j) => bytes.writeUInt16LE(row[k], stride * i + 2 * j));
  });
  return deflateSync(bytes, { level: 9 }).toString("base64");
}
const capture = () => Object.fromEntries(months.map((m) => [m, extract(m)]));
function unpack(panels) {
  assert.deepEqual(Object.keys(panels), months);
  const data = {},
    hashes = [];
  for (const m of months) {
    const raw = inflateSync(Buffer.from(panels[m], "base64"), { maxOutputLength: size * stride });
    assert.equal(raw.length, size * stride);
    hashes.push([m, pins[m], sha(raw)]);
    data[m] = range(size).map((i) => {
      const row = Object.fromEntries(
        fields.map((k, j) => [k, raw.readUInt16LE(stride * i + 2 * j)]),
      );
      assert.ok(row.shop <= i && row.seen < 1 << days);
      for (const k of fields.slice(2)) assert.equal(row[k] & ~row.seen, 0);
      assert.equal(
        (row.relaxed & ~row.paid) |
          (row.price20 & ~row.price10) |
          (row.fee20 & ~row.fee10) |
          (row.fee10 & ~row.price10) |
          (row.fee20 & ~row.price20),
        0,
      );
      return row;
    });
  }
  assert.equal(sha(JSON.stringify(hashes)), pin);
  return data;
}

// The daily scheduler receives no event labels. A shop flag is 0 when
// unknown, 1 for normal terms and 2 for a reduced free-shipping threshold.
function simulate(rows, p, change, cap, mode, approved) {
  assert.ok(arms.includes(mode) && [10, 20].includes(p));
  const queueOrder = approved ?? range(rows.length).map((i) => i + 1),
    watch = queue(queueOrder),
    ever = new Set();
  const found = new Int16Array(rows.length).fill(-1);
  const allowed = new Uint16Array(rows.length);
  const status = new Uint8Array(rows.length),
    failed = new Uint8Array(rows.length);
  const ask = mode !== "price" && mode !== "lastFailed";
  const trigger = mode === "itemChanged" || mode === "shopChanged";
  const byItem = mode === "itemChanged";
  const fallback = mode === "missingZero" || mode === "missingKeep";
  let checks = 0,
    reads = 0,
    unavailable = 0;
  const priceKey = "price" + p,
    feeKey = "fee" + p;
  for (let d = 0; d < days; d++) {
    const today = change && has(lowerMask, d) ? 2 : 1;
    const missing = fallback && has(missingMask, d);
    const pool = [],
      shops = new Set();
    for (let i = 0; i < rows.length; i++) {
      if (found[i] !== -1 || !has(rows[i][priceKey], d)) continue;
      const r = rows[i];
      pool.push(i);
      if (ask && (!trigger || has(r.changed, d))) {
        shops.add(r.shop);
        if (byItem) status[i] = today;
      }
    }
    reads += shops.size;
    if (missing) unavailable += shops.size;
    if (!byItem)
      for (const id of shops) {
        if (!missing) status[id] = today;
        else if (mode === "missingZero") status[id] = 0;
      }
    const eligible = new Set();
    for (const i of pool) {
      const r = rows[i];
      const state = status[byItem ? i : r.shop];
      const expectFee =
        mode === "lastFailed"
          ? failed[i]
          : state === 2
            ? has(r.relaxed, d)
            : state === 1 && has(r.paid, d);
      if (expectFee && !has(r[feeKey], d)) continue;
      eligible.add(i + 1);
      allowed[i] |= 1 << d;
    }
    const selected = watch.prioritize(eligible, cap, ever);
    assert.ok(selected.length <= cap);
    for (const id of eligible) ever.add(id);
    for (const id of selected) {
      checks++;
      const i = id - 1,
        r = rows[i];
      assert.ok(found[i] < 0 && eligible.has(id));
      const charged = has(today === 2 ? r.relaxed : r.paid, d);
      if (charged && !has(r[feeKey], d)) {
        // A failed checkout can only be caused by this shop's flat rate.
        failed[i] = 1;
      } else {
        found[i] = d;
        assert.ok(watch.remove(id));
      }
    }
  }
  return { found, allowed, checks, reads, unavailable };
}

function classify(row, p, change) {
  const price = row["price" + p],
    plus = row["fee" + p];
  const paid = change ? (row.paid & ~lowerMask) | (row.relaxed & lowerMask) : row.paid;
  const truth = plus | (price & ~paid);
  let first = 0;
  while (first < days && !has(truth, first)) first++;
  let end = first;
  while (end < days && has(truth, end)) end++;
  const loose = end < days && has(row.seen, end);
  const closed = loose && !(~row.seen & ((1 << first) - 1));
  // The earlier public price was observed and unchanged. With yesterday's
  // shipping rule, today's price would still miss the requested ceiling.
  const only =
    first > 0 &&
    first < days &&
    has(row.seen, first - 1) &&
    !has(row.changed, first) &&
    has(paid, first - 1) &&
    !has(paid, first) &&
    !has(plus, first);
  if (only) assert.ok(change && has(lowerMask, first) && has(row.paid, first));
  return { truth, first, end, loose, closed, one: closed && end === first + 1, only };
}
const labels = ["any", "within", "one", "withGap", "onlySame", "onlyWithin", "onlyOne"];
function hits(e, d) {
  if (d < 0 || d === days) return 0;
  assert.ok(has(e.truth, d));
  const within = e.closed && d < e.end;
  return (
    1 |
    (within ? 2 : 0) |
    (within && e.one ? 4 : 0) |
    (e.loose && d < e.end ? 8 : 0) |
    (e.only && d === e.first ? 16 : 0) |
    (e.only && within ? 32 : 0) |
    (e.only && within && e.one ? 64 : 0)
  );
}
const toCounts = (array) => Object.fromEntries(labels.map((k, i) => [k, array[i]]));
function score(events, trial, reference) {
  const counts = labels.map(() => 0),
    gain = labels.map(() => 0),
    loss = labels.map(() => 0);
  let hidden = 0,
    hiddenOnly = 0;
  events.forEach((e, i) => {
    const a = hits(e, trial.found[i]),
      b = hits(e, reference.found[i]);
    for (let j = 0; j < labels.length; j++) {
      if (has(a, j)) counts[j]++;
      if (has(a & ~b, j)) gain[j]++;
      if (has(b & ~a, j)) loss[j]++;
    }
    if (e.first < days && !has(trial.allowed[i], e.first)) {
      hidden++;
      if (e.only) hiddenOnly++;
    }
  });
  const { checks, reads, unavailable } = trial;
  return {
    checks,
    reads,
    unavailable,
    rejected: checks - counts[0],
    ...toCounts(counts),
    hidden,
    hiddenOnly,
    gain: toCounts(gain),
    loss: toCounts(loss),
  };
}
function cell(rows, p, change, cap) {
  const events = rows.map((r) => classify(r, p, change));
  const count = labels.map(() => 0);
  for (const e of events) {
    const mask = hits(e, e.first);
    for (let j = 0; j < count.length; j++) if (has(mask, j)) count[j]++;
  }
  const reference = simulate(rows, p, change, cap, "price");
  const direct = simulate(rows, p, change, cap, "current");
  const runs = {},
    vsDaily = {};
  for (const mode of arms) {
    const trial =
      mode === "price"
        ? reference
        : mode === "current"
          ? direct
          : simulate(rows, p, change, cap, mode);
    const s = score(events, trial, reference);
    assert.ok(s.checks <= cap * days && s.rejected >= 0);
    if (mode === "current") assert.equal(s.rejected, 0);
    if (["price", "current", "missingZero"].includes(mode)) assert.equal(s.hidden, 0);
    if (!change && ["itemChanged", "shopChanged"].includes(mode))
      assert.deepEqual(trial.found, direct.found);
    if (mode !== "current") {
      const { gain, loss } = score(events, trial, direct);
      vsDaily[mode] = { gain, loss };
    }
    runs[mode] = s;
  }
  return { counts: toCounts(count), runs, vsDaily };
}
function pool(rows) {
  if (typeof rows[0] === "number") return rows.reduce((a, b) => a + b, 0);
  return Object.fromEntries(Object.keys(rows[0]).map((k) => [k, pool(rows.map((r) => r[k]))]));
}
// Secondary sensitivity only: use all eight existing target-study seeds
// after seeing the original order, never for selecting a winning setup.
function orderCheck(data) {
  return range(8).map((i) => {
    const seed = i + 1;
    const parts = months.map((m) => {
      const rows = data[m],
        approved = order(m, seed);
      const events = rows.map((r) => classify(r, 10, true));
      const a = simulate(rows, 10, true, 100, "price", approved);
      const b = simulate(rows, 10, true, 100, "current", approved);
      function compact(trial) {
        const { checks, reads, within, one, onlySame, onlyOne } = score(events, trial, a);
        return { checks, reads, within, one, onlySame, onlyOne };
      }
      return { price: compact(a), current: compact(b) };
    });
    return { seed, ...pool(parts) };
  });
}
function build(panels) {
  const data = unpack(panels),
    cells = {};
  for (const p of [10, 20])
    for (const change of [false, true])
      for (const cap of [100, 1000]) {
        const key = [p, change ? "relaxed" : "fixed", cap].join("_");
        const monthly = Object.fromEntries(months.map((m) => [m, cell(data[m], p, change, cap)]));
        cells[key] = {
          monthly,
          all: pool(Object.values(monthly)),
          original: pool(months.slice(0, 3).map((m) => monthly[m])),
          additional: pool(months.slice(3).map((m) => monthly[m])),
        };
      }
  const groups = Object.fromEntries(
    months.map((m) => [m, new Set(data[m].map((r) => r.shop)).size]),
  );
  return {
    source: "https://data.gov.my/data-catalogue/pricecatcher",
    license: "CC BY 4.0",
    days,
    size,
    groups,
    pins,
    pin,
    lowerDays,
    missingDays,
    sensitivity: orderCheck(data),
    cells,
    panels,
  };
}
if (require.main === module) {
  const cmd = process.argv[2] ?? "--check";
  assert.ok(process.argv.length <= 3 && ["--record", "--replay", "--check"].includes(cmd));
  const old = cmd === "--record" ? null : JSON.parse(fs.readFileSync(out));
  const data = build(cmd === "--check" ? old.panels : capture());
  if (cmd === "--record") fs.writeFileSync(out, JSON.stringify(data, null, 2) + "\n");
  else {
    if (cmd === "--replay") unpack(old.panels);
    assert.deepEqual({ ...data, panels: null }, { ...old, panels: null });
  }
  for (const [key, v] of Object.entries(data.cells))
    console.log(
      key,
      v.all.counts.onlySame,
      arms.map((m) => v.all.runs[m].onlySame),
    );
}
module.exports = { out, policy, encode, classify, unpack, capture, simulate, score, cell, build };
