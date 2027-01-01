"use strict";
// Synthetic checkpoints only. An independent host supplies current consent and head.
const assert = require("node:assert/strict");
const crypto = require("node:crypto");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const Stamp = require("../tools/stamp.js");
const Still = require("../tools/still.cjs");

const root = path.resolve(__dirname, "..");
const result = path.join(root, "results/measured/still-scale.json");
const inputs = () =>
  Object.fromEntries(
    [
      "research/still-scale-plan.ko.md",
      "optional/still_scale.cjs",
      "tools/still.cjs",
      "tools/stamp.js",
      "tools/rung.js",
    ].map((file) => [file, digest(fs.readFileSync(path.join(root, file)))]),
  );
const digest = (bytes) => crypto.createHash("sha256").update(bytes).digest("hex");
const encode = (o) => Buffer.from(JSON.stringify(o), "utf8");
const cases = [
  [8, 8, "json"],
  [100, 32, "json"],
  [2000, 1, "json"],
  [2000, 512, "json"],
  [2000, 512, "html"],
];
const methods = ["single", "sixteen", "all"];
const seed = 1182026;
const now = 1800000000300;
const at = now - 300;
const until = at + 60000;
const labels = ["revoked", "replaced", "expired", "changed", "changed", "ready", "ready", "ready"];
const role = (index, count) => (count === 1 ? 5 : index % 8);
const expected = (count) => Array.from({ length: count }, (_, i) => labels[role(i, count)]);

function shuffler(initial) {
  let n = initial;
  return (source) => {
    const a = source.slice();
    for (let i = a.length - 1; i; i--) {
      n = (Math.imul(1664525, n) + 1013904223) >>> 0;
      const j = Math.floor(((i + 1) * n) / 2 ** 32);
      [a[i], a[j]] = [a[j], a[i]];
    }
    return a;
  };
}

function schedule() {
  const shuffle = shuffler(seed);
  return shuffle(cases).map((spec) => ({
    spec,
    orders: shuffle(["012", "021", "102", "120", "201", "210"]),
  }));
}

function fixture([size, count, format]) {
  const market = ["local", "winter", "KRW", "default"];
  const slots = Array.from({ length: count }, (_, i) =>
    count === 1 ? size - 1 : Math.floor((i * (size - 1)) / (count - 1)),
  );
  const ids = new Map(slots.map((slot, i) => [slot, role(i, count)]));
  const items = Array.from({ length: size }, (_, i) => ["P" + i, 9600 + (i % 80), 299]);
  let state = null;
  const documents = [0, 1, 2].map((t) => {
    const rows = items.map(([sku, price, fee], i) => {
      // The public upper bound is unchanged even for the 1-won edit.
      const edited = (ids.get(i) === 3 && t > 0) || (ids.get(i) === 4 && t === 1);
      return [sku, price, fee + Number(edited)];
    });
    state = Stamp.next(state, { market, approved: true, rows, at: at + 100 * t, until });
    return Still.publish(state, 1, format);
  });
  const [text, , current] = documents;
  const live = [];
  const records = slots.map((slot, i) => {
    const [item, price, fee] = items[slot];
    const grant = {
      grant: "g" + i,
      approved: true,
      item,
      market,
      at: at - 10,
      until,
      budget: 10000,
      keep: role(i, count) === 2 ? 150 : 5000,
    };
    const saved = Still.keep({
      grant,
      text,
      format,
      checked: at + 20,
      quote: [item, price, price + fee, fee],
    });
    if (role(i, count) === 0) grant.approved = false;
    if (role(i, count) === 1) grant.budget -= 1;
    live.push(grant);
    // Preserve the same original text once for every approach.
    const { text: original, format: originalFormat, ...record } = saved;
    assert.equal(original, text);
    assert.equal(originalFormat, format);
    return record;
  });
  return {
    checkpoint: { text, format, records },
    grants: encode(live),
    current: Buffer.from(current, "utf8"),
  };
}

function restore(saved, data) {
  const { text, format, records } = JSON.parse(saved.toString("utf8"));
  const grants = JSON.parse(data.grants.toString("utf8"));
  assert.equal(records.length, grants.length);
  return {
    current: data.current.toString("utf8"),
    head: 3,
    complete: true,
    now,
    entries: records.map((r, i) => ({ grant: grants[i], saved: { ...r, text, format } })),
  };
}

