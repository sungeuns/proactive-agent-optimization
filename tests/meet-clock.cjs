"use strict";
// Optional wall-clock smoke run. All inputs and quotes are synthetic.
// Each worker exits before the next one is started. The parent stores only a
// serialized checkpoint, never an active object, browser or credentials.
const assert = require("node:assert/strict");
const { spawnSync } = require("node:child_process");
const { setTimeout: pause } = require("node:timers/promises");
const A = require("../tools/aisle.js"),
  W = require("../tools/when.js"),
  M = require("../tools/meet.js");
const { book } = require("../tools/carry_agent.cjs");
const now = () => Math.floor(Date.now() / 1000);
function fixture(created) {
  const t = (n) => created + n;
  const scope = { store: "test", country: "KR", currency: "KRW", edition: "one" };
  const notice = W.publish({
    approved: true,
    created,
    scope,
    windows: [
      ["LAMP", t(2), t(7)],
      ["MUG", t(8), t(13)],
    ],
  });
  const calendar = M.publish({
    notice,
    benefits: [
      [t(3), t(7)],
      [t(9), t(13)],
    ],
    approved: true,
  });
  const grant = {
    created,
    scope,
    approved: true,
    registeredAt: created,
    registeredStep: created,
    until: t(14),
    reserve: 1,
    maxAge: 4,
    maxReads: 2,
    maxMessages: 0,
    localId: "demo",
    items: ["LAMP", "MUG"].map((item) => ({
      item,
      price: "110000",
      ceiling: "100000",
      approved: true,
    })),
    parts: 1,
    index: 0,
    calendarApproved: true,
    slack: 1,
    slots: [t(3), t(9)],
  };
  return { calendar, grant };
}
function run({ created, mode, saved }) {
  const { calendar, grant } = fixture(created);
  const agent = book(calendar, grant, saved);
  const when = now(),
    poll = agent.wake(when);
  const item = mode === "first" ? "LAMP" : "MUG";
  let hit = null;
  if (mode === "register") assert.equal(poll.next, created + 3);
  if (mode === "first" || mode === "last") {
    assert.equal(poll.state, "refresh");
    const step = poll.request.step;
    assert.equal(step, created + (mode === "first" ? 3 : 9));
    if (mode === "first") assert.equal(poll.next, created + 9);
    const prices = grant.items.map(({ item: key }) => [key, key === item ? "98000" : "110000"]);
    const table = A.create({
      scope: grant.scope,
      approved: true,
      parts: 1,
      step,
      observedAt: step,
      validUntil: step + 4,
      prices,
    });
    const result = agent.refresh(poll.request, table, now());
    assert.equal(result.tasks.length, 1);
    const task = result.tasks[0];
    const quote = {
      ...grant.scope,
      forTask: task,
      price: "98000",
      item,
      quantity: 1,
      extra: "2000",
      total: "100000",
      available: true,
      step,
      observedAt: now(),
    };
    assert.equal(task.item, item);
    assert(agent.accepts(task, quote, now()));
    assert(!agent.accepts(task, quote, now()));
    hit = item;
  } else if (mode === "drop") {
    assert.equal(poll.state, "refresh");
  } else if (mode === "restored") {
    assert.equal(poll.state, "wait");
    assert.equal(poll.next, created + 9);
    assert.equal(agent.status().reads, 1);
  } else if (mode === "miss") {
    assert.equal(poll.state, "wait");
    assert.equal(poll.next, created + 9);
    assert.equal(agent.status().reads, 0);
  } else if (mode === "closed") assert.equal(poll.state, "closed");
  else assert.equal(mode, "register");
  return {
    pid: process.pid,
    mode,
    elapsed: when - created,
    state: poll.state,
    reads: agent.status().reads,
    hit,
    saved: agent.checkpoint(),
  };
}
async function trial() {
  const created = now(),
    logs = [];
  function call(mode, saved) {
    const child = spawnSync(process.execPath, [__filename, "--worker"], {
      input: JSON.stringify({ created, mode, saved }),
      encoding: "utf8",
      timeout: 4000,
    });
    assert.equal(child.status, 0, child.stderr || String(child.error));
    const { saved: checkpoint, ...record } = JSON.parse(child.stdout);
    logs.push(record);
    return checkpoint;
  }
  const until = async (delta) => {
    const due = (created + delta) * 1000 + 60;
    while (Date.now() < due) await pause(due - Date.now());
  };
  const initial = call("register");
  await until(3);
  const first = call("first", initial);
  call("restored", first);
  const charged = call("drop", initial);
  call("restored", charged);
  await until(6);
  const missed = call("miss", initial);
  await until(9);
  const complete = call("last", first);
  call("closed", complete);
  const after = call("last", missed);
  assert.equal(after.state.reads, 1);
  assert.equal(complete.state.reads, 2);
  assert.equal(new Set(logs.map((x) => x.pid)).size, logs.length);
  console.table(logs);
}
if (process.argv[2] === "--worker")
  process.stdout.write(JSON.stringify(run(JSON.parse(require("node:fs").readFileSync(0, "utf8")))));
else
  trial().catch((e) => {
    console.error(e);
    process.exitCode = 1;
  });
