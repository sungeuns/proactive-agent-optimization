"use strict";
// Only fixed, synthetic local cases. Never log packets or private fields.
const { readFileSync } = require("node:fs");
const { isDeepStrictEqual: equal } = require("node:util");
const { inspect } = require("./agent.cjs");
const { createHash } = require("node:crypto");
const { study, shrink, restore, feasible } = require("./experiment.cjs");
const data = require("./vectors.json");
const [command = "demo", role, ...rest] = process.argv.slice(2);

function check(ok, label) {
  if (!ok) throw new Error(label);
}

function guards() {
  const sha = value => createHash("sha256").update(value).digest("hex");
  const at = 1700000160000;
  function example(name, count, high, accept) {
    const base = data.agent[0].call;
    const catalog = [["BOOK", 100000, high]];
    const parts = Array.from({length: count}, (_, i) =>
      [100000 + i, count === 1 ? high : 100000 + i, at - i]);
    const packet = JSON.stringify({
      ...JSON.parse(base.packet), at, catalog: sha(JSON.stringify(catalog)),
      firm: at + 5000, rows: [["BOOK", 100000, parts]], sale: at + 60000,
    });
    const call = { ...base, catalog, packet, pin: sha(packet), now: at };
    const expect = accept
      ? { status: "pending", pending: { sku: "BOOK", total: 100000, origin: at, at, until: at + 5000 } }
      : { status: "reject" };
    return { name, call, expect };
  }
  return [
    example("no larger amount exists", 1, 999999999999, false),
    example("opening would exceed ledger", 150000, 300000, false),
    example("opening fits exactly", 149999, 300000, true),
  ];
}

function examples(side) {
  return side === "guard" ? guards() : data[side];
}

function verify(side, lines) {
  const tests = examples(side);
  check(lines.length === tests.length, side + " response count");
  for (const [i, test] of tests.entries()) {
    let ok = false;
    try {
      ok = side === "seller"
        ? lines[i] === test.line
        : equal(JSON.parse(lines[i]), test.expect);
    } catch { /* result is malformed */ }
    check(ok, side + " row " + (i + 1) + " / " + test.name);
  }
  return { role: side, passed: tests.length };
}

// Extra necessary conditions beyond the frozen diagnostic baseline.
function screen(call) {
  const result = inspect(call);
  if (result.status === "reject") return result;
  return feasible(JSON.parse(call.packet), call.catalog.length) ? result : { status: "reject" };
}

function run() {
  if (command === "read" && !role) {
    require("node:readline").createInterface({input: process.stdin, crlfDelay: Infinity})
      .on("line", line => {
        try {
          check(Buffer.byteLength(line) <= 32 * 1024 * 1024, "size");
          console.log(JSON.stringify(screen(JSON.parse(line))));
        } catch { console.log('{"status":"reject"}'); }
      });
    return;
  }
  if (command === "demo" && !role) {
    const rows = data.agent.map(({ call }) => JSON.stringify(screen(call)));
    const { passed } = verify("agent", rows);
    const watch = data.agent[0].call;
    check(watch.packet === data.seller[0].line, "sample");
    const result = study({ watch, ledger: data.seller[0].call.ledger });
    check(equal(result.result, data.agent[0].expect), "restore");
    console.log(JSON.stringify({
      agent_checks: passed, seller_executed: false, sample: result.result,
      restored: true, sent: false,
    }));
    return;
  }
  if (command === "sample" && !role) {
    console.log(JSON.stringify(data.seller[0].call));
    return;
  }
  if (command === "size" && !role) {
    // One trusted local producer line. The checksum checks this round trip only.
    const line = readFileSync(0, "utf8");
    check(line.endsWith("\n") && line.length <= 12582913, "one seller line required");
    const raw = line.slice(0, -1);
    try {
      const doc = JSON.parse(raw);
      check(doc.format === "OfferWatch-Resume-preview-1" && Array.isArray(doc.rows), "seller");
      const { original, bytes } = shrink(raw);
      const local = createHash("sha256").update(raw).digest("hex");
      check(restore(bytes, local) === raw, "restore");
      console.log(JSON.stringify({
        gzip: original, packed: bytes.length, saved: original - bytes.length,
        restored: true, sent: false,
      }));
    } catch { check(false, "invalid local seller output"); }
    return;
  }
  check(!rest.length && ["seller", "agent", "guard"].includes(role), "usage");
  if (command === "cases") {
    for (const row of examples(role)) console.log(JSON.stringify(row.call));
  } else if (command === "verify") {
    const raw = readFileSync(0, "utf8");
    check(raw.endsWith("\n"), "missing final newline");
    console.log(JSON.stringify(verify(role, raw.slice(0, -1).split("\n"))));
  } else check(false, "usage");
}

module.exports = { screen };
if (require.main === module) {
  try {
    run();
  } catch (err) {
    if (err.message === "usage") console.error("node check.cjs [sample|size|read|cases|verify seller|agent|guard]");
    else console.error("Check failed / " + err.message);
    process.exitCode = 1;
  }
}
