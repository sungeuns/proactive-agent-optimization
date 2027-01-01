"use strict";

// Pinned public inputs stay local. Save count tables only, never raw prices, items or merchants.
const fs = require("node:fs");
const path = require("node:path");
const assert = require("node:assert/strict");
const { createHash } = require("node:crypto");
const twin = require("../tools/twin.js");
const root = path.resolve(__dirname, "..");
const out = path.join(root, "results/voucher-source.json");
const pins = {
  "2025-10": "261981d625594d4543b03d2c66ce7c58b914a33ef4def67e09aaad45099d9c05",
  "2026-10": "a2b9e0ef33f9e70f4d237dbab04839cadb6addc0398d8cc20e2882e599c830e6",
};
const examples = "c0b97e4e76a267cb8ccd4a419ce54667b9961b07c988ba3d16bd7a1f44094fe7";
const digest = "481e1762cfa2f0d646e2761ddc7170d678c94ab201a711c62554f0e3ad3f9f53";
const sha = (raw) => createHash("sha256").update(raw).digest("hex");
const thresholds = [1000, 500, 2000];
const amount = 100,
  fee = 300;
const methods = ["once", "weekly", "changed", "daily"];
const cents = (text) => {
  assert.match(text, /^\d+(?:\.\d{1,2})?$/);
  const [whole, part = ""] = text.split(".");
  const value = Number(whole + part.padEnd(2, "0"));
  assert.ok(Number.isSafeInteger(value) && value > 0);
  return value;
};
const money = (n) => Math.floor(n / 100) + "." + String(n % 100).padStart(2, "0");
function checked(file, pin) {
  const bytes = fs.readFileSync(path.join(root, file));
  assert.equal(sha(bytes), pin);
  return bytes.toString("utf8");
}

function templates() {
  const info = JSON.parse(checked("results/twin-sample.json", examples));
  const files = {};
  for (const [name, d] of Object.entries(info.files)) {
    const text = checked("artifacts/shop-export/" + name, d.sha256);
    const { products, total, reasons } = twin.merchant(text, "USD", true);
    assert.equal(total, d.observed.options);
    const cols = twin
      .records(text)
      .next()
      .value.map((s) => s.toLowerCase().replace(/[^a-z]/g, ""));
    const declarations = [
      "coupon",
      "couponamount",
      "discountcode",
      "freeshippingthreshold",
      "shippingfee",
      "shipping",
    ].filter((k) => cols.includes(k));
    files[name] = { sha256: d.sha256, total, passed: products.length, reasons, declarations };
  }
  return files;
}

function source(month) {
  const text = checked("artifacts/prices-grocery/pricecatcher_" + month + ".csv", pins[month]);
  const rows = new Map();
  const lines = text.trimEnd().split(/\r?\n/);
  assert.equal(lines[0], "date,premise_code,item_code,price");
  let prev = 0;
  for (let i = 1; i < lines.length; i++) {
    const line = lines[i],
      day = Number(line.slice(8, 10));
    assert.ok(day >= prev && day >= 1 && line.startsWith(month + "-"));
    prev = day;
    if (day < 15) continue;
    if (day > 29) break;
    const [stamp, shop, item, price, ...extra] = line.split(",");
    assert.ok(
      !extra.length && stamp === month + "-" + day && /^\d+$/.test(shop) && /^\d+$/.test(item),
    );
    const key = shop + "/" + item;
    if (day === 15) {
      assert.ok(!rows.has(key));
      rows.set(key, { shop, prices: new Int32Array(15) });
    }
    const row = rows.get(key);
    if (row) {
      const value = cents(price);
      assert.ok(row.prices[day - 15] === 0 && value < 2147483648);
      row.prices[day - 15] = value;
    }
  }
  assert.ok(rows.size > 0 && prev >= 29);
  return [...rows.values()];
}

function quote(price, threshold, charge = fee) {
  assert.ok(Number.isSafeInteger(price) && price >= amount);
  const beforeFee = price < threshold ? charge : 0,
    afterFee = price - amount < threshold ? charge : 0;
  const plain = price + beforeFee,
    after = price - amount + afterFee,
    before = price - amount + beforeFee;
  return { plain, after, before, loss: after > plain, flat: after === plain };
}

