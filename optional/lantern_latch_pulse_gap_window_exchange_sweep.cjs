"use strict";
// Local research only. The binary history is a one-item size comparator.
const assert = require("node:assert/strict");
const { execFileSync } = require("node:child_process");
const { createHash } = require("node:crypto");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { gzipSync, gunzipSync } = require("node:zlib");
const { study } = require("../examples/resume/experiment.cjs");

const STEM = "lantern-latch-pulse-gap-window-exchange-sweep";
const ROOT = path.resolve(__dirname, "..");
const SOURCE = path.join(ROOT, "examples/resume");
const PLAN = path.join(ROOT, "research", STEM + "-plan.ko.md");
const FILE = path.join(ROOT, "results/measured", STEM + ".json");
const PIN = "fa6736112cb3012c69964906fe69a2187788c4f5d51f1c3adea93d88468445e0";
const SEEDS = Array.from({ length: 24 }, (_, i) => 20401 + i);
const SHAPES = ["oscillation", "walk", "descent"];
const LENGTHS = [10, 100, 1000, 10000];
const METRICS = ["original", "json", "binary"];
const EPOCH = 1700000000000;
const END = EPOCH + 604800000;
const BINDING = {
  series: "Speed", epoch: EPOCH, width: 1, scope: 0,
  catalog: [["A", 1, 999999999999]],
};
const sha = raw => createHash("sha256").update(raw).digest("hex");

function inputs() {
  const files = ["seller.go", "agent.cjs", "experiment.cjs"];
  const hashes = Object.fromEntries(files.map(name => [name, sha(fs.readFileSync(path.join(SOURCE, name)))]));
  hashes.plan = sha(fs.readFileSync(PLAN));
  hashes.runner = sha(fs.readFileSync(__filename, "utf8").replace(/^const PIN = ".*";$/m, 'const PIN = "";'));
  return hashes;
}

function simulate(seed, shape, n) {
  let x = seed;
  const draw = max => ((x = x * 48271 % 2147483647) % max) + 1;
  let amount = shape === "descent" ? 1500000 : 300000;
  const ledger = [["A", 0, amount]];
  let offset = 0;
  for (let i = 1; i <= n; i++) {
    offset += draw(1000);
    if (shape === "oscillation") amount = 300000 + (i % 2 ? 1 : -1) * draw(1000);
    else if (shape === "walk") amount += (draw(2) === 1 ? -1 : 1) * draw(20);
    else amount -= draw(100);
    ledger.push(["A", offset, amount]);
  }
  const at = EPOCH + offset + 300;
  assert(at + 5000 < EPOCH + 10800000);
  return { ...BINDING, ledger, at, firm: at + 5000, sale: END };
}

// Every change fits the window. A fresh crossing is required even for the
// opening cap, and any subsequent price over the cap voids the crossing.
function oracle(call, cap) {
  let origin = null;
  let total = call.ledger[0][2];
  for (let j = 1; j < call.ledger.length; j++) {
    const [, offset, next] = call.ledger[j];
    if (next > cap) origin = null;
    else if (total > cap) origin = EPOCH + offset;
    total = next;
  }
  if (origin === null) return { status: "empty", pending: null };
  return {
    status: "pending",
    pending: { sku: "A", total, origin, at: call.at, until: call.firm },
  };
}

function binaryHistory(ledger, packet) {
  const rows = [[ledger[0][0], ledger[0][2]]];
  const header = { ...packet, rows };
  const data = [];
  const write = number => {
    assert(Number.isSafeInteger(number) && number >= 0);
    while (number >= 128) {
      data.push(128 + (number % 128));
      number = Math.floor(number / 128);
    }
    data.push(number);
  };
  for (let j = 1; j < ledger.length; j++) {
    const diff = ledger[j][2] - ledger[j - 1][2];
    write(ledger[j][1] - ledger[j - 1][1]);
    write(diff < 0 ? -2 * diff - 1 : 2 * diff);
  }
  const bytes = gzipSync(Buffer.concat([
    Buffer.from(JSON.stringify(header) + "\n"), Buffer.from(data),
  ]), { level: 6 });

  const raw = gunzipSync(bytes);
  const split = raw.indexOf(10);
  assert(split > 0);
  const back = JSON.parse(raw.subarray(0, split));
  assert.deepEqual(back, header);
  const [[sku, opening]] = back.rows;
  let index = split + 1;
  const read = () => {
    let value = 0;
    for (let mul = 1; mul <= 128 ** 7; mul *= 128) {
      assert(index < raw.length);
      const byte = raw[index++];
      value += (byte & 127) * mul;
      if (byte < 128) return value;
    }
    throw new Error("overlong delta");
  };
  const checked = [[sku, 0, opening]];
  while (index < raw.length) {
    const [, t, p] = checked.at(-1);
    const when = t + read();
    const step = read();
    checked.push([sku, when, p + (step % 2 ? -(step + 1) / 2 : step / 2)]);
  }
  assert.deepEqual(checked, ledger);
  return bytes.length;
}

