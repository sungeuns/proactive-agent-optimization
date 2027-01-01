"use strict";

// Local PriceCatcher observations. All policies and caps are synthetic.
// The saved input is only a set of 14-bit predicates per registration.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { createHash } = require("node:crypto");
const { inflateSync, deflateSync } = require("node:zlib");
const { source, pins: base } = require("./twin_queue.cjs");
const { pins: additional } = require("./windowcap_transfer.cjs");
const { policy } = require("./postage_history.cjs");
const { queue } = require("../tools/twin_agent.cjs");
const root = path.join(__dirname, "..");
const out = path.join(root, "results/voucher-history.json");
const months = ["2025-07", "2026-08", "2026-11", "2025-01", "2026-07"];
const pins = Object.fromEntries(months.map((m) => [m, base[m] || additional[m]]));
const days = 14,
  size = 10000,
  dates = [3, 4, 6, 9, 10, 12, 13];
const active = dates.reduce((v, d) => v | (1 << (d - 1)), 0);
const amounts = ["half", "equal", "double"];
const goals = [10, 20];
const modes = ["price", "net", "unchanged", "reprice"];
const range = (n) => Array.from({ length: n }, (_, i) => i);
const has = (m, d) => Boolean(m & (1 << d));
const sha = (x) => createHash("sha256").update(x).digest("hex");
const pin = "b6cb58e3dc6b309431885f1994d8e303d3f3de0adf5e14516d7f92fae0ee8d9c";
const stride = 2 * (6 + 3 * 10);

function tariffs(month, initial) {
  const raw = fs.readFileSync(
    path.join(root, "artifacts/prices-grocery/pricecatcher_" + month + ".csv"),
  );
  assert.equal(sha(raw), pins[month]);
  // Match the exact enrollment keys, doing no joins on future rows.
  const products = [],
    shops = new Map();
  let begin = raw.indexOf(10) + 1;
  while (begin < raw.length) {
    const end = raw.indexOf(10, begin);
    const [stamp, shop, item, text] = raw
      .toString("utf8", begin, end < 0 ? raw.length : end)
      .trim()
      .split(",");
    if (stamp !== month + "-01") break;
    const [whole, decimal = ""] = text.split(".");
    const price = Number(whole + decimal.padEnd(2, "0"));
    if (!shops.has(shop)) shops.set(shop, []);
    shops.get(shop).push(price);
    products.push({ price, shop, rank: sha("twin-v1/" + month + "/" + shop + "/" + item) });
    if (end < 0) break;
    begin = end + 1;
  }
  assert.equal(products.length, initial);
  const rates = new Map([...shops].map(([k, v]) => [k, policy(v)]));
  products.sort((a, b) => (a.rank < b.rank ? -1 : a.rank > b.rank ? 1 : 0));
  return products.slice(0, size).map(({ price, shop }) => ({ initial: price, ...rates.get(shop) }));
}

function amountsAt(fee) {
  return [Math.ceil(fee / 2), fee, 2 * fee];
}
function quote(price, amount, threshold, fee) {
  assert.ok(amount > 0 && amount <= price);
  const net = price - amount;
  const regular = price >= threshold ? 0 : fee;
  const plain = price + regular;
  const before = net + regular;
  const after = net + (net >= threshold ? 0 : fee);
  return { plain, net, before, after, lost: price >= threshold && net < threshold };
}

