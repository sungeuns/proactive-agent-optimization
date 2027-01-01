"use strict";
// Local storage experiment on known seller output. No network endpoint.
const { createHash } = require("node:crypto");
const { gzipSync, gunzipSync } = require("node:zlib");
const { inspect } = require("./agent.cjs");
const LIMIT = 12582912;
const size = (x) => gzipSync(x, { level: 6 });
const sha = (b) => createHash("sha256").update(b).digest("hex");
const assert = (ok) => { if (!ok) throw new Error("invalid local example"); };

function feasible(doc, catalogSize) {
  // Necessary conditions only. Even a plausible packet may tell a false story.
  let count = catalogSize;
  for (const [, , parts] of doc.rows) {
    count += parts.length;
    if (parts.some(([, high]) => high === 999999999999)) return false;
  }
  return count <= 150000;
}

function shrink(raw) {
  assert(typeof raw === "string" && Buffer.byteLength(raw) <= LIMIT);
  const doc = JSON.parse(raw);
  for (const row of doc.rows) {
    const parts = row[2];
    if (!parts.length) continue;
    const codes = [parts[0][0]];
    let previous = doc.at + 1;
    for (const [low, high, time] of parts) {
      codes.push(1 + high - low, previous - time);
      previous = time;
    }
    row[2] = codes;
  }
  const plain = size(raw);
  const delta = size(JSON.stringify(doc));
  const mode = Number(delta.length < plain.length);
  return { original: plain.length, bytes: Buffer.concat([Buffer.from([mode]), mode ? delta : plain]) };
}

function restore(bytes, pin) {
  assert(Buffer.isBuffer(bytes) && bytes.length > 1 && bytes.length <= LIMIT + 16384);
  assert(bytes[0] === 0 || bytes[0] === 1);
  const buf = gunzipSync(bytes.subarray(1), { maxOutputLength: LIMIT });
  let raw = buf.toString("utf8");
  if (bytes[0]) {
    const doc = JSON.parse(raw);
    assert(Array.isArray(doc.rows) && doc.rows.length <= 100);
    let remaining = 150000;
    for (const row of doc.rows) {
      assert(Array.isArray(row) && row.length === 3 && Array.isArray(row[2]));
      const codes = row[2];
      if (!codes.length) continue;
      assert(codes.length >= 3 && codes.length % 2 === 1);
      remaining -= (codes.length - 1) / 2;
      assert(remaining >= 0 && codes.every(n => Number.isSafeInteger(n) && n > 0));
      let left = codes[0], t = doc.at + 1;
      const parts = [];
      for (let i = 1; i < codes.length; i += 2) {
        const right = left + codes[i] - 1;
        t -= codes[i + 1];
        assert(Number.isSafeInteger(right) && Number.isSafeInteger(t));
        parts.push([left, right, t]);
        left = right + 1;
      }
      row[2] = parts;
    }
    raw = JSON.stringify(doc);
  }
  assert(Buffer.byteLength(raw) <= LIMIT && sha(raw) === pin);
  return raw;
}

function study(call) {
  const { watch, ledger } = call;
  const decision = inspect(watch);
  assert(decision.status !== "reject");
  const doc = JSON.parse(watch.packet);
  assert(feasible(doc, watch.catalog.length));
  const { bytes, original } = shrink(watch.packet);
  const recovered = restore(bytes, watch.pin);
  assert(recovered === watch.packet);
  const result = inspect({ ...watch, packet: recovered });
  assert(JSON.stringify(decision) === JSON.stringify(result));
  // Same metadata, retain opening price and time/price changes since the cutoff.
  const start = Math.max(doc.at - 10800000, doc.epoch);
  const items = new Map(doc.rows.map(([name]) => [name, [name, null, []]]));
  const prev = new Map();
  for (const [name, offset, price] of ledger) {
    const row = items.get(name);
    if (!row) continue;
    const when = doc.epoch + offset;
    if (when <= start) row[1] = price;
    else {
      const [t, price0] = prev.get(name);
      row[2].push([when - t, price - price0]);
    }
    prev.set(name, [Math.max(start, when), price]);
  }
  doc.rows = [...items.values()];
  const history = size(JSON.stringify(doc)).length;
  return { original, history, stored: bytes.length, mode: bytes[0], result };
}

module.exports = { shrink, restore, feasible, study };
if (require.main === module) {
  require("node:readline").createInterface({ input: process.stdin, crlfDelay: Infinity })
    .on("line", line => {
      try {
        assert(Buffer.byteLength(line) <= 32 * 1024 * 1024);
        console.log(JSON.stringify(study(JSON.parse(line))));
      } catch { console.log('{"status":"reject"}'); }
    });
}
