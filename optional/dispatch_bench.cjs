"use strict";
// Trusted fixture data only. Child processes share no private state.
// Each invocation reads one public update and fresh copies of private checkpoints.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const os = require("node:os");
const { createHash } = require("node:crypto");
const { spawnSync } = require("node:child_process");
const { setTimeout: delay, setImmediate: yieldTurn } = require("node:timers/promises");
const { watch, prepare } = require("../tools/stamp_agent.cjs");
const S = require("../tools/stamp.js");
const R = require("../tools/rung.js");

const file = (name) => path.join(__dirname, "..", name);
const digest = (s) => createHash("sha256").update(s).digest("hex");
const results = file("results/measured/dispatch-bench.json");
const plan = "research/dispatch-bench-plan.ko.md";
const source = "results/measured/rung-store.json";
const inputs = () =>
  Object.fromEntries(
    [
      plan,
      source,
      "optional/dispatch_bench.cjs",
      "tools/stamp_agent.cjs",
      "tools/stamp.js",
      "tools/rung.js",
      "tools/rejoin_agent.cjs",
      "tools/patrol.cjs",
      "tools/switch.cjs",
    ].map((name) => [name, digest(fs.readFileSync(file(name)))]),
  );
const cases = [
  [1, 1],
  [8, 8, "store"],
  [100, 1],
  [100, 2],
  [100, 4],
  [100, 8],
  [64, 64],
  [500, 4],
  [500, 16],
  [1000, 16],
  [1000, 256],
  [1000, 256, "html"],
  [1000, 256, "stamp"],
  [1000, 256, "slow"],
  [2000, 1],
  [2000, 512],
  [2000, 512, "hot"],
];
const arms = ["single", "chunk", "shared"];
const orders = ["012", "021", "102", "120", "201", "210"];
const stages = ["first", "warm", "deadline"];
const at = 12000,
  maxAge = 60000,
  limit = 100;

async function fixture([size, count, kind = "spread"]) {
  const market = ["shop", "day", "KRW", "special"],
    until = 80000;
  const method =
    kind === "stamp" ? "json" : R.method(kind === "html" ? "totalSafe" : "totalJSON", 500);
  let frames, carts;
  if (kind === "store") {
    const P = require("../tools/patrol.cjs");
    const store = require(file(source)).stores[0];
    const recorder = P.recorder();
    store.samples.slice(0, 3).forEach(recorder.push);
    carts = store.carts[2]["63122"].map(([sku, ...a]) => [sku, ...a.map(Number)]);
    frames = P.project(recorder.finish(), "special").map((frame) =>
      frame.map((q, i) => [carts[i][0], ...(q ?? [null, null])]),
    );
    assert.deepEqual(
      frames[2],
      carts.map(([sku, p, total, f]) => [sku, p, f]),
    );
  } else {
    frames = [0, 1, 2].map((t) =>
      Array.from({ length: size }, (_, i) => ["P" + i, (t < 2 ? 10700 : 9700) + (i % 89), 199]),
    );
    carts = frames[2].map(([sku, p, f]) => [sku, p, p + f, f]);
  }
  assert.equal(carts.length, size);
  let state = null;
  const docs = frames.map((rows, i) => {
    state = S.next(state, { approved: true, market, rows, at: at - 2000 + 1000 * i, until });
    return kind === "stamp" ? S.pack(state, method) : R.pack(state, R.parse(method));
  });
  // Prepare the *prior* revision only, outside timed child processes.
  const offer = prepare(docs[0], method);
  const registrations = [];
  for (let i = 0; i < count; i++) {
    const index = kind === "hot" && i % 5 !== 4 ? 0 : Math.floor(((i + 0.5) * size) / count);
    const row = carts[index];
    const policy = {
      approved: true,
      budget: kind === "store" || i % 4 === 0 ? 10000 : 9500,
      checks: 1,
      feeAge: maxAge,
      item: row[0],
      localId: "W" + i,
      market,
      maxAge,
      method,
      registered: at - 3000,
      reserve: 0,
      until,
    };
    let saved;
    const outcome = await watch(policy).accept({
      offer,
      signal: new AbortController().signal,
      clock: () => at - 2000,
      save: (s) => {
        saved = JSON.stringify(s);
      },
      quote: assert.fail,
      report: assert.fail,
    });
    assert.equal(outcome, "held");
    assert(saved);
    registrations.push({ policy, saved, row });
  }
  return { text: docs[2], method, registrations, ms: kind === "slow" ? 2 : 0 };
}