function runCase(input, shape, packet) {
  const cap = shape === "descent" ? 1499999 : 300000;
  const watch = {
    ...BINDING, sku: "A", cap, start: EPOCH, stop: END, now: input.at,
    prior: null, packet, pin: sha(packet),
  };
  // study() uses the actual reader on both sides of the lossless round trip.
  const measured = study({ watch, ledger: input.ledger });
  assert.deepEqual(measured.result, oracle(input, cap));
  const binary = binaryHistory(input.ledger, JSON.parse(packet));
  return {
    pending: measured.result.status === "pending",
    original: measured.original, json: measured.history, binary, stored: measured.stored,
  };
}

function aggregate(rows) {
  assert.equal(rows.length, SEEDS.length);
  for (const row of rows) {
    assert.equal(typeof row.pending, "boolean");
    for (const field of [...METRICS, "stored"]) {
      assert(Number.isSafeInteger(row[field]) && row[field] > 0);
    }
    assert(row.stored <= row.original + 1);
  }
  const sum = key => rows.reduce((total, item) => total + item[key], 0);
  const stored = sum("stored");
  const pending = rows.filter(r => r.pending).length;
  const result = { pending, empty: rows.length - pending, stored };
  for (const key of METRICS) {
    const bytes = sum(key);
    const count = factor => rows.filter(r => r[key] >= factor * r.stored).length;
    result[key] = {
      bytes, ratio: Number((bytes / stored).toFixed(4)), x10: count(10), x100: count(100),
    };
  }
  return result;
}

function measure() {
  const temp = fs.mkdtempSync(path.join(os.tmpdir(), "ow-sweep-"));
  try {
    const exe = path.join(temp, "seller");
    const env = {
      ...process.env, GOPROXY: "off", GOTOOLCHAIN: "local", GOENV: "off",
      GOTELEMETRY: "off", GOCACHE: process.env.GOCACHE || path.join(temp, "cache"),
    };
    execFileSync("go", ["build", "-o", exe, path.join(SOURCE, "seller.go")], { env, timeout: 180000 });
    const groups = {};
    for (const shape of SHAPES) {
      for (const n of LENGTHS) {
        const inputs = SEEDS.map(seed => simulate(seed, shape, n));
        const input = inputs.map(c => JSON.stringify(c) + "\n").join("");
        const output = execFileSync(exe, [], {
          input, encoding: "ascii", maxBuffer: 32 * 1024 * 1024, timeout: 60000,
        });
        assert(output.endsWith("\n"));
        const packets = output.slice(0, -1).split("\n");
        assert.equal(packets.length, SEEDS.length);
        const samples = packets.map((raw, i) => runCase(inputs[i], shape, raw));
        groups[shape + "-" + n] = { samples, summary: aggregate(samples) };
      }
    }
    return { inputs: inputs(), zlib: process.versions.zlib, seeds: SEEDS, groups };
  } finally {
    fs.rmSync(temp, { recursive: true, force: true });
  }
}

function verify(report) {
  assert.deepEqual(report.inputs, inputs());
  assert.deepEqual(report.seeds, SEEDS);
  const keys = SHAPES.flatMap(shape => LENGTHS.map(n => shape + "-" + n));
  assert.deepEqual(Object.keys(report.groups), keys);
  for (const key of keys) {
    const { samples, summary } = report.groups[key];
    assert.deepEqual(summary, aggregate(samples));
    if (!key.startsWith("walk-")) assert.equal(summary.pending, SEEDS.length);
  }
  return report;
}

function encode(data) {
  return Buffer.from(JSON.stringify(data) + "\n");
}

function read() {
  const raw = fs.readFileSync(FILE);
  assert.equal(sha(raw), PIN);
  const result = verify(JSON.parse(raw));
  assert.deepEqual(encode(result), raw);
  return result;
}

module.exports = { read, simulate, aggregate, oracle, binaryHistory };

if (require.main === module) {
  const args = process.argv.slice(2);
  assert(args.length === 0 || (args.length === 1 && ["--measure", "--replay"].includes(args[0])));
  let report;
  if (args[0] === "--measure") {
    report = verify(measure());
    const raw = encode(report);
    fs.writeFileSync(FILE, raw, { flag: "wx" });
    console.log(sha(raw));
  } else {
    report = read();
    if (args[0] === "--replay") assert.deepEqual(verify(measure()), report);
  }
  for (const [name, group] of Object.entries(report.groups)) {
    const row = group.summary;
    console.log(name, row.pending, ...METRICS.map(k => [row[k].ratio, row[k].x10, row[k].x100].join("/")));
  }
}
