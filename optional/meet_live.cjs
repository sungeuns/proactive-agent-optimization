"use strict";
const assert = require("node:assert/strict"),
  fs = require("node:fs"),
  path = require("node:path");
const { lab } = require("./postage_live.cjs"),
  { palette } = require("./pricewindow_live.cjs");
const { scope, register: enroll, settle } = require("./since_live.cjs");
const W = require("../tools/when.js"),
  M = require("../tools/meet.js"),
  A = require("../tools/aisle.js"),
  C = require("../tools/carry.js");
const { subscribe } = require("../tools/carry_agent.cjs");
const { audit, fixed } = require("./when_live.cjs");
const menus = ["daily", "fixed", "stale", "even", "sale", "only", "both", "mixed"];
// Campaigns supply only the announced sale periods and the store-wide
// favorable shipping dates. A later out-of-stock or change is NOT an input.
const calendars = [
  {
    A: [
      [
        [1, 6],
        [1, 5],
        [2, 6],
        [8, 9],
        [9, 11],
      ],
      [[3, 11]],
    ],
    B: [
      [[3, 11], [3, 6], null, [3, 11], [3, 11]],
      [
        [1, 3],
        [5, 11],
      ],
    ],
  },
  {
    A: [
      [
        [2, 6],
        [4, 8],
        [7, 9],
        [1, 3],
        [9, 11],
      ],
      [
        [2, 4],
        [6, 8],
        [10, 11],
      ],
    ],
    B: [
      [[2, 5], [6, 9], null, [1, 6], [7, 11]],
      [
        [1, 3],
        [5, 7],
        [9, 11],
      ],
    ],
  },
];
function forecast(panel, store, budget = 2) {
  const [sale, benefits] = calendars[panel][store];
  const created = 1800000000,
    at = (t) => created + t * 3600;
  const slots = Array.from({ length: 10 }, (_, i) => at(i + 1));
  const windows = sale.flatMap((p, i) => (p ? [[store + i, ...p.map(at)]] : []));
  const notice = W.publish({ scope, created, windows, approved: true });
  const text = M.publish({ notice, benefits: benefits.map((p) => p.map(at)), approved: true });
  const settings = {
    slots,
    scope,
    created,
    approved: true,
    budget,
    reserve: 10,
    registeredAt: created,
    until: at(12),
    items: sale.map((_, i) => store + i),
  };
  const r = M.review(text, settings);
  return {
    sale: r.sale.times.map((t) => slots.indexOf(t) + 1),
    both: r.steps,
    bytes: Buffer.byteLength(text),
    saleBytes: Buffer.byteLength(notice),
  };
}
function register(panel, first) {
  const group = enroll(null, first, menus, () => require("../tools/aisle_agent.cjs").watch);
  const store = first.rows[0].id[0];
  const f = forecast(panel, store);
  group.plans = {};
  group.sessions = new Map();
  for (const x of group.entries) {
    x.when = { all: "Now", late: "Delay", lost: "Loss" }[x.when];
    const key = x.mode + x.when;
    if (!group.sessions.has(key)) {
      const { mode, when } = x;
      const { scope, registeredStep, registeredAt, until, reserve, maxAge } = x.config;
      const steps = {
        daily: [1, 2, 3, 4, 5, 6, 7, 8, 9, 10],
        fixed: [3, 7],
        even: [3, 7],
        sale: f.sale,
        only: f.both,
        both: f.both,
        mixed: forecast(panel, store, 1).both,
      }[mode];
      const pushes = !["daily", "fixed", "only"].includes(mode);
      const grant = {
        scope,
        registeredStep,
        registeredAt,
        until,
        reserve,
        maxAge,
        localId: key,
        matchingOnly: true,
        parts: 1,
        index: 0,
        approved: true,
        maxMessages: pushes ? 10 : 0,
        maxReads: mode === "daily" ? 10 : 2,
        items: first.rows.map(({ id, price }) => ({
          item: id,
          price,
          ceiling: "100000",
          approved: true,
        })),
      };
      if (steps) grant.schedule = { approved: true, steps, useFree: mode === "mixed" };
      const log = (group.plans[key] = {
        planned: steps ?? [],
        sent: [],
        arrival: [],
        reads: [],
        used: [],
        bytes: 0,
        readBytes: 0,
        calendar:
          mode === "sale" ? f.saleBytes : ["mixed", "only", "both"].includes(mode) ? f.bytes : 0,
      });
      group.sessions.set(key, { agent: subscribe(grant), grant, log, mode, when, pushes });
    }
    x.session = group.sessions.get(key);
    x.times = x.session.log.used;
  }
  return group;
}
function select(group, r) {
  const { step, now, observedAt, deadline: validUntil } = r;
  group.step = step;
  const oldFee = group.fee;
  group.fee = r.terms.fee;
  const prices = r.rows.filter((x) => x.stock).map((x) => [x.id, x.price]);
  const full = A.create({ scope, step, observedAt, validUntil, parts: 1, prices, approved: true });
  group.files.push(full);
  const packet =
    step > 0 && step <= 10
      ? C.issue(group.files, { kind: "below", approved: true, termsChanged: oldFee !== group.fee })
          .packets[0]?.text
      : null;
  for (const s of group.sessions.values()) {
    const { grant, when, log } = s;
    s.tasks = [];
    if (!step || step > 10) continue;
    if (step === 6) s.agent = subscribe(grant, JSON.parse(JSON.stringify(s.agent.checkpoint())));
    if (s.pushes && packet) {
      log.sent.push(step);
      log.bytes += Buffer.byteLength(packet);
    }
    let incoming = s.pushes ? packet : null;
    if (when === "Delay") {
      const last = s.previous;
      s.previous = incoming;
      incoming = last;
    }
    if (when === "Loss" && log.sent.length === 1) incoming = null;
    function apply(result) {
      if (result.state === "refresh") {
        assert(!log.reads.includes(step));
        log.reads.push(step);
        log.readBytes += Buffer.byteLength(full);
        result = s.agent.refresh(result.request, full, now);
      }
      if (result.tasks) {
        assert(!log.used.includes(step));
        log.used.push(step);
        s.tasks = result.tasks;
      }
    }
    if (incoming) {
      log.arrival.push(step);
      apply(s.agent.receive(incoming, now));
      assert(["old", "closed"].includes(s.agent.receive(incoming, now).state));
    }
    if (grant.schedule) {
      apply(s.agent.advance(step, now));
      assert(["old", "closed"].includes(s.agent.advance(step, now).state));
    }
    assert.equal(s.agent.status().reads, log.reads.length);
  }
  return group.entries.map((x) => {
    x.watch = x.session.agent;
    x.task = x.session.tasks.find((t) => t.item === x.item);
    return x.task?.price ?? null;
  });
}
const trial = (panel) => ({ register: (_, first) => register(panel, first), select, settle });
const pins = [
  [
    "cd627d69ef5e4d07d4844856835fed22634456e3cf889d591347b673fd9c8238",
    "419c0f87fd8e3d6d5ff88809f79e5c8d56ea21a86ed32c5bae067b32ee1a799c",
  ],
  [
    "3f9d794ad2e26078502e83df85090d9c8d78b907c3517899cd830bdd984183c8",
    "b79f12972dfa15e2741eeeba94a99b069753935906f6632be8f0b6222b3b20f4",
  ],
];
const file = (panel, repeat) =>
  path.resolve(
    __dirname,
    "../results/measured/meet-" + (panel ? "shift" : "live") + (repeat ? "-repeat" : "") + ".json",
  );