function summary(input) {
  const raw = JSON.stringify(input);
  return {
    sha256: digest(raw),
    bytes: Buffer.byteLength(input.text),
    eligible: input.registrations.filter(({ policy, row }) => row[2] <= policy.budget).length,
  };
}
async function trial({ text, method, registrations, ms }, arm, short) {
  assert(arms.includes(arm));
  const db = new Map(registrations.map(({ policy, saved }) => [policy.localId, saved]));
  const remaining = short ? limit : maxAge;
  const deadline = at + maxAge;
  let started = 0,
    saves = 0,
    calls = 0,
    reports = 0,
    offer;
  const zero = performance.now();
  const clock = () => deadline - remaining + Math.floor(performance.now() - zero);
  for (const { policy, row } of registrations) {
    if (short && clock() >= deadline) break;
    if (arm !== "single" && (!offer || (arm === "chunk" && started % 16 === 0)))
      offer = prepare(text, method);
    started++;
    const { item, localId, budget } = policy;
    const eligible = row[2] <= budget;
    let requested = false,
      shown = false;
    const instance = watch(policy, JSON.parse(db.get(localId)));
    const args = {
      ...(offer ? { offer } : { text }),
      clock,
      signal: new AbortController().signal,
      save(value) {
        assert.equal(value.state.memory.rev, 3);
        db.set(localId, JSON.stringify(value));
        saves++;
      },
      async quote(req, signal) {
        assert(
          eligible && !requested && req.item === item && req.rev === 3 && req.before === deadline,
        );
        const checkpoint = JSON.parse(db.get(localId)).state;
        assert(checkpoint.spent === 1 && !checkpoint.done);
        if (clock() >= deadline) throw new DOMException("Late", "TimeoutError");
        requested = true;
        calls++;
        if (ms) await delay(ms, undefined, { signal });
        return { forRequest: req, observedAt: clock(), row: [...row] };
      },
      report(n) {
        assert(eligible && !shown && requested && n.item === item && n.localId === localId);
        assert(n.total === row[2] && n.total <= budget && n.before === deadline);
        assert(JSON.parse(db.get(localId)).state.done);
        if (clock() >= n.before) throw new DOMException("Late", "TimeoutError");
        shown = true;
        reports++;
      },
    };
    try {
      const result = await instance.accept(args);
      assert(result === (eligible ? "reported" : "held") || (short && result === "late"));
    } catch (e) {
      // A delayed quote can be cancelled by AbortSignal.timeout at the boundary.
      if (!(short && e.name === "TimeoutError")) throw e;
    }
    if (!short) assert(eligible === requested && eligible === shown);
  }
  const us = Math.round((performance.now() - zero) * 1000);
  return { us, started, saves, calls, reports };
}

async function runOrder(input, order) {
  assert(orders.includes(order));
  const result = { order };
  for (const stage of stages) {
    const row = (result[stage] = {});
    for (const i of order) {
      await yieldTurn();
      row[arms[i]] = await trial(input, arms[i], stage === "deadline");
    }
  }
  return result;
}

function runChild(input, order) {
  const child = spawnSync(process.execPath, [__filename, "--child", order], {
    input: JSON.stringify(input),
    encoding: "utf8",
    timeout: 120000,
  });
  if (child.error) throw child.error;
  assert.equal(child.status, 0, child.stderr);
  return JSON.parse(child.stdout);
}