function fixImpact(rows, threshold) {
  const initial = { eligible: 0, loss: 0, atThreshold: 0 };
  const result = {};
  for (const policy of ["threshold", "fee", "before"])
    result[policy] = { loss: 0, added: 0, fixed: 0, flat: 0, lowerTotal: 0, savedCents: 0 };
  for (const { prices } of rows) {
    const p = prices[0];
    if (p < amount) continue;
    const base = quote(p, threshold);
    initial.eligible++;
    initial.loss += +base.loss;
    initial.atThreshold += +(p === threshold);
    const next = [
      quote(p, threshold - amount),
      quote(p, threshold, amount),
      { plain: base.plain, after: base.before },
    ];
    for (const [i, r] of Object.values(result).entries()) {
      const { plain, after } = next[i];
      r.loss += +(after > plain);
      r.added += +(!base.loss && after > plain);
      r.fixed += +(base.loss && after <= plain);
      r.flat += +(after === plain);
      assert.ok(after <= base.after);
      r.lowerTotal += +(after < base.after);
      r.savedCents += base.after - after;
    }
  }
  return { initial, ...result };
}

function follow(rows, threshold) {
  const n = {
    entries: rows.length,
    observed: 0,
    eligible: 0,
    withGap: 0,
    noFollowup: 0,
    initial: 0,
    repeated: 0,
    ever: 0,
    later: 0,
    priorGap: 0,
    rose: 0,
    fell: 0,
    lowerAtEntry: 0,
    higherAtEntry: 0,
  };
  const shops = new Set(),
    affected = new Set(),
    newShops = new Set(),
    initialShops = new Set();
  const schedule = Object.fromEntries(
    methods.map((k) => [k, { scans: 0, reviews: 0, first: 0, ever: 0 }]),
  );
  const byDay = Array(15).fill(0);
  for (const { shop, prices } of rows) {
    shops.add(shop);
    assert.equal(prices.length, 15);
    assert.ok(prices[0] > 0);
    let first = -1,
      last = 0,
      count = 0,
      seen = 0;
    const found = new Set();
    for (const [d, price] of prices.entries()) {
      if (!price) continue;
      seen++;
      const changed = price !== last;
      last = price;
      const eligible = price >= amount;
      n.eligible += +eligible;
      const loss = eligible && quote(price, threshold).loss;
      if (loss) {
        count++;
        if (first < 0) first = d;
      }
      for (const k of methods) {
        if ((k === "once" && d) || (k === "weekly" && d % 7) || (k === "changed" && !changed))
          continue;
        schedule[k].scans++;
        schedule[k].reviews += +eligible;
        if (loss) {
          if (!found.has(k)) schedule[k].ever++;
          if (first === d) schedule[k].first++;
          found.add(k);
        }
      }
    }
    n.observed += seen;
    n.withGap += +(seen < 15);
    n.noFollowup += +(seen === 1);
    if (first < 0) continue;
    byDay[first]++;
    affected.add(shop);
    n.ever++;
    if (first === 0) {
      n.initial++;
      n.repeated += +(count > 1);
      initialShops.add(shop);
    } else {
      n.later++;
      newShops.add(shop);
      const prior = prices[first - 1],
        current = prices[first];
      if (!prior) n.priorGap++;
      else if (prior < current) n.rose++;
      else n.fell++;
      if (prices[0] < current) n.lowerAtEntry++;
      else n.higherAtEntry++;
    }
  }
  return {
    counts: n,
    byDay,
    schedule,
    stores: {
      all: shops.size,
      affected: affected.size,
      initial: initialShops.size,
      later: newShops.size,
      firstLater: affected.size - initialShops.size,
    },
  };
}

