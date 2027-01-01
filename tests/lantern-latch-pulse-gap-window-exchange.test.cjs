"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const { createHash } = require("node:crypto");
const { gzipSync } = require("node:zlib");
const { join } = require("node:path");
const { execFileSync } = require("node:child_process");
const folder = join(__dirname, "../examples/resume");
const { shrink, restore, study, feasible } = require(join(folder, "experiment.cjs"));
const { inspect } = require(join(folder, "agent.cjs"));
const { seller, agent } = require(join(folder, "vectors.json"));
const cmd = (args, input) => execFileSync(process.execPath, ["check.cjs", ...args], {
  cwd: folder, input, stdio: ["pipe", "pipe", "pipe"], encoding: "utf8", maxBuffer: 32 * 1024 * 1024,
});
const pin = raw => createHash("sha256").update(raw).digest("hex");

test("all 40 local calls and the exact canonical seller fixtures", () => {
  for (const { call, expect, name } of agent) assert.deepEqual(inspect(call), expect, name);
  assert.equal(agent.length, 40);
  assert.equal(seller.length, 18);
  const demo = JSON.parse(cmd([]));
  assert.equal(demo.agent_checks, 40);
  assert.equal(demo.sent, false);
  assert.deepEqual(JSON.parse(cmd(["sample"])), seller[0].call);
  assert.equal(JSON.parse(cmd(["size"], seller[0].line + "\n")).restored, true);
  assert.throws(() => cmd(["size"], "{}\n"));
  for (const [side, cases] of Object.entries({ agent, seller })) {
    const inputs = cmd(["cases", side]).trimEnd().split("\n");
    assert.deepEqual(inputs.map(v => JSON.parse(v)), cases.map(c => c.call));
    const lines = cases.map(c => c.line ?? JSON.stringify(c.expect)).join("\n") + "\n";
    assert.equal(JSON.parse(cmd(["verify", side], lines)).passed, cases.length);
    for (const invalid of ["", "{}\n" + lines, lines.slice(1), lines.slice(0, -1)])
      assert.throws(() => cmd(["verify", side], invalid));
  }
});

test("separate checks reject two impossible histories but keep the largest valid one", () => {
  const cases = cmd(["cases", "guard"]);
  const lines = cmd(["read"], cases);
  assert.equal(JSON.parse(cmd(["verify", "guard"], lines)).passed, 3);
  const loose = cases.trimEnd().split("\n").map(line => JSON.stringify(inspect(JSON.parse(line)))).join("\n") + "\n";
  assert.throws(() => cmd(["verify", "guard"], loose));
});

test("recovery uses all rows, checks the original pin and refuses broken encodings", () => {
  for (const { line } of seller.filter(({ line }) => JSON.parse(line).rows)) {
    const { original, bytes } = shrink(line);
    assert.ok(bytes.length <= original + 1);
    assert.equal(restore(bytes, pin(line)), line);
    assert.throws(() => restore(bytes, "0".repeat(64)));
    assert.throws(() => restore(bytes.subarray(0, bytes.length - 1), pin(line)));
  }
  for (const [mode, codes] of [[1,[3]], [1,[2,3]], [1,[2,0,1]], [1,[2,4,-1]], [2,[]]]) {
    const body = gzipSync(JSON.stringify({ at: 100, rows: [["A",1,codes]] }));
    assert.throws(() => restore(Buffer.concat([Buffer.from([mode]),body]), pin("")));
  }
  const r = study({ ledger: seller[0].call.ledger, watch: agent[0].call });
  assert.deepEqual(r.result, agent[0].expect);
});

test("a syntactically valid packet may lack any possible prior price", () => {
  const top = 999999999999;
  const catalog = [["A",1,top]];
  const original = agent[0].call;
  const doc = { ...JSON.parse(original.packet), catalog: pin(JSON.stringify(catalog)),
    rows: [["A",1,[[1,top,1700000002000]]]] };
  const packet = JSON.stringify(doc);
  const watch = { ...original, catalog, packet, sku:"A", pin:pin(packet) };
  assert.equal(inspect(watch).status, "pending");
  assert.equal(feasible(doc, 1), false);
  const { screen } = require(join(folder, "check.cjs"));
  assert.deepEqual(screen(watch), { status: "reject" });
  for (const example of agent) assert.deepEqual(screen(example.call), example.expect);
  const input = [watch, agent[0].call].map(r => JSON.stringify(r)).join("\n") + "\n";
  assert.deepEqual(cmd(["read"], input).trimEnd().split("\n").map(v => JSON.parse(v)),
    [{status: "reject"}, agent[0].expect]);
  assert.throws(() => study({ watch, ledger: [["A",0,1]] }));
  const parts = Array(149999).fill([1,1,2]);
  assert.equal(feasible({rows:[["A",1,parts]]}, 2), false);
  assert.equal(feasible({rows:[["A",1,parts]]}, 1), true);
});