function review(method, batch) {
  if (method === "all") return Still.reviewBatch(batch);
  const { entries, ...common } = batch;
  if (method === "single") return entries.map((entry) => Still.review({ ...entry, ...common }));
  assert.equal(method, "sixteen");
  const statuses = [];
  for (let i = 0; i < entries.length; i += 16) {
    statuses.push(...Still.reviewBatch({ ...common, entries: entries.slice(i, i + 16) }));
  }
  return statuses;
}

function timed(method, data, truth) {
  const start = process.hrtime.bigint();
  const saved = encode(data.checkpoint);
  const savedAt = process.hrtime.bigint();
  const batch = restore(saved, data);
  const loadedAt = process.hrtime.bigint();
  const decisions = review(method, batch);
  const decidedAt = process.hrtime.bigint();
  const output = encode(decisions);
  const end = process.hrtime.bigint();
  assert.deepEqual(decisions, truth);
  return {
    method,
    save: Number(savedAt - start),
    restore: Number(loadedAt - savedAt),
    review: Number(decidedAt - loadedAt),
    emit: Number(end - decidedAt),
    resume: Number(end - savedAt),
    total: Number(end - start),
    decisions: digest(output),
  };
}

function benchmark({ spec, orders }) {
  const data = fixture(spec);
  const saved = encode(data.checkpoint);
  const truth = expected(spec[1]);
  for (const method of methods) {
    const batch = restore(saved, data);
    batch.entries = batch.entries.slice(0, 16);
    assert.deepEqual(review(method, batch), truth.slice(0, 16));
  }
  const samples = orders.map((order) =>
    [...order].map((index) => timed(methods[index], data, truth)),
  );
  return {
    spec,
    orders,
    samples,
    bytes: {
      saved: saved.length,
      current: data.current.length,
      grants: data.grants.length,
      output: encode(truth).length,
    },
    checkpoint: digest(saved),
    current: digest(data.current),
  };
}

function median(values) {
  const sorted = values.slice().sort((a, b) => a - b);
  const half = sorted.length >> 1;
  return sorted.length % 2 ? sorted[half] : (sorted[half - 1] + sorted[half]) / 2;
}

function summary(block) {
  return methods.map((method) => {
    const rows = block.samples.flat().filter((row) => row.method === method);
    return Object.fromEntries(
      ["save", "restore", "review", "emit", "resume", "total"].map((key) => [
        key,
        median(rows.map((row) => row[key])),
      ]),
    );
  });
}

function check(report) {
  assert.deepEqual(report.inputs, inputs());
  assert.equal(report.seed, seed);
  assert.equal(report.unit, "ns");
  assert.equal(report.cases.length, cases.length);
  for (const [i, { spec, orders }] of schedule().entries()) {
    const block = report.cases[i];
    assert.deepEqual(block.spec, spec);
    assert.deepEqual(block.orders, orders);
    const truth = encode(expected(spec[1]));
    assert.equal(block.bytes.output, truth.length);
    assert.equal(block.samples.length, orders.length);
    for (const [j, round] of block.samples.entries()) {
      assert.deepEqual(
        round.map((r) => r.method),
        [...orders[j]].map((c) => methods[c]),
      );
      for (const row of round) {
        for (const name of ["save", "restore", "review", "emit"]) {
          assert.ok(Number.isSafeInteger(row[name]) && row[name] > 0);
        }
        assert.equal(row.resume, row.restore + row.review + row.emit);
        assert.equal(row.total, row.save + row.resume);
        assert.equal(row.decisions, digest(truth));
      }
    }
  }
}

function main(args) {
  if (args.length === 1 && args[0] === "--measure") {
    const report = {
      seed,
      inputs: inputs(),
      unit: "ns",
      runtime: {
        node: process.version,
        v8: process.versions.v8,
        arch: process.arch,
        platform: process.platform,
        cpu: os.cpus()[0].model,
      },
      cases: schedule().map(benchmark),
    };
    check(report);
    fs.writeFileSync(result, JSON.stringify(report, null, 2) + "\n", { flag: "wx" });
  } else {
    assert.equal(args.length, 0);
    check(JSON.parse(fs.readFileSync(result, "utf8")));
  }
  console.log("Verified Still batch timings and ordered decisions.");
}

if (require.main === module) main(process.argv.slice(2));
module.exports = {
  check,
  encode,
  expected,
  fixture,
  median,
  methods,
  result,
  restore,
  review,
  schedule,
  summary,
};