function shops(rows) {
  const m = new Map();
  for (const r of rows) {
    if (!m.has(r.shop)) m.set(r.shop, []);
    m.get(r.shop).push(r.prices[0]);
  }
  return m;
}
function safest(prices, limit) {
  const checked = prices.filter((p) => p >= amount);
  if (checked.length)
    for (let t = limit; t > 0; t--) {
      if (!checked.some((p) => p >= t && p < t + amount))
        return {
          threshold: t,
          newFree: checked.filter((p) => p - amount < limit && p - amount >= t).length,
        };
    }
  return { threshold: null, newFree: null };
}
function stress(rows) {
  const voucher = require("../tools/voucher.js");
  const stats = {
    affected: 0,
    newLossStores: 0,
    newLossRows: 0,
    blocked: 0,
    resolved: 0,
    maxSteps: 0,
    newFree: 0,
    laterRows: 0,
    laterStores: 0,
  };
  const resolved = new Map(),
    later = new Set();
  for (const [shop, prices] of shops(rows)) {
    let t = 1000,
      n = 0;
    while (true) {
      const harmed = prices.filter((p) => p >= amount && quote(p, t).loss);
      if (!harmed.length) {
        if (n > 0) {
          stats.resolved++;
          const ref = safest(prices, 1000);
          assert.equal(t, ref.threshold);
          resolved.set(shop, t);
          stats.newFree += ref.newFree;
        }
        break;
      }
      if (!n) stats.affected++;
      if (n === 1) {
        stats.newLossStores++;
        stats.newLossRows += harmed.length;
      }
      const next = Math.min(...harmed) - amount;
      for (const p of harmed) {
        const actual = voucher.quote({
          price: money(p),
          amount: money(amount),
          fee: money(fee),
          threshold: money(t),
          ceiling: "10.00",
          currency: "MYR",
        });
        assert.equal(actual.loss, true);
        assert.equal(actual.lower, p === amount ? null : money(t - p + amount));
      }
      if (!next) {
        stats.blocked++;
        break;
      }
      assert.ok(next > 0 && next < t);
      t = next;
      n++;
      stats.maxSteps = Math.max(stats.maxSteps, n);
    }
  }
  const limits = [...resolved.values()].sort((a, b) => a - b);
  stats.lowerMedianCents = limits.length ? limits[Math.floor((limits.length - 1) / 2)] : null;
  stats.rangeCents = limits.length ? [limits[0], limits.at(-1)] : null;
  for (const { shop, prices } of rows) {
    const t = resolved.get(shop);
    if (t && prices.slice(1).some((p) => p >= amount && quote(p, t).loss)) {
      later.add(shop);
      stats.laterRows++;
    }
  }
  stats.laterStores = later.size;
  assert.equal(stats.resolved + stats.blocked, stats.affected);
  return stats;
}

