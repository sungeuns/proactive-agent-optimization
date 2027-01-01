"use strict";
const { performance } = require("node:perf_hooks");
const fs = require("node:fs"),
  path = require("node:path"),
  assert = require("node:assert/strict");
const { createHash } = require("node:crypto");
const { gzipSync } = require("node:zlib");
const Relay = require("../tools/relaytime.js");
const { pack, receive } = require("../tools/relaytime_agent.cjs");
const file = path.resolve(__dirname, "../results/measured/relaytime-load.json");
const pin = "4dcce0de49f4ab90a15e864221a981509c465a6f187900d740654aa840d045ca";
const scope = { store: "exercise", country: "KR", currency: "KRW", product: "X1", reserve: 5 };
const epoch = 1798329600,
  span = 86400;
const info = {
  ...scope,
  price: "101000",
  fee: "3000",
  threshold: "100000",
  basis: "after",
  revision: 1,
  observedAt: epoch,
};
const sizes = [4, 64, 512, 4096],
  kinds = ["sparse", "mixed", "same"],
  loads = [1, 42, 4096];
const signature = (x) => createHash("sha256").update(x).digest("hex");
function world(n, kind) {
  const offers = Array.from({ length: n }, (_, i) => {
    const pos = Math.floor(span / n);
    const start = kind === "sparse" ? pos * i : kind === "mixed" ? (i * 6907) % 70000 : 0;
    const width = kind === "sparse" ? pos : kind === "mixed" ? 3000 + ((i * 67) % 12000) : span;
    return {
      id: "P" + String(i).padStart(4, "0"),
      amount: String(500 + ((i * 9179) % 19000)),
      start: epoch + start,
      end: epoch + start + width,
    };
  });
  const request = (i) => ({
    ready: epoch + ((i * 3137) % 82000),
    until: epoch + span,
    ceiling: String(86000 + (((i + 2) * 713) % 15000)),
    exclude: offers[i % n].id,
  });
  const text = Relay.publish(info, offers, true, true);
  const raw = JSON.stringify({
    version: 1,
    info: JSON.parse(text).info,
    offers: offers.map((o) => [o.start, o.end, o.id, o.amount]),
  });
  return { offers, request, text, raw };
}
// This comparator already knows the units, checks no unknown fields and
// computes each delivered price once. It can short-circuit future starts.
function direct(text) {
  const { offers } = JSON.parse(text);
  const rows = [];
  for (const [a, b, id, value] of offers) {
    const p = 101000 - Number(value);
    const total = p + (p < 100000 ? 3000 : 0);
    if (total >= 101000) continue;
    rows.push({ id, start: a, expires: b, total });
  }
  rows.sort((a, b) => a.start - b.start);
  return (qs) =>
    qs.map((q) => {
      const cap = Number(q.ceiling);
      let best = null,
        when = q.until - 6;
      for (const x of rows) {
        if (x.start > when) break;
        if (x.total > cap || x.id === q.exclude) continue;
        const at = Math.max(x.start, q.ready);
        if (at + 5 >= x.expires || at + 5 >= q.until) continue;
        if (
          !best ||
          at < when ||
          x.total < best.total ||
          (x.total === best.total &&
            (x.expires > best.expires || (x.expires === best.expires && x.id < best.id)))
        ) {
          when = at;
          best = x;
        }
      }
      return best ? [when, best.id, String(best.total), best.expires] : null;
    });
}
function indexed(text) {
  const r = receive(text, scope);
  return (queries) =>
    queries.map((q) => {
      const p = r.next(q);
      return p ? [p.at, p.id, p.total, p.expires] : null;
    });
}
function sample(fn) {
  const one = () => {
    const then = performance.now();
    fn();
    return Math.max(0.001, 1000 * (performance.now() - then));
  };
  const k = Math.max(1, Math.min(60, Math.ceil(800 / one())));
  const trials = [];
  for (let j = 0; j < 5; j++) {
    let sum = 0;
    for (let i = 0; i < k; i++) sum += one();
    trials.push(Math.round((sum / k) * 1000) / 1000);
  }
  return trials.sort((a, b) => a - b)[2];
}
function checkStructure(n, kind, measure) {
  const { text, raw, request, offers } = world(n, kind);
  const plain = pack(info, offers, true);
  const gzip = pack(info, offers, true, "gzip");
  const expected = JSON.parse(text);
  const lengths = [raw, text].map((s) => Buffer.byteLength(s));
  const gz = [raw, text].map((s) => gzipSync(s, { level: 6 }).length);
  assert.deepEqual(lengths, [plain.fullBytes, plain.slotBytes]);
  assert.deepEqual(gz, [gzip.fullBytes, gzip.slotBytes]);
  assert.equal(plain.text, lengths[0] <= lengths[1] ? raw : text);
  assert.equal(gzip.text, gz[0] <= gz[1] ? raw : text);
  const result = {
    n,
    kind,
    slots: expected.slots.length + expected.second.length,
    lengths,
    gz,
    identity: plain.form,
    compressed: gzip.form,
  };
  const index = indexed(text);
  const all = Array.from({ length: 4096 }, (_, i) => request(i));
  const answers = direct(raw)(all);
  assert.deepEqual(index(all), answers);
  assert.deepEqual(indexed(raw)(all), answers);
  result.matches = answers.filter(Boolean).length;
  result.digest = signature(JSON.stringify(answers));
  if (measure) {
    result.shopUs = sample(() => pack(info, offers, true, "gzip"));
    result.watches = loads.map((count) => {
      const qs = all.slice(0, count);
      return {
        count,
        scan: sample(() => direct(raw)(qs)),
        fromRaw: sample(() => indexed(raw)(qs)),
        fromTable: sample(() => indexed(text)(qs)),
        reuse: sample(() => index(qs)),
      };
    });
  }
  return result;
}
function record() {
  const rows = [];
  for (const n of sizes)
    for (const kind of kinds) {
      const item = checkStructure(n, kind, true);
      rows.push(item);
      console.log(n, kind, item.lengths, item.gz, item.watches.at(-1));
    }
  return { node: process.versions.node, zlib: process.versions.zlib, unit: "us", rows };
}
function verify(data) {
  assert.equal(data.rows.length, 12);
  for (const [i, r] of data.rows.entries()) {
    const { watches, shopUs, ...shape } = r;
    const n = sizes[Math.floor(i / 3)],
      kind = kinds[i % 3];
    const positive = (x) => Number.isFinite(x) && x > 0;
    assert.ok(positive(shopUs));
    assert.deepEqual(
      watches.map((x) => x.count),
      loads,
    );
    for (const q of watches) assert.ok(Object.values(q).every(positive));
    // gzip sizes depend on the local zlib build. Recompute on matching builds.
    const computed = checkStructure(n, kind, false);
    if (data.zlib !== process.versions.zlib) {
      assert.ok(shape.gz.every(positive) && shape.gz.length === 2);
      assert.equal(shape.compressed, shape.gz[0] <= shape.gz[1] ? "offers" : "slots");
      computed.gz = shape.gz;
      computed.compressed = shape.compressed;
    }
    assert.deepEqual(shape, computed);
  }
}
if (require.main === module) {
  if (process.argv[2] === "--measure") {
    const data = record();
    if (!fs.existsSync(file))
      fs.writeFileSync(file, JSON.stringify(data, null, 2) + "\n", { flag: "wx" });
  }
  const bytes = fs.readFileSync(file);
  console.log(signature(bytes));
  assert.equal(signature(bytes), pin);
  verify(JSON.parse(bytes));
}
module.exports = { direct, indexed, world, checkStructure };
