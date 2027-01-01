"use strict";
// One local scheduler per merchant grant. The host provides the clock,
// authenticated publication, exclusive ownership and durable checkpoint.
const { createHash } = require("node:crypto");
const When = require("./when.js");
function check(ok) {
  if (!ok) throw Error("등록 정보, 발행판 또는 저장한 상태를 확인하세요.");
}
const tick = (n) => Number.isSafeInteger(n) && n >= 0;
function timer(text, grant, saved) {
  const {
    scope,
    created,
    items,
    registeredAt,
    until,
    budget,
    reserve,
    slots,
    slack,
    strategy,
    preferStarts = false,
    localId,
  } = grant;
  check(typeof localId === "string" && /^[a-zA-Z0-9._-]{1,64}$/.test(localId));
  check(
    tick(slack) && slack < reserve && ["spread", "announced", "hold", "buffer"].includes(strategy),
  );
  const review = When.review(text, grant);
  const times =
    strategy === "spread"
      ? When.plan({ slots, budget, windows: [] }).times
      : strategy === "announced"
        ? review.times
        : require("./mixed.js").compare(text, grant)[strategy].times;
  for (let i = 1; i < slots.length; i++) check(slots[i] > slots[i - 1] + slack);
  const config = JSON.stringify([
    "when-1",
    localId,
    text,
    scope,
    created,
    items,
    registeredAt,
    until,
    budget,
    reserve,
    slots,
    slack,
    strategy,
    preferStarts,
    times,
  ]);
  const bind = (state) =>
    createHash("sha256").update(config).update(JSON.stringify(state)).digest("hex");
  let cursor = 0,
    now = Math.max(registeredAt, created),
    stopped = false;
  if (saved !== undefined) {
    check(
      Array.isArray(saved?.state) && saved.state.length === 3 && saved.binding === bind(saved.state),
    );
    const [position, clock, closed] = saved.state;
    check(
      tick(position) &&
        position <= times.length &&
        tick(clock) &&
        clock >= now &&
        typeof closed === "boolean",
    );
    cursor = position;
    now = clock;
    stopped = closed;
  }
  function checkpoint() {
    const state = [cursor, now, stopped];
    return { state, binding: bind(state) };
  }
  function stop() {
    stopped = true;
  }
  function advance(at) {
    check(tick(at) && at >= now);
    now = at;
    if (stopped || now >= until - reserve) {
      stop();
      return { state: "closed" };
    }
    // No burst of catch-up requests after a device wakes from sleep.
    while (cursor < times.length && times[cursor] + slack < now) cursor++;
    if (cursor >= times.length) {
      stop();
      return { state: "closed" };
    }
    const due = times[cursor];
    if (now < due) return { state: "wait", due };
    cursor++;
    return { state: "read", due, next: times[cursor] ?? null };
  }
  return Object.freeze({ advance, stop, checkpoint, times: Object.freeze(times) });
}
function sample() {
  const scope = { store: "demo", country: "KR", currency: "KRW", edition: "one" };
  const created = 1800000000;
  const slots = Array.from({ length: 10 }, (_, i) => created + 60 * (i + 1));
  const windows = [
    [1, 3],
    [2, 6],
    [4, 9],
    [4, 10],
    [8, 11],
  ].map(([a, b], i) => ["A" + i, created + a * 60, created + b * 60]);
  const text = When.publish({ scope, created, windows, approved: true });
  const grant = {
    scope,
    created,
    approved: true,
    items: windows.map((r) => r[0]),
    slots,
    budget: 2,
    registeredAt: created - 60,
    reserve: 15,
    slack: 2,
    until: created + 660,
    localId: "demo",
    strategy: "announced",
  };
  const agent = timer(text, grant);
  const first = agent.advance(slots[1]);
  const awake = timer(text, grant, JSON.parse(JSON.stringify(agent.checkpoint())));
  const resumed = awake.advance(slots[1]);
  const second = awake.advance(slots[7]);
  check(
    first.state === "read" &&
      resumed.state === "wait" &&
      second.state === "read" &&
      awake.advance(slots[7]).state === "closed",
  );
  return {
    times: agent.times,
    first,
    resumed,
    second,
    covered: When.review(text, grant).covered.length,
  };
}
if (require.main === module) {
  try {
    const fs = require("node:fs");
    if (process.argv[2] === "demo" && process.argv.length === 3)
      console.log(JSON.stringify(sample()));
    else {
      check(process.argv[2] === "plan" && process.argv.length === 4);
      const source = process.argv[3];
      const stat = fs.lstatSync(source);
      check(stat.isFile() && stat.size <= 512 * 1024);
      const text = fs.readFileSync(source, "utf8");
      const grant = JSON.parse(fs.readFileSync(0, "utf8"));
      const t = timer(text, grant);
      console.log(JSON.stringify({ times: t.times, now: t.advance(Math.floor(Date.now() / 1000)) }));
    }
  } catch {
    console.error("node tools/when_agent.cjs demo 또는 plan 일정.json < 개인설정.json");
    process.exitCode = 1;
  }
}
module.exports = { timer, sample };
