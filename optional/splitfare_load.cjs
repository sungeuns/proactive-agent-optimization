"use strict";
// Recreate the Python replay's 32 calendars. Compare actual file sizes,
// including the original digest, against a full file with identical encoding.
const fs = require("node:fs"),
  path = require("node:path"),
  assert = require("node:assert/strict");
const { createHash } = require("node:crypto");
const Agent = require("../tools/splitfare_agent.cjs");
const replay = require("../results/splitfare-history.json").samples.nov10;
const file = path.resolve(__dirname, "../results/splitfare-load.json");
const epoch = 1800000000;
const scope = { store: "demo", product: "p00000", currency: "KRW", country: "KR", reserve: 0 };
const info = {
  ...scope,
  price: "110000",
  fee: "6000",
  threshold: "100000",
  basis: "after",
  observedAt: epoch,
  revision: 1,
};
function draw(s) {
  const data = createHash("sha256").update(s).digest();
  return [0, 4, 8].map((i) => data.readUInt32BE(i));
}
function calendar(n, group) {
  const rows = [];
  for (let k = 1; k <= n; k++) {
    for (let attempt = 0; ; attempt++) {
      const [a, b, c] = draw("relay-c|" + group + "|" + k + "|" + attempt);
      const start = (a % 60) - 12,
        end = start + 6 + (b % 19);
      if (end <= 0) continue;
      rows.push({
        id: "C" + String(k).padStart(4, "0"),
        amount: String(2000 + (c % 17) * 1000),
        start: epoch + 3600 * Math.max(0, start),
        end: epoch + 3600 * Math.min(48, end),
      });
      break;
    }
  }
  return rows;
}
// Exploratory comparison. Every catalog has 32 different products.
// Include the whole compressed group even if only one row is useful.
function batches() {
  const zip = (s) => require("node:zlib").gzipSync(s, { level: 6 }).length;
  const results = [];
  for (const n of [4, 64, 512, 4096]) {
    for (const fresh of [false, true]) {
      const files = Array.from({ length: 32 }, (_, i) => {
        const rows = calendar(n, i + (fresh ? 32 : 0));
        if (fresh)
          for (const r of rows)
            r.id =
              "U" +
              createHash("sha256")
                .update(i + "|" + r.id)
                .digest("hex")
                .slice(0, 12);
        return Agent.build(
          { ...info, product: "p" + String(i).padStart(5, "0") },
          rows,
          true,
          "gzip",
        );
      });
      for (const width of [1, 2, 4, 8, 16, 32]) {
        let raw = 0,
          chosen = 0,
          cold = 0,
          individual = 0;
        for (let i = 0; i < 32; i += width) {
          const group = files.slice(i, i + width);
          const batch = Agent.bundle(group, true);
          const bytes = zip(batch.text);
          raw += zip(group.map((x) => x.full).join("\n") + "\n");
          chosen += bytes;
          cold += bytes * width;
          individual += group.reduce((s, f) => s + zip(f.text), 0);
          const item = Agent.extract(
            batch.text,
            batch.pin,
            { ...scope, product: "p" + String(i).padStart(5, "0") },
            1,
          );
          assert.equal(item.text, group[0].text);
        }
        results.push({ n, fresh, width, raw, chosen, cold, individual });
      }
    }
  }
  return results;
}
function study() {
  const products = replay[4].once.products;
  const weight = Array(32).fill(0);
  for (let i = 0; i < products; i++) weight[draw("relay-g|nov10|" + i)[0] % 32]++;
  const results = [];
  for (const n of [4, 64, 512, 4096]) {
    const calendars = weight.map((count, g) => ({ count, rows: calendar(n, g) }));
    for (const encoding of ["identity", "gzip"]) {
      const stats = {
        n,
        encoding,
        raw: 0,
        compact: 0,
        chosen: 0,
        reducedProducts: 0,
        kept: 0,
        even: 0,
        tenth: 0,
      };
      let even = 0,
        tenth = 0;
      for (const { count, rows } of calendars) {
        const p = Agent.build(info, rows, true, encoding);
        const smaller = p.text === p.reduced;
        const best = Math.min(p.fullBytes, p.reducedBytes);
        stats.raw += count * p.fullBytes;
        stats.compact += count * p.reducedBytes;
        stats.chosen += count * best;
        stats.kept += count * p.kept;
        if (smaller) stats.reducedProducts += count;
        for (const [rule, d] of [
          ["even", 2],
          ["tenth", 10],
        ]) {
          const exclude = rows.filter((_, i) => (i + 1) % d === 0).map((r) => r.id);
          const cfg = {
            scope,
            localId: "local",
            revision: 1,
            fixedTerms: true,
            approved: true,
            maxAge: 48 * 3600,
            ready: epoch,
            until: epoch + 48 * 3600,
            fee: "12000",
            threshold: "100000",
            basis: "after",
            ceiling: "101000",
            exclude,
            pin: createHash("sha256").update(p.reduced).digest("hex"),
          };
          const { needFull } = Agent.open(p.reduced, cfg, epoch);
          if (needFull) {
            if (rule === "even") even += count;
            else tenth += count;
          }
          stats[rule] += count * (best + (needFull && smaller ? p.fullBytes : 0));
        }
      }
      if (replay[n]) {
        const ref = replay[n];
        if (encoding === "identity") assert.equal(stats.raw, ref.once.rawBytes);
        assert.equal(stats.kept, ref.once.keptRows);
        assert.equal(even, ref.contexts["12000-even"].allHoursProducts);
        assert.equal(tenth, ref.contexts["12000-tenth"].allHoursProducts);
      }
      results.push(stats);
    }
  }
  return { products, results, batches: batches() };
}
if (require.main === module) {
  const actual = study();
  const meta = { node: process.version, zlib: process.versions.zlib };
  if (process.argv[2] === "--record")
    fs.writeFileSync(file, JSON.stringify({ ...meta, ...actual }, null, 2) + "\n");
  const expected = JSON.parse(fs.readFileSync(file));
  assert.equal(expected.products, actual.products);
  for (const [i, r] of actual.results.entries()) {
    assert.ok(r.chosen <= r.raw && r.chosen <= r.compact);
    if (r.encoding === "identity" || expected.zlib === meta.zlib)
      assert.deepEqual(r, expected.results[i]);
    else assert.equal(r.kept, expected.results[i].kept);
  }
  assert.equal(actual.batches.length, 48);
  if (expected.zlib === meta.zlib) assert.deepEqual(actual.batches, expected.batches);
  console.table(actual.results);
}
module.exports = { study, calendar };
