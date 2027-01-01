"use strict";
// Single-writer local scheduler. Authentication and durable atomic saves are
// the host's responsibility. There is no network access or notification here.
const { createHash } = require("node:crypto");
const W = require("./when.js"),
  M = require("./mend.js");
const { timer } = require("./when_agent.cjs");
function check(ok) {
  if (!ok) throw Error("정정 권한, 등록 정보, 저장 상태와 시각을 확인하세요.");
}
const tick = (n) => Number.isSafeInteger(n) && n >= 0;
function open(base, grant, saved) {
  const times = timer(base, grant).times;
  const {
    created,
    registeredAt,
    until,
    reserve,
    slack,
    budget,
    replacements,
    preferStarts = false,
  } = grant;
  const scope = W.context(grant.scope),
    items = [...grant.items],
    slots = [...grant.slots];
  check(grant.strategy === "announced" && tick(replacements) && replacements <= 32);
  const config = JSON.stringify([
    "mend-1",
    grant.localId,
    base,
    scope,
    items,
    registeredAt,
    until,
    reserve,
    slack,
    budget,
    slots,
    replacements,
    preferStarts,
  ]);
  const bind = (state) =>
    createHash("sha256").update(config).update(JSON.stringify(state)).digest("hex");
  let state = {
    now: Math.max(created, registeredAt),
    stopped: false,
    used: 0,
    updates: 0,
    items,
    times: [...times],
    current: base,
  };
  if (saved !== undefined) {
    check(saved?.state && saved.binding === bind(saved.state));
    const s = structuredClone(saved.state);
    check(
      tick(s.now) &&
        s.now >= state.now &&
        tick(s.used) &&
        s.used <= budget &&
        tick(s.updates) &&
        s.updates <= replacements &&
        typeof s.stopped === "boolean",
    );
    check(
      s.times.length <= budget - s.used &&
        s.times.every((n, i) => slots.includes(n) && (!i || s.times[i - 1] < n)),
    );
    check(s.items.every((id) => items.includes(id)));
    if (s.updates) check(M.read(s.current, base, scope).created <= s.now);
    else check(s.current === base);
    state = s;
  }
  function checkpoint() {
    return { state: structuredClone(state), binding: bind(state) };
  }
  function stop() {
    state.stopped = true;
    state.times = [];
  }
  function valid(at) {
    check(tick(at) && at >= state.now);
  }
  function advance(at) {
    valid(at);
    state.now = at;
    while (state.times.length && state.times[0] + slack < at) state.times.shift();
    if (state.stopped || !state.items.length || !state.times.length || at >= until - reserve) {
      stop();
      return { state: "closed" };
    }
    const due = state.times[0];
    if (at < due) return { state: "wait", due };
    state.times.shift();
    state.used++;
    return { state: "read", due, next: state.times[0] ?? null };
  }
  function remove(ids) {
    check(Array.isArray(ids) && ids.every((id) => items.includes(id)));
    state.items = state.items.filter((id) => !ids.includes(id));
    if (!state.items.length) stop();
  }
  function replace(text, at) {
    valid(at);
    check(!state.stopped && at < until - reserve && state.used < budget && replacements > 0);
    const incoming = M.read(text, base, scope);
    const prior = JSON.parse(state.current);
    if (text === state.current) {
      state.now = at;
      return "duplicate";
    }
    check(incoming.created > prior.created && incoming.created <= at && state.updates < replacements);
    const relevant = (rows) =>
      JSON.stringify(
        rows
          .filter(([id, , end]) => state.items.includes(id) && end > at + reserve)
          .sort(([a], [b]) => (a < b ? -1 : 1)),
      );
    const different = relevant(incoming.windows) !== relevant(prior.windows);
    const future = different
      ? M.remaining({
          slots,
          budget,
          now: at,
          spent: state.used,
          windows: incoming.windows,
          items: state.items,
          reserve,
          preferStarts,
        })
      : state.times;
    state = { ...state, current: text, times: future, now: at, updates: state.updates + 1 };
    return different ? "replanned" : "unchanged";
  }
  function status() {
    return {
      used: state.used,
      updates: state.updates,
      times: state.times.slice(),
      stopped: state.stopped,
    };
  }
  return Object.freeze({ advance, replace, remove, checkpoint, stop, status });
}
module.exports = { open };
function sample() {
  const created = 1800000000,
    stamp = (t) => created + t * 60;
  const scope = { store: "demo", country: "KR", currency: "KRW", edition: "one" };
  const rows = (list) => list.map(([id, a, b]) => [id, stamp(a), stamp(b)]);
  const windows = rows([
    ["B0", 1, 3],
    ["B1", 2, 6],
    ["B2", 4, 9],
    ["B3", 4, 10],
    ["B4", 8, 11],
  ]);
  const base = W.publish({ scope, created, windows, approved: true });
  const slots = Array.from({ length: 10 }, (_, i) => stamp(i + 1));
  const grant = {
    scope,
    created,
    registeredAt: created - 1,
    until: stamp(11),
    items: windows.map((row) => row[0]),
    slots,
    budget: 2,
    reserve: 15,
    slack: 1,
    localId: "demo",
    strategy: "announced",
    approved: true,
    replacements: 1,
  };
  const edit = M.publish({
    base,
    scope,
    created: created + 50,
    windows: rows([
      ["B0", 3, 5],
      ["B1", 2, 6],
      ["B3", 5, 9],
      ["B4", 6, 9],
    ]),
    approved: true,
    confirmWithdrawal: true,
  });
  const agent = open(base, grant);
  const initial = agent.status();
  agent.advance(stamp(2));
  agent.replace(edit, stamp(2) + 2);
  const resumed = open(base, grant, agent.checkpoint());
  const afterFirst = resumed.status();
  check(resumed.advance(stamp(2) + 3).state === "wait");
  const early = open(base, grant);
  early.replace(edit, created + 50);
  return { initial, afterFirst, early: early.status() };
}
if (require.main === module) {
  if (process.argv.length === 3 && process.argv[2] === "demo") console.log(JSON.stringify(sample()));
  else {
    console.error("node tools/mend_agent.cjs demo");
    process.exitCode = 1;
  }
}