function verifyBlock(block, scenario, input) {
  const [, n] = scenario;
  const expected = summary(input);
  assert.deepEqual(block.scenario, scenario);
  assert.deepEqual(block.input, expected);
  assert.deepEqual(
    block.runs.map((r) => r.order),
    orders,
  );
  for (const run of block.runs)
    for (const stage of stages) {
      const data = run[stage];
      assert.deepEqual(
        Object.keys(data),
        [...run.order].map((i) => arms[i]),
      );
      for (const arm of arms) {
        const { us, started, saves, calls, reports } = data[arm];
        assert([us, started, saves, calls, reports].every(Number.isSafeInteger));
        assert(
          us > 0 &&
            started >= 0 &&
            started <= n &&
            reports >= 0 &&
            reports <= calls &&
            calls <= expected.eligible &&
            calls <= started,
        );
        assert(saves >= calls + reports && saves <= started + calls);
        if (stage !== "deadline") {
          assert.equal(started, n);
          assert.equal(saves, n + expected.eligible);
          assert.equal(reports, expected.eligible);
        } else {
          const available = input.registrations
            .slice(0, started)
            .filter(({ policy, row }) => row[2] <= policy.budget).length;
          assert(calls <= available && reports >= available - 1);
        }
      }
    }
}
const median = (a) => {
  const b = a.toSorted((x, y) => x - y);
  return (b[Math.floor((b.length - 1) / 2)] + b[Math.floor(b.length / 2)]) / 2;
};
function describe(block) {
  const { scenario, input, runs } = block;
  const medians = (stage, k, front = false) =>
    arms.map((arm, i) =>
      median(runs.filter((r) => !front || Number(r.order[0]) === i).map((r) => r[stage][arm][k])),
    );
  const warmUs = medians("warm", "us");
  return {
    scenario,
    ...input,
    firstUs: medians("first", "us", true),
    warmUs,
    speed: warmUs.slice(0, 2).map((t) => +(t / warmUs[2]).toFixed(2)),
    calls: medians("deadline", "calls"),
    reports: medians("deadline", "reports"),
  };
}
async function main(mode) {
  assert(["--check", "--measure", "--record"].includes(mode));
  const checking = mode === "--check";
  const raw = checking
    ? JSON.parse(fs.readFileSync(results, "utf8"))
    : {
        sources: inputs(),
        limit,
        node: process.version,
        cpu: os.cpus()[0].model,
        platform: process.platform,
        blocks: [],
      };
  assert.equal(raw.limit, limit);
  // The executable sources describe the build that produced the timings.
  // Allow later runtime revisions when the plan, data, harness, replayed
  // document and every private registration still reproduce byte for byte.
  const current = inputs();
  for (const [name, hash] of Object.entries(current)) {
    assert.match(raw.sources[name], /^[0-9a-f]{64}$/);
    if (!checking || !name.startsWith("tools/")) assert.equal(raw.sources[name], hash);
    else if (raw.sources[name] !== hash) console.warn("Measured on another revision of", name);
  }
  if (checking) assert.equal(raw.blocks.length, cases.length);
  for (const [i, scenario] of cases.entries()) {
    const input = await fixture(scenario);
    if (!checking)
      raw.blocks.push({
        scenario,
        input: summary(input),
        runs: orders.map((order) => runChild(input, order)),
      });
    const block = raw.blocks[i];
    verifyBlock(block, scenario, input);
    console.log(JSON.stringify(describe(block)));
  }
  assert.deepEqual(current, inputs());
  if (mode === "--record") fs.writeFileSync(results, JSON.stringify(raw) + "\n", { flag: "wx" });
}

module.exports = {
  fixture,
  trial,
  runOrder,
  summary,
  verifyBlock,
  describe,
  cases,
  orders,
  arms,
  stages,
};
if (require.main === module) {
  const [, , mode, order] = process.argv;
  const task =
    mode === "--child"
      ? runOrder(JSON.parse(fs.readFileSync(0, "utf8")), order).then((data) =>
          console.log(JSON.stringify(data)),
        )
      : main(mode);
  task.catch((e) => {
    console.error(e);
    process.exitCode = 1;
  });
}
