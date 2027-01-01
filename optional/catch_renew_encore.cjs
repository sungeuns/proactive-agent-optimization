"use strict";
const core = require("../tools/offerwatch_renew_encore.js");
const assert = require("node:assert/strict"),
  fs = require("node:fs"),
  path = require("node:path"),
  { gzipSync } = require("node:zlib");
const file = (name) => path.join(__dirname, "..", name);
const output = file("results/measured/catch-renew-encore.json");
const buyer = (shop, zone, sku, r, t, total, cap) => [
  "LocalSeen1",
  shop,
  zone,
  [[sku, cap, r, t, total, 1798590000000]],
];
const variants = ["now", "last", "lastPair", "both"];
function readBoth(s, kind) {
  const d = core.publish(s, s.rounds, kind);
  return [false, true].map((html) => core.read(core.serialize(d, html)));
}
function brute(rows, seen, cap, k) {
  for (let j = rows.length - 2; j >= seen + k - 1; j--) {
    const a = rows.slice(j + 1 - k, j + 1);
    if (a.every((x) => x.a && x.total > cap))
      return [j + 2 - k, Math.min(...a.map((x) => x.total))];
  }
  return null;
}
function compare() {
  const hits = () => ({
    opportunities: 0,
    now: [0, 0],
    last: [0, 0],
    lastPair: [0, 0],
    both: [0, 0],
    over: 0,
  });
  const totals = { paths: 0, comparisons: 0, one: hits(), two: hits() };
  for (let i = 0; i < 4096; i++) {
    const states = [
      0,
      ...Array.from({ length: 6 }, (_, j) => (i >> (j * 2)) & 3),
      0,
    ];
    const s = core.series(
      generate(1, 8, (_, j) => [
        96000 + [0, 1, 2000, 5000][states[j]],
        states[j] === 3 ? 0 : 1,
      ]),
    );
    const docs = variants.map((kind) => readBoth(s, kind));
    const rows = s.items.get("X0");
    totals.paths++;
    for (const cap of [100000, 100001, 102000]) {
      for (const a of rows.slice(0, -1)) {
        if (!a.a || a.total > cap) continue;
        totals.comparisons++;
        const book = buyer(s.shop, s.zone, "X0", a.r, a.t, a.total, cap);
        const pairs = docs.map((b) => b.map((d) => core.review(d, book)[0]));
        for (const k of [1, 2]) {
          const key = k === 1 ? "one" : "two",
            agg = totals[key],
            truth = brute(rows, a.r, cap, k);
          if (truth) agg.opportunities++;
          for (const [v, kind] of variants.entries()) {
            for (const [h, value] of pairs[v].entries()) {
              if (value[key]) {
                agg[kind][h]++;
                if (!truth) agg.over++;
              }
              if (kind === "both") assert.deepEqual(value[key], truth);
            }
          }
        }
      }
    }
  }
  return totals;
}
function generate(size, n, f) {
  const lines = [core.header];
  for (let j = 0; j < n; j++)
    for (let i = 0; i < size; i++) {
      const [unit, ok] = f(i, j),
        t = 1798590000000 + j * 60000 + i;
      lines.push(
        ["Demo", "X" + i, "04524", j + 1, t, unit, 4000, ok, t + 30000].join(
          ",",
        ),
      );
    }
  return lines.join("\n") + "\n";
}
const bytes = (s) => [Buffer.byteLength(s), gzipSync(s, { level: 9 }).length];
function cost() {
  const out = [];
  for (const n of [4, 16, 64, 128]) {
    let seed = 271828;
    const cases = {
      fixed: (i) => [96000 + i, 1],
      cycle: (i, j) => [96000 + i + ((j + i) % 4 < 2 ? 1000 : 0), 1],
      random: () => {
        seed = (Math.imul(1664525, seed) + 1013904223) >>> 0;
        return [90000 + (seed % 9999), 1];
      },
      falling: (i, j) => [99999 + i - j, 1],
    };
    if (n === 128) {
      const base = Array(128).fill(99999);
      cases.alternate = (i, j) => [99999 + i - j - Math.floor(j / 2), 1];
      cases.jitter = (i) => {
        seed = (Math.imul(1664525, seed) + 1013904223) >>> 0;
        base[i] -= 1 + (seed % 9);
        return [base[i], 1];
      };
      cases.rebound = (i, j) => [99999 + i - j + (j % 16 === 8 ? 12 : 0), 1];
      cases.stock = (i, j) => [99999 + i - j, j % 7 === 3 ? 0 : 1];
    }
    for (const [shape, fn] of Object.entries(cases)) {
      const raw = generate(128, n, fn),
        s = core.series(raw),
        pub = core.publish(s);
      const now = core.publish(s, n, "now");
      const history = [],
        runs = [];
      for (const [, sku] of now.slice(1)) {
        const seq = s.items.get(sku),
          list = seq.slice(0, -1).map((x) => (x.a ? x.total : 0));
        history.push(list);
        const changes = list.flatMap((x, j) =>
          j && x === list[j - 1] ? [] : [[j + 1, x]],
        );
        runs.push(changes);
      }
      const more = (values) => bytes(JSON.stringify([...now, values]));
      const plain = core.serialize(core.publish(s, n, "plain"));
      const grouped = core.serialize(core.publish(s, n, "runs"));
      const doc = core.serialize(pub);
      assert.equal(core.read(doc).items.size, 128);
      assert.deepEqual(core.read(core.serialize(pub, true)), core.read(doc));
      assert.deepEqual(core.read(plain), core.read(doc));
      assert.deepEqual(core.read(grouped), core.read(doc));
      out.push({
        n,
        shape,
        rows: pub.length - now.length,
        plain: bytes(plain),
        grouped: bytes(grouped),
        csv: bytes(raw),
        now: bytes(JSON.stringify(now)),
        all: more(history),
        changes: more(runs),
        summary: bytes(doc),
        html: bytes(core.serialize(pub, true)),
      });
    }
  }
  return out;
}
function woo() {
  const take = (n) =>
    fs.readFileSync(file("examples/renew-encore/woo/" + n + ".csv"), "utf8");
  const s = core.series(take("current"));
  const initial = core.read(core.serialize(core.publish(s, 2)));
  const book = core.remember(initial, take("limits"));
  const ids = [];
  for (const [sku, cap, r] of book[3]) {
    const seq = s.items.get(sku);
    assert(seq.at(-1).a && seq.at(-1).total <= cap);
    if (brute(seq, r, cap, 1)) ids.push(sku);
  }
  const arms = {};
  for (const kind of variants) {
    arms[kind] = readBoth(s, kind).map((packet) => {
      const result = core.review(packet, book);
      const found = result.filter((x) => x.one).map((x) => x.sku);
      if (kind === "both") assert.deepEqual(found, ids);
      return {
        found: found.length,
        over: found.filter((sku) => !ids.includes(sku)).length,
        two: result.filter((x) => x.two).length,
      };
    });
  }
  return { total: book[3].length, ids, arms };
}
const data = { exhaustive: compare(), sizes: cost(), woo: woo() };
if (process.argv[2] === "--write")
  fs.writeFileSync(output, JSON.stringify(data, null, 2) + "\n");
assert.deepEqual(data, JSON.parse(fs.readFileSync(output)));
console.log(JSON.stringify([data.exhaustive, data.woo]));