function load(panel, repeat) {
  const raw = fs.readFileSync(file(panel, repeat));
  assert.equal(
    require("node:crypto").createHash("sha256").update(raw).digest("hex"),
    pins[panel][repeat],
  );
  return JSON.parse(raw);
}
function report(panel) {
  const first = audit(load(panel, 0), trial(panel)),
    second = audit(load(panel, 1), trial(panel));
  for (const k of ["summary", "histories", "schedules", "bounds"])
    assert.deepEqual(first[k], second[k]);
  const { diagnostics, timings, version } = second;
  const best = {};
  for (const store of ["A", "B"])
    best[store] = fixed(
      Array.from({ length: 5 }, (_, i) => first.histories[store + i + "-dailyNow"].eligible),
      2,
    );
  return { pins: pins[panel], ...first, best, repeat: { diagnostics, timings, version } };
}
if (require.main === module) {
  const mode = process.argv[2],
    panel = Number(process.argv[3] ?? 0);
  if (mode === "--lab")
    lab({ ...trial(panel), palette }).catch((e) => {
      console.error(e);
      process.stdin.destroy();
      process.exitCode = 1;
    });
  else if (mode === "--pipe")
    console.table(audit(JSON.parse(fs.readFileSync(0)), trial(panel)).summary);
  else
    for (const p of [0, 1]) {
      const result = report(p),
        dest = path.resolve(__dirname, "../results/meet-" + (p ? "shift" : "live") + ".json");
      if (mode === "--record") fs.writeFileSync(dest, JSON.stringify(result, null, 2) + "\n");
      else assert.deepEqual(result, JSON.parse(fs.readFileSync(dest)));
      console.table(result.summary);
    }
}
module.exports = { forecast, trial, load, report };
