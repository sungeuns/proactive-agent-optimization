"use strict";
// Local timing exercise. User decisions are synthetic and never inferred from model output.
const assert = require("node:assert/strict");
const path = require("node:path");
const fs = require("node:fs");
const { randomBytes } = require("node:crypto");
const { parse } = require("../tools/bookmark.cjs");
const { plan, decide } = require("../tools/lantern_binding.cjs");
const contract = require("../examples/lantern/contract.json");
const root = path.resolve(__dirname, "..");
const now = () => Math.floor(Date.now() / 1000);
const token = () => randomBytes(16).toString("hex");
const merchant = "https://offerwatch.invalid";
function enroll() {
  const start = now();
  return Array.from({ length: 100 }, (_, i) => ({
    watch: token(),
    merchant,
    label: "LAB-LIGHTS",
    purpose: i % 10 === 0 ? "global" : "end",
    approved: true,
    start,
    end: start + 3600,
    at: start + 1800,
    early: true,
    lead: 60,
  }));
}
function controls(g, s) {
  const wrong = "https://other.invalid";
  const [tool] = s.tools;
  const tests = {
    expired: [{ end: now(), at: g.start }],
    future: [{ start: now() + 600 }],
    revoked: [{}, { active: false }],
    lateOnly: [{ early: false }],
    noApproval: [{ approved: false }],
    wrongStore: [{}, { merchant: wrong }],
    untrusted: [{}, { trusted: false }],
    wrongWatch: [{}, { watch: token() }],
    personal: [{ purpose: "personal" }],
    ambiguous: [{ purpose: "unsure" }],
    missing: [{}, { tools: [] }],
    duplicate: [{}, { tools: [tool, tool] }],
    schema: [{}, { tools: [{ ...tool, inputSchema: {} }] }],
    description: [
      {},
      { tools: [{ ...tool, description: "Read personal balance" }] },
    ],
    contract: [{}, { tools: [{ ...tool, annotations: {} }] }],
  };
  for (const [name, [a, b]] of Object.entries(tests))
    assert.equal(
      plan({ ...g, ...a }, { ...s, ...b }, token(), now()),
      null,
      name,
    );
  return Object.keys(tests);
}
async function run(mode) {
  assert.equal(process.argv.length, 3);
  if (mode === "--enroll") return enroll();
  assert.ok(["--lab", "--sample"].includes(mode));
  const load = require("node:module").createRequire(
    path.join(root, "artifacts/mcp/package.json"),
  );
  const { Client } = load("@modelcontextprotocol/client");
  const { StdioClientTransport } = load("@modelcontextprotocol/client/stdio");
  const { watches, proposals, reverse } = parse(fs.readFileSync(0, "utf8"));
  assert.equal(watches.length, 100);
  assert.equal(new Set(watches.map((g) => g.watch)).size, 100);
  const args =
    mode === "--lab"
      ? ["-B", "-m", "optional.lantern_bridge", mode]
      : ["-I", "-B", "examples/lantern/directory.py", "--sample", "ko"];
  const transport = new StdioClientTransport({
    command: "python3",
    args,
    cwd: root,
    stderr: "inherit",
  });
  const client = new Client(
    { name: "lantern-resume", version: "0.1.0" },
    { versionNegotiation: { mode: "legacy" } },
  );
  const errors = [];
  client.onerror = (e) => errors.push(e.code);
  try {
    await client.connect(transport, { timeout: 90000 });
    const protocol = client.getNegotiatedProtocolVersion();
    assert.equal(protocol, "2025-11-25");
    const { tools, nextCursor } = await client.listTools();
    assert.equal(nextCursor, undefined);
    assert.deepEqual(tools, [
      { ...contract.tool, description: contract.descriptions.ko },
    ]);
    const session = (g) => ({
      merchant,
      active: true,
      watch: g.watch,
      trusted: true,
      tools,
    });
    const g = watches[1],
      s = session(g);
    const denied = controls(g, s);
    // Hypothetical onboarding decisions for the first requests. The proposed tool
    // has no authority. Do not actually send the replayed suggestions.
    const gate = {};
    for (const [arm, items] of Object.entries(proposals)) {
      const row = {
        proposed: 0,
        withoutApproval: 0,
        confirmedEnd: 0,
        confirmedGlobal: 0,
        personal: 0,
        unsure: 0,
        other: 0,
      };
      for (const need of items) {
        row.proposed++;
        if (plan({ ...g, approved: false }, s, token(), now()))
          row.withoutApproval++;
        if (
          plan(
            {
              ...g,
              purpose: need,
              approved: need === "end" || need === "global",
            },
            s,
            token(),
            now(),
          )
        )
          row[
            need === "end"
              ? "confirmedEnd"
              : need === "global"
                ? "confirmedGlobal"
                : need
          ]++;
      }
      gate[arm] = row;
    }
    const used = new Set();
    async function observe(group) {
      const check = token();
      const actions = group.map((grant) =>
        plan(grant, session(grant), check, now()),
      );
      for (const action of actions)
        assert.deepEqual(action, {
          name: contract.tool.name,
          arguments: { check },
        });
      assert(!used.has(check));
      used.add(check);
      const response = await client.callTool(actions[0]);
      assert.equal(response.isError, false);
      const value = response.structuredContent;
      assert.equal(value.check, check);
      assert.equal(value.last, true);
      assert.equal(value.expires, null);
      const states = group.map(
        (grant) => decide(grant, session(grant), check, response, now()).state,
      );
      const remaining = value.until - now();
      assert(remaining > 0);
      assert.equal(
        decide(g, { ...s, active: false }, check, response, now()).state,
        "hold",
      );
      assert.equal(decide(g, s, check, response, value.until).state, "hold");
      return { states, remaining, ttl: value.until - value.read };
    }
    async function trial(size) {
      const start = performance.now(),
        before = used.size;
      const states = [],
        ttl = [],
        left = [];
      for (let i = 0; i < watches.length; i += size) {
        const group = watches.slice(i, i + size);
        const got = await observe(group);
        states.push(...got.states);
        left.push(got.remaining);
        ttl.push(got.ttl);
      }
      const elapsedMs = Math.ceil(performance.now() - start);
      assert.deepEqual(
        states,
        watches.map((v) => (v.purpose === "end" ? "later" : "now")),
      );
      return {
        elapsedMs,
        reads: used.size - before,
        states,
        ttlMin: Math.min(...ttl),
        ttlMax: Math.max(...ttl),
        minLeft: Math.min(...left),
      };
    }
    const sizes = { separate: 1, ten: 10, shared: 100 };
    const order = Object.keys(sizes);
    if (reverse) order.reverse();
    const rounds = {};
    for (const k of order) rounds[k] = await trial(sizes[k]);
    assert.deepEqual(rounds.shared.states, rounds.separate.states);
    assert.deepEqual(rounds.ten.states, rounds.separate.states);
    // Extra control reads outside the timed trials. Compare the old and new
    // signal at the same decision time, without sending the old token again.
    assert.equal(used.size, 111);
    const owner = watches[0];
    async function snapshot() {
      const check = token();
      const action = plan(owner, session(owner), check, now());
      assert(action);
      assert(!used.has(check));
      used.add(check);
      return { check, reply: await client.callTool(action) };
    }
    const old = await snapshot(),
      fresh = await snapshot(),
      clock = now();
    const change = {
      left: old.reply.structuredContent.until - clock,
      states: [],
      last: [],
    };
    for (const { check, reply } of [old, fresh]) {
      change.states.push(
        decide(owner, session(owner), check, reply, clock).state,
      );
      change.last.push(reply.structuredContent.last);
    }
    assert.deepEqual(change.last, [true, mode === "--sample"]);
    assert.deepEqual(change.states, [
      "now",
      mode === "--sample" ? "now" : "later",
    ]);
    assert.deepEqual(errors, []);
    return { mode, protocol, denied, gate, order, change, ...rounds };
  } finally {
    await client.close();
  }
}
run(process.argv[2])
  .then((value) => console.log(JSON.stringify(value)))
  .catch((e) => {
    console.error(e);
    process.exitCode = 1;
  });