// One synthetic CSV per shop on registration. Check every distinct price
// from every day separately, with no round-trip of a real store or item ID.
function crosscheck(rows, t, impact) {
  const voucher = require("../tools/voucher.js");
  const options = {
    currency: "MYR",
    threshold: money(t),
    amount: money(amount),
    fee: money(fee),
    ceiling: money(t),
    confirmed: true,
  };
  const sums = {
    total: 0,
    checked: 0,
    skipped: 0,
    afterHit: 0,
    beforeHit: 0,
    flat: 0,
    loss: 0,
    shiftedLoss: 0,
  };
  const expected = { ...sums };
  let feasible = 0,
    newFree = 0;
  const head =
    "URL handle,SKU,Option1 name,Option1 value,Price,Compare-at price,Status,Published on online store,Inventory tracker,Inventory quantity,Requires shipping";
  const distinct = new Set();
  for (const { prices } of rows) for (const p of prices) if (p >= amount) distinct.add(p);
  for (const p of distinct) {
    const v = voucher.quote({ ...options, price: money(p) });
    const a = quote(p, t);
    for (const k of ["plain", "before", "after"]) assert.equal(v[k], money(a[k]));
    assert.equal(v.loss, a.loss);
    assert.equal(v.afterHit, a.after <= t && a.after < a.plain);
    assert.equal(v.beforeHit, a.before <= t && a.before < a.plain);
    if (a.loss) assert.equal(v.lower, money(t - p + amount));
  }
  for (const prices of shops(rows).values()) {
    const lines = [head];
    for (const [i, p] of prices.entries()) {
      expected.total++;
      lines.push(`item-${i},row-${i},Title,Default Title,${money(p)},,active,true,shopify,1,true`);
      if (p < amount) {
        expected.skipped++;
        continue;
      }
      const a = quote(p, t);
      expected.checked++;
      expected.afterHit += +(a.after <= t && a.after < a.plain);
      expected.beforeHit += +(a.before <= t && a.before < a.plain);
      expected.flat += +a.flat;
      expected.loss += +a.loss;
      expected.shiftedLoss += +(!a.loss && quote(p, t - amount).loss);
    }
    const result = voucher.audit(lines.join("\n"), options);
    const ref = safest(prices, t);
    assert.equal(result.safeThreshold, ref.threshold === null ? null : money(ref.threshold));
    assert.equal(result.newFree, ref.newFree);
    if (ref.threshold !== null) {
      feasible++;
      newFree += ref.newFree;
    }
    for (const k in sums) sums[k] += result[k];
    assert.deepEqual(sums, expected);
  }
  assert.equal(sums.loss, impact.initial.loss);
  return { ...sums, distinctPrices: distinct.size, feasible, newFree };
}
function build() {
  const files = templates();
  const panels = {};
  for (const month of Object.keys(pins)) {
    const rows = source(month);
    const tests = {};
    for (const t of thresholds) {
      const impact = fixImpact(rows, t);
      tests[t] = { ...follow(rows, t), impact, realReader: crosscheck(rows, t, impact) };
    }
    panels[month] = { tests, exploratory: stress(rows) };
  }
  return {
    source: "https://data.gov.my/data-catalogue/pricecatcher",
    license: "CC BY 4.0",
    pins,
    examples,
    files,
    amount,
    fee,
    thresholds,
    panels,
  };
}
function verify(data) {
  assert.deepEqual(data.pins, pins);
  assert.deepEqual(Object.keys(data.panels), Object.keys(pins));
  assert.equal(Object.keys(data.files).length, 9);
  for (const d of Object.values(data.files))
    assert.equal(d.total, d.passed + Object.values(d.reasons).reduce((a, b) => a + b, 0));
  for (const panel of Object.values(data.panels)) {
    const s = panel.exploratory;
    assert.equal(s.affected, panel.tests[1000].stores.initial);
    assert.equal(s.newFree, panel.tests[1000].realReader.newFree);
    assert.equal(s.resolved + s.blocked, s.affected);
    assert.ok(s.newLossRows >= s.newLossStores && s.affected >= s.newLossStores);
    for (const t of thresholds) {
      const { counts: n, byDay, schedule, stores, impact, realReader: r } = panel.tests[t];
      assert.equal(n.initial + n.later, n.ever);
      assert.equal(n.rose + n.fell + n.priorGap, n.later);
      assert.equal(n.lowerAtEntry + n.higherAtEntry, n.later);
      assert.equal(byDay.length, 15);
      assert.equal(
        byDay.reduce((a, b) => a + b, 0),
        n.ever,
      );
      assert.equal(stores.initial + stores.firstLater, stores.affected);
      assert.equal(r.total, n.entries);
      assert.equal(r.loss, n.initial);
      assert.equal(r.checked + r.skipped, r.total);
      assert.equal(impact.initial.loss, n.initial);
      assert.equal(impact.threshold.fixed, n.initial);
      assert.equal(impact.threshold.loss, impact.threshold.added);
      assert.equal(impact.threshold.added, r.shiftedLoss);
      assert.equal(impact.before.savedCents, fee * n.initial);
      assert.equal(impact.before.loss + impact.fee.loss, 0);
      assert.equal(schedule.once.ever, n.initial);
      assert.equal(schedule.daily.reviews, n.eligible);
      assert.equal(schedule.changed.first, n.ever);
      for (const v of Object.values(schedule))
        assert.ok(
          v.first <= v.ever &&
            v.ever <= n.ever &&
            v.ever <= v.reviews &&
            v.reviews <= v.scans &&
            v.scans <= n.observed,
        );
    }
  }
  return data;
}
if (require.main === module) {
  const action = process.argv[2] ?? "--check";
  assert.ok(["--check", "--replay", "--record"].includes(action) && process.argv.length <= 3);
  if (action === "--record") fs.writeFileSync(out, JSON.stringify(verify(build()), null, 2) + "\n");
  const raw = fs.readFileSync(out);
  const saved = verify(JSON.parse(raw));
  if (action !== "--record") assert.equal(sha(raw), digest);
  if (action === "--replay") assert.deepEqual(verify(build()), saved);
  console.log("Voucher source", sha(raw));
}
module.exports = { follow, fixImpact, quote, cents, crosscheck, stress, verify, out, safest };
