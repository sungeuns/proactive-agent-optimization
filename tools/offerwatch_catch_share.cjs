#!/usr/bin/env node
"use strict";
// Tiny offline exercise. Seller input and device-local state stay separate.
const fs = require("node:fs");
const { enroll } = require("./catch-share.js");
const repeat = require("./catch-share-repeat.js");
function valid(test) {
  if (!test) throw Error("Invalid input");
}
function keys(obj, list) {
  valid(obj !== null && typeof obj === "object" && !Array.isArray(obj));
  valid(Object.keys(obj).sort().join(" ") === list);
}
function read(fd) {
  const handle = typeof fd === "string" ? fs.openSync(fd, "r") : fd;
  try {
    const buf = Buffer.alloc(4000001);
    let n = 0;
    while (n < buf.length) {
      const size = fs.readSync(handle, buf, n, buf.length - n, null);
      if (!size) break;
      n += size;
    }
    valid(n < buf.length);
    return JSON.parse(
      new TextDecoder("utf-8", { fatal: true }).decode(buf.subarray(0, n)),
    );
  } finally {
    if (typeof fd === "string") fs.closeSync(handle);
  }
}
function sample(real) {
  const scope = "QLD:ULP:tenths",
    start = 177240,
    items = [["61477083", 1599]];
  const edits = [[178575, 0, 1559]];
  if (real) edits.push([178690, 0, 1599], [178710, 0, 1559]);
  return { scope, start, items, edits };
}
function policy() {
  return {
    scope: "QLD:ULP:tenths",
    watch: { id: "61477083", limit: 1579, since: 177240, active: true },
  };
}
function minute(text) {
  valid(/^(0|[1-9][0-9]{0,12})$/.test(text));
  return Number(text);
}
function offer(src, now) {
  keys(src, "edits items scope start");
  const { scope, start, items, edits } = src;
  const base = enroll(scope, start, items);
  valid(Array.isArray(edits) && edits.length <= 500000);
  // Simulation only: pass the publisher the log prefix visible at this minute.
  const log = edits.filter((row) => Array.isArray(row) && row[0] <= now);
  valid(
    edits.every(
      (row) =>
        Array.isArray(row) && row.length === 3 && Number.isSafeInteger(row[0]),
    ),
  );
  return { base, packet: repeat.publish(base, now, log) };
}
function device(p, now, wire, prior) {
  keys(p, "scope watch");
  keys(p.watch, "active id limit since");
  keys(wire, "base packet");
  if (prior !== null) {
    valid(prior.privateDeviceState === true && prior.proposal?.state);
    keys(prior.proposal.state, "checked id limit revoked scope since");
  }
  const view = repeat.open(wire.base, wire.packet, p.scope, now);
  const proposal = view.decide(p.watch, prior?.proposal.state);
  return { privateDeviceState: true, proposal };
}
function example(real) {
  const p = policy(),
    merchant = sample(real);
  const trace = [];
  let prior = null;
  for (const t of [178680, 178740, 178740]) {
    const wire = offer(merchant, t);
    const q = repeat
      .open(wire.base, wire.packet, p.scope, t)
      .quote(p.watch.id, p.watch.limit);
    const output = device(p, t, wire, prior);
    trace.push({ minute: t, ...q, action: output.proposal.action });
    prior = JSON.parse(JSON.stringify(output));
  }
  return trace;
}
function main(args) {
  const [mode] = args;
  if (mode === "demo" && args.length === 1)
    return { posted: example(true), withoutReturn: example(false) };
  if (mode === "sample" && args.length === 1) return sample(true);
  if (mode === "policy" && args.length === 1) return policy();
  if (mode === "publish" && args.length === 2)
    return offer(read(0), minute(args[1]));
  if (mode === "check" && (args.length === 3 || args.length === 4))
    return device(
      read(args[2]),
      minute(args[1]),
      read(0),
      args[3] ? read(args[3]) : null,
    );
  throw Error("Unsupported command");
}
if (require.main === module) {
  try {
    process.stdout.write(
      JSON.stringify(main(process.argv.slice(2)), null, 2) + "\n",
    );
  } catch {
    process.stderr.write(
      "Check the command, clock, trusted input files and previous device state. See the guide.\n",
    );
    process.exitCode = 1;
  }
}
module.exports = Object.freeze({ sample, policy, offer, device, example });