// Six common masks followed by ten per coupon size: usable, loss of free
// shipping, more expensive, tie, then net/before/after for the two ceilings.
const money = (n) => Math.floor(n / 100) + "." + String(n % 100).padStart(2, "0");
function encode(line, { initial, fee, standard }, checkTool = false) {
  assert.equal(line[0], initial);
  assert.equal(line.length, days + 1);
  const masks = Array(stride / 2).fill(0);
  const caps = goals.map((g) => Math.floor((initial * (100 - g)) / 100));
  const offers = amountsAt(fee);
  for (let d = 0; d < days; d++) {
    const p = line[d + 1],
      b = 1 << d;
    if (!p) continue;
    masks[0] |= b;
    if (p === line[d]) masks[1] |= b;
    const plain = p + (p < standard ? fee : 0);
    caps.forEach((cap, i) => {
      if (p <= cap) masks[2 + i * 2] |= b;
      if (plain <= cap) masks[3 + i * 2] |= b;
    });
    if (!(active & b)) continue;
    offers.forEach((amount, i) => {
      if (p < amount) return;
      const j = 6 + 10 * i;
      const q = quote(p, amount, standard, fee);
      masks[j] |= b;
      if (q.lost) masks[j + 1] |= b;
      if (q.after > plain) masks[j + 2] |= b;
      if (q.after === plain) masks[j + 3] |= b;
      caps.forEach((cap, k) => {
        if (checkTool) {
          const proof = require("../tools/voucher.js").quote({
            currency: "MYR",
            price: money(p),
            amount: money(amount),
            threshold: money(standard),
            fee: money(fee),
            ceiling: money(cap),
          });
          for (const field of ["plain", "before", "after"])
            assert.equal(proof[field], money(q[field]));
          assert.equal(proof.loss, q.after > q.plain);
          assert.equal(proof.beforeHit, q.before <= cap && q.before < q.plain);
          assert.equal(proof.afterHit, q.after <= cap && q.after < q.plain);
        }
        const offset = j + 4 + 3 * k;
        if (q.net <= cap) masks[offset] |= b;
        if (q.before <= cap && q.before < plain) masks[offset + 1] |= b;
        if (q.after <= cap && q.after < plain) masks[offset + 2] |= b;
      });
    });
  }
  return masks;
}
function extract(m) {
  const { lines, initial } = source(m, pins[m]);
  const conditions = tariffs(m, initial);
  const bytes = Buffer.alloc(size * stride);
  lines.forEach((line, i) =>
    encode(line, conditions[i], i % 100 === 0).forEach((mask, j) =>
      bytes.writeUInt16LE(mask, i * stride + 2 * j),
    ),
  );
  return deflateSync(bytes, { level: 9 }).toString("base64");
}
const capture = () => Object.fromEntries(months.map((m) => [m, extract(m)]));
function unpack(panels) {
  assert.deepEqual(Object.keys(panels), months);
  const data = {},
    hashes = [];
  for (const m of months) {
    const bytes = inflateSync(Buffer.from(panels[m], "base64"), { maxOutputLength: size * stride });
    assert.equal(bytes.length, size * stride);
    hashes.push([m, pins[m], sha(bytes)]);
    data[m] = range(size).map((i) => {
      const f = range(stride / 2).map((k) => bytes.readUInt16LE(i * stride + 2 * k));
      assert.ok(f[0] < 1 << days && !(f[1] & ~f[0]));
      for (const j of [6, 16, 26]) {
        assert.ok(!(f[j] & ~(active & f[0])) && !(f[j + 1] & ~f[j]));
        assert.ok(!((f[j + 2] | f[j + 3]) & ~f[j + 1]) && !(f[j + 2] & f[j + 3]));
        for (const k of [j + 4, j + 7]) {
          assert.ok(!(f[k] & ~f[j]) && !(f[k + 1] & ~f[k]) && !(f[k + 2] & ~f[k + 1]));
          assert.ok(!(f[k + 1] & ~f[k + 2] & ~f[j + 1]));
        }
      }
      return f;
    });
  }
  assert.equal(sha(JSON.stringify(hashes)), pin);
  return data;
}
const first = (mask) => (mask ? 31 - Math.clz32(mask & -mask) : days);
function count(mask) {
  let n = 0;
  while (mask) {
    n++;
    mask &= mask - 1;
  }
  return n;
}
function event(mask, f) {
  const start = first(mask);
  let end = start;
  while (end < days && has(mask, end)) end++;
  const closed = end < days && !(~f[0] & ((2 << end) - 1));
  const stationary = start < days && has(f[1], start) && !has(active, start - 1);
  const withdrawal = end < days && has(f[1], end) && !has(active, end);
  return { start, end, closed, stationary, withdrawal, one: closed && end === start + 1 };
}
function row(f, p, amount) {
  assert.ok(goals.includes(p) && amounts.includes(amount));
  const j = 6 + 10 * amounts.indexOf(amount),
    k = goals.indexOf(p),
    o = j + 4 + 3 * k;
  const usable = f[j],
    net = f[o],
    before = f[o + 1],
    after = f[o + 2],
    plain = f[3 + 2 * k];
  const r = {
    price: f[2 + 2 * k] & usable,
    net,
    unchanged: before,
    reprice: after,
    before,
    after,
    plain,
    events: { before: event(before, f), after: event(after, f) },
  };
  const enter = first(before),
    restored = enter < first(after);
  const allBefore = before | plain,
    allAfter = after | plain;
  r.volume = {
    couponDays: count(f[0] & active),
    validDays: count(usable),
    crossing: count(f[j + 1]),
    dearer: count(f[j + 2]),
    tie: count(f[j + 3]),
    stillLess: count(f[j + 1] & ~(f[j + 2] | f[j + 3])),
    beforeDays: count(before),
    afterDays: count(after),
    lostDays: count(before & ~after),
    newlyAffordableDays: count(before & ~after & ~plain),
    firstRestored: Number(restored),
    firstRestoredNew: Number(restored && !has(plain, enter)),
    firstRestoredStationary: Number(restored && r.events.before.stationary),
    onlyBefore: Number(before && !after),
    earlier: Number(restored && !!after),
    plainAny: Number(!!plain),
    allBefore: Number(!!allBefore),
    allAfter: Number(!!allAfter),
    newlyPossible: Number(!!allBefore && !allAfter),
    advanced: Number(first(allBefore) < first(allAfter) && !!allAfter),
  };
  return r;
}
function run(rows, mode, truth, cap) {
  assert.ok(modes.includes(mode) && ["after", "before"].includes(truth));
  const watch = queue(range(rows.length).map((i) => i + 1));
  const seen = new Set(),
    found = new Int16Array(rows.length).fill(-1);
  let checks = 0;
  for (let d = 0; d < days; d++) {
    if (!has(active, d)) continue;
    const candidates = new Set();
    for (let i = 0; i < rows.length; i++)
      if (found[i] < 0 && has(rows[i][mode], d)) candidates.add(i + 1);
    const selected = watch.prioritize(candidates, cap, seen);
    assert.ok(selected.length <= cap);
    for (const id of candidates) seen.add(id);
    for (const id of selected) {
      checks++;
      assert.ok(candidates.has(id) && found[id - 1] === -1);
      if (!has(rows[id - 1][truth], d)) continue;
      found[id - 1] = d;
      assert.ok(watch.remove(id));
    }
  }
  return { checks, found };
}
function hits(e, d) {
  const any = d >= 0 && d < days;
  const same = any && d === e.start;
  const within = any && e.closed && d >= e.start && d < e.end;
  return {
    any,
    same,
    within,
    one: within && e.one,
    stationary: same && e.stationary,
    withdrawn: within && e.withdrawal,
  };
}
function score(rows, setting, trial) {
  const totals = {};
  rows.forEach((r, i) => {
    const e = r.events[setting];
    const values = hits(e, trial ? trial.found[i] : e.start);
    for (const k in values) totals[k] = (totals[k] || 0) + Number(values[k]);
  });
  return trial ? { checks: trial.checks, failed: trial.checks - totals.any, ...totals } : totals;
}
// Compare both settings on the same "before" day and interval. The after
// condition is a subset, but the queue can spend the freed slot elsewhere.
function paired(rows, prior, next) {
  const gained = {},
    lost = {},
    both = {};
  let restoredSame = 0,
    restoredNew = 0,
    restoredStationary = 0;
  rows.forEach((r, i) => {
    const e = r.events.before;
    const a = hits(e, prior.found[i]),
      b = hits(e, next.found[i]);
    if (b.same && r.volume.firstRestored) {
      restoredSame++;
      restoredNew += r.volume.firstRestoredNew;
      restoredStationary += r.volume.firstRestoredStationary;
    }
    for (const k in a) {
      both[k] = (both[k] || 0) + Number(a[k] && b[k]);
      gained[k] = (gained[k] || 0) + Number(!a[k] && b[k]);
      lost[k] = (lost[k] || 0) + Number(a[k] && !b[k]);
    }
  });
  return { both, gained, lost, restoredSame, restoredNew, restoredStationary };
}
function pool(rows) {
  if (typeof rows[0] === "number") return rows.reduce((a, b) => a + b, 0);
  return Object.fromEntries(Object.keys(rows[0]).map((k) => [k, pool(rows.map((r) => r[k]))]));
}
function study(flags, p, amount) {
  const rows = flags.map((f) => row(f, p, amount));
  const volume = pool(rows.map((r) => r.volume));
  const counts = { after: score(rows, "after"), before: score(rows, "before") };
  assert.equal(volume.crossing, volume.dearer + volume.tie + volume.stillLess);
  assert.equal(volume.beforeDays, volume.afterDays + volume.lostDays);
  assert.equal(volume.firstRestored, volume.onlyBefore + volume.earlier);
  assert.equal(counts.before.any - counts.after.any, volume.onlyBefore);
  assert.equal(volume.allBefore - volume.allAfter, volume.newlyPossible);
  const result = { volume, counts };
  for (const cap of [100, 1000]) {
    const matched = {};
    const scores = {};
    for (const truth of ["after", "before"]) {
      const ideal = truth === "before" ? "unchanged" : "reprice";
      const runs = {};
      for (const mode of modes) {
        const trial = run(rows, mode, truth, cap);
        runs[mode] = score(rows, truth, trial);
        assert.ok(runs[mode].checks <= cap * dates.length);
        if (mode === ideal) {
          assert.equal(runs[mode].failed, 0);
          matched[truth] = trial;
        }
      }
      scores[truth] = runs;
    }
    result[cap] = { scores, switch: paired(rows, matched.after, matched.before) };
  }
  return result;
}
function build(panels) {
  const data = unpack(panels),
    cells = {};
  for (const p of goals)
    for (const a of amounts) {
      const monthly = Object.fromEntries(months.map((m) => [m, study(data[m], p, a)]));
      const all = pool(Object.values(monthly));
      cells[p + "_" + a] = {
        all,
        original: pool(months.slice(0, 3).map((m) => monthly[m])),
        additional: pool(months.slice(3).map((m) => monthly[m])),
        monthly,
      };
    }
  return {
    source: "https://data.gov.my/data-catalogue/pricecatcher",
    license: "CC BY 4.0",
    pins,
    pin,
    dates,
    size,
    days,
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
      v.all.volume.firstRestored,
      v.all[100].switch.restoredSame,
      v.all[1000].switch.restoredSame,
    );
}
module.exports = { out, quote, encode, event, row, run, score, paired, study, unpack, build };
