"use strict";
const test = require("node:test"),
  assert = require("node:assert/strict");
const F = require("../tools/frontier.js"),
  { watch } = require("../tools/frontier_agent.cjs");
const scope = { store: "test", country: "KR", currency: "KRW", edition: "one" };
const grant = {
  scope,
  registeredStep: 0,
  registeredAt: 1000,
  approved: true,
  item: "X149",
  localId: "pilot-7",
  price: "110",
  unitLimit: "90",
  ceiling: "100",
  depth: 1,
  until: 2000,
  reserve: 5,
  maxAge: 40,
};
const sku = grant.item;
const frame = (step, rows) => ({
  step,
  observedAt: 1000 + step * 100,
  validUntil: 1050 + step * 100,
  rows,
});
const publish = (history, depth = 1) => F.issue({ history, scope, depth, approved: true });
const list = (...prices) =>
  [[110, 110], ...prices].map(([p, t], i) => frame(i, [[sku, String(p), String(t)]]));
const direct = publish(list([90, 100]));
const send = (agent, packet = direct, at = packet.observedAt + 1) =>
  agent.observe(packet.text, packet, at);
const quote = (task, changes = {}) => ({
  ...scope,
  forTask: task,
  item: task.item,
  step: task.step,
  price: task.price,
  extra: "10",
  total: "100",
  available: true,
  quantity: 1,
  observedAt: task.at + 1,
  ...changes,
});
const copy = (value) => JSON.parse(JSON.stringify(value));
const resume = (agent, config = grant) => watch(config, copy(agent.checkpoint()));

// Two approved limits stay local, even when the public packet crosses the size limit.
function large(padding = 18) {
  const frameRows = Array.from({ length: 150 }, (_, i) => [
    "X" + String(i).padStart(3, "0") + (i ? "" : "a".repeat(padding)),
    "90",
    "100",
  ]);
  const start = frame(
      0,
      frameRows.map(([id]) => [id, "110", "110"]),
    ),
    sale = frame(1, frameRows);
  const packet = publish([start, sale]);
  return { packet, view: { scope, registeredStep: 0, depth: 1, ...sale } };
}

test("Approval, both limits, strictly cheaper merchandise and safe times are mandatory", () => {
  for (const changes of [
    { approved: false },
    { approved: 1 },
    { approved: undefined },
    { item: "bad/id" },
    { localId: "" },
    { registeredAt: -1 },
    { registeredStep: 0.5 },
    { price: "90" },
    { price: 110 },
    { unitLimit: "110" },
    { unitLimit: "0" },
    { unitLimit: "090" },
    { ceiling: "100.00" },
    { ceiling: 0 },
    { ceiling: "-1" },
    { depth: 0 },
    { depth: "2" },
    { reserve: 0 },
    { reserve: -1 },
    { maxAge: grant.reserve },
    { until: grant.registeredAt },
    { scope: { ...scope, currency: "JPY" } },
  ])
    assert.throws(() => watch({ ...grant, ...changes }), JSON.stringify(changes));
});

test("A cheaper unit alone and a cheaper total alone both remain quiet until the first combined hit", () => {
  const h = list([88, 105], [93, 96], [90, 100]),
    agent = watch(grant);
  for (const i of [1, 2]) {
    const packet = publish(h.slice(0, i + 1));
    assert.equal(send(agent, packet).state, "quiet");
  }
  const restored = resume(agent),
    last = publish(h),
    attempt = send(restored, last);
  assert.equal(attempt.state, "check");
  const { task } = attempt;
  assert.deepEqual(task, { ...scope, item: sku, step: 3, price: "90", at: 1301, before: 1340 });
  assert(Object.isFrozen(task));
  assert.equal(send(restored, last, 1302).state, "old");
  assert.equal(send(restored, direct, 1302).state, "old");
  assert.equal(restored.accepts(task, quote(task), 1303), true);
  assert.equal(restored.accepts(task, quote(task), 1303), false);
  assert.equal(send(resume(restored), last, 1303).state, "closed");
});

test("A single seller packet leaves each device to apply its private unit and delivered limits", () => {
  const batch = publish([
    frame(0, [
      ["A", "110", "110"],
      [sku, "110", "110"],
    ]),
    frame(1, [
      ["A", "89", "89"],
      [sku, "90", "100"],
    ]),
  ]);
  for (const [unitLimit, ceiling, wanted] of [
    ["89", "99", "quiet"],
    ["90", "99", "quiet"],
    ["89", "100", "quiet"],
    ["90", "100", "check"],
  ]) {
    const agent = watch({ ...grant, unitLimit, ceiling });
    assert.equal(send(agent, batch).state, wanted);
  }
  const other = publish([
    frame(0, [
      ["A", "110", "110"],
      [sku, "110", "110"],
    ]),
    frame(1, [
      ["A", "89", "89"],
      [sku, null, null],
    ]),
  ]);
  assert.equal(send(watch(grant), other).state, "quiet");
});

test("A declined private quote never counts as an alert, and depth two can retry an unchanged sale", () => {
  const config = { ...grant, depth: 2 },
    first = publish(list([90, 100]), 2),
    second = publish(list([90, 100], [90, 100]), 2);
  const agent = watch(config);
  const a = send(agent, first);
  assert.equal(a.state, "check");
  assert.equal(agent.accepts(a.task, quote(a.task, { extra: "11", total: "101" }), 1102), false);
  const restored = resume(agent, config);
  assert.equal(send(restored, first, 1103).state, "old");
  const b = send(restored, second);
  assert.equal(b.state, "check");
  assert.equal(restored.accepts(a.task, quote(a.task), 1202), false);
  assert.equal(restored.accepts(b.task, quote(b.task), 1202), true);
  const missedFirst = watch(config),
    c = send(missedFirst, second);
  assert.equal(c.state, "check");
  assert.equal(missedFirst.accepts(c.task, quote(c.task), 1202), true);
  assert.throws(() => send(watch(grant), first));
});

test("Only the current, original task and a matching single-unit in-stock receipt can close a watch", () => {
  const agent = watch(grant),
    { task } = send(agent),
    other = send(watch(grant)).task;
  assert.equal(agent.accepts(other, quote(other), 1102), false);
  assert.equal(agent.accepts(copy(task), quote(task), 1102), false);
  for (const changes of [
    { forTask: other },
    { forTask: copy(task) },
    { forTask: null },
    { item: "x149" },
    { step: 2 },
    { quantity: 2 },
    { quantity: "1" },
    { store: "other" },
    { currency: "JPY" },
    { country: "US" },
    { edition: "two" },
    { available: false },
    { available: 1 },
    { price: "89", total: "99" },
    { price: 90 },
    { total: 100 },
    { total: "0100" },
    { total: "99" },
    { extra: "11", total: "101" },
    { extra: 0, total: "90" },
    { extra: "01", total: "91" },
    { extra: "-1", total: "89" },
    { extra: undefined },
    { observedAt: 1100 },
    { observedAt: 1103 },
    { observedAt: 1101.5 },
  ]) {
    const variant = watch(grant);
    const job = send(variant).task;
    assert.equal(variant.accepts(job, quote(job, changes), 1102), false, JSON.stringify(changes));
  }
  for (const value of [null, undefined, {}, true])
    assert.equal(agent.accepts(task, value, 1102), false);
  for (const time of [1101, 1102.1, -1, NaN])
    assert.equal(agent.accepts(task, quote(task), time), false);
  assert.equal(agent.accepts(task, quote(task, { extra: "0", total: "90" }), 1102), true);
  assert.equal(agent.accepts(task, quote(task), 1102), false);
});

test("Future, shifted and stale notices cannot authorize action at the age or validity boundary", () => {
  const first = watch(grant);
  assert.throws(() => send(first, direct, 1099));
  assert.throws(() => send(first, direct, 1098));
  assert.throws(() => first.observe(direct.text, { ...direct, observedAt: 1101 }, 1102));
  assert.throws(() => first.observe(direct.text.replace("test", "other"), direct, 1102));
  assert.throws(() => first.observe(direct.text + " ", direct, 1102));
  assert.equal(send(first, direct, 1135).state, "expired");
  assert.equal(send(first, direct, 1136).state, "old");
  for (const [maxAge, before] of [
    [40, 1140],
    [100, 1150],
  ]) {
    const config = { ...grant, maxAge };
    const ok = watch(config),
      late = watch(config);
    const a = send(ok, direct, before - 6),
      b = send(late, direct, before - 6);
    assert.equal(a.task.before, before);
    assert.equal(ok.accepts(a.task, quote(a.task), before - 1), true);
    assert.equal(late.accepts(b.task, quote(b.task), before), false);
    assert.equal(send(watch(config), direct, before - 5).state, "expired");
  }
  const limited = watch({ ...grant, until: 1110 });
  assert.equal(send(limited, direct, 1110).state, "closed");
  assert.equal(limited.complete({}, 1111).state, "closed");
});

test("Checkpoint replay requires the same grant and cannot rearm a transient cart or a stopped watch", () => {
  const w = watch(grant),
    { task } = send(w);
  const state = copy(w.checkpoint());
  const restarted = watch(grant, state);
  assert.equal(restarted.accepts(task, quote(task), 1102), false);
  assert.equal(send(restarted, direct, 1103).state, "old");
  for (const changes of [
    { localId: "other" },
    { item: "X148" },
    { price: "111" },
    { unitLimit: "89" },
    { ceiling: "101" },
    { depth: 2 },
    { until: 1999 },
    { maxAge: 41 },
    { reserve: 1 },
    { registeredAt: 999 },
    { registeredStep: 1 },
    { scope: { ...scope, edition: "next" } },
  ])
    assert.throws(() => watch({ ...grant, ...changes }, state));
  for (const tamper of [
    null,
    {},
    { ...state, state: [] },
    { ...state, state: state.state.map((v, i) => (i === 0 ? 0 : v)) },
    { ...state, binding: "" },
  ]) {
    assert.throws(() => watch(grant, tamper));
  }
  w.stop();
  assert.equal(w.accepts(task, quote(task), 1102), false);
  const stopped = resume(w);
  assert.equal(send(stopped, direct, 1200).state, "closed");
  assert.equal(stopped.complete({}, 1201).state, "closed");
});

test("3072 bytes fit directly, while 3073 needs one matching full snapshot even after restart", () => {
  const exact = large(17);
  assert.equal(Buffer.byteLength(exact.packet.text), 3072);
  assert.equal(send(watch(grant), exact.packet).state, "check");
  const { packet, view } = large();
  const full = JSON.stringify([...JSON.parse(packet.text).slice(0, -1), view.rows]);
  assert.equal(Buffer.byteLength(full), 3073);
  assert.equal(JSON.parse(packet.text)[7], null);
  const agent = watch(grant);
  assert.throws(() => agent.complete(view, 1100));
  assert.deepEqual(send(agent, packet), { state: "refresh", step: 1, before: 1140 });
  const restored = resume(agent);
  assert.equal(send(restored, packet, 1102).state, "old");
  assert.throws(() => restored.complete(view, 1101));
  for (const change of [
    { scope: { ...scope, store: "other" } },
    { scope: { ...scope, edition: "next" } },
    { step: 2 },
    { registeredStep: 1 },
    { depth: 2 },
    { observedAt: 1101 },
    { validUntil: 1151 },
    { rows: [] },
    { rows: null },
    { rows: [[sku, "90", "80"]] },
    { rows: [[sku, "90", null]] },
    {
      rows: [
        [sku, "90", "100"],
        [sku.toLowerCase(), "89", "89"],
      ],
    },
  ])
    assert.throws(() => restored.complete({ ...view, ...change }, 1102), JSON.stringify(change));
  const attempt = restored.complete(view, 1103);
  assert.equal(attempt.state, "check");
  assert.equal(attempt.task.at, 1103);
  assert.equal(attempt.task.before, 1140);
  assert.throws(() => restored.complete(view, 1104));
  assert.equal(restored.accepts(attempt.task, quote(attempt.task), 1104), true);
  assert.equal(resume(restored).complete(view, 1105).state, "closed");
});

test("Refresh is consumed on stockout, a higher price or fee, expiry and cancellation", () => {
  const { packet, view } = large();
  for (const row of [
    [sku, null, null],
    [sku, "91", "99"],
    [sku, "90", "101"],
  ]) {
    const a = watch(grant);
    send(a, packet);
    const changed = view.rows.map((r) => (r[0] === sku ? row : r));
    assert.equal(a.complete({ ...view, rows: changed }, 1102).state, "quiet");
    assert.throws(() => a.complete(view, 1103));
  }
  const late = watch(grant);
  send(late, packet);
  assert.equal(late.complete(view, 1135).state, "expired");
  assert.throws(() => late.complete(view, 1136));
  const stopped = watch(grant);
  send(stopped, packet);
  stopped.stop();
  assert.equal(resume(stopped).complete(view, 1102).state, "closed");
});

test("A conflicting same-step message retires a cart, an exact repeat keeps it", () => {
  const other = publish(list([89, 99]));
  const identical = watch(grant),
    current = send(identical).task;
  assert.equal(send(identical, copy(direct), 1102).state, "old");
  assert.equal(identical.accepts(current, quote(current), 1103), true);

  const conflicted = watch(grant),
    first = send(conflicted).task;
  assert.equal(send(conflicted, other, 1102).state, "old");
  assert.equal(conflicted.accepts(first, quote(first), 1103), false);
  assert.equal(send(conflicted, direct, 1104).state, "old");
  assert.equal(conflicted.accepts(first, quote(first), 1105), false);
  const later = publish(list([90, 100], [88, 98]));
  const newTask = send(conflicted, later).task;
  assert.equal(conflicted.accepts(newTask, quote(newTask, { total: "98" }), 1202), true);

  const { packet, view } = large();
  for (const restore of [false, true]) {
    const original = watch(grant);
    assert.equal(send(original, packet).state, "refresh");
    const agent = restore ? resume(original) : original;
    assert.equal(send(agent, other, 1102).state, "old");
    assert.throws(() => agent.complete(view, 1103));
    assert.throws(() => resume(agent).complete(view, 1103));
  }
});

test("A verified newer step with an impossible timestamp retires pending carts and refreshes", () => {
  const future = publish(list([90, 100], [88, 98]));
  const past = publish(
    list([90, 100], [88, 98]).map((r, i) => ({
      ...r,
      observedAt: 1000 + i * 40,
      validUntil: 1020 + i * 40,
    })),
  );
  const { packet, view } = large();
  for (const bad of [past, future]) {
    const w = watch(grant),
      { task } = send(w);
    assert.throws(() => send(w, bad, 1102));
    assert.equal(w.accepts(task, quote(task), 1103), false);
    const refresh = watch(grant);
    send(refresh, packet);
    const restored = resume(refresh);
    assert.throws(() => send(restored, bad, 1102));
    assert.throws(() => restored.complete(view, 1103));
  }
});

test("The reserve guards new checks while a valid in-flight reply may arrive until consent expires", () => {
  const config = { ...grant, until: 1110 };
  const w = watch(config),
    { task } = send(w, direct, 1104);
  assert.equal(task.before, 1110);
  assert.equal(w.accepts(task, quote(task, { observedAt: 1109 }), 1109), true);
  assert.equal(send(watch(config), direct, 1105).state, "expired");
  const late = watch(config),
    pending = send(late, direct, 1104).task;
  assert.equal(late.accepts(pending, quote(pending, { observedAt: 1109 }), 1110), false);
  assert.equal(send(resume(late, config), direct, 1110).state, "closed");
});
test("explicit host metadata must agree with the enrollment, even for a matching body", () => {
  for (const extra of [
    { scope: { ...scope, edition: "wrong" } },
    { approved: false },
    { depth: 2 },
    { registeredStep: 1 },
    { registeredStep: undefined },
  ]) {
    const a = watch(grant);
    assert.throws(() => a.observe(direct.text, { ...direct, ...extra }, 1101));
    assert.equal(send(a).state, "check");
  }
});
test("Later stock or price evidence invalidates concurrent older cart replies", () => {
  for (const rejection of [{ available: false }, { extra: "11", total: "101" }]) {
    const a = watch(grant),
      { task } = send(a);
    assert.equal(a.accepts(task, quote(task, { observedAt: 1104, ...rejection }), 1105), false);
    for (const observedAt of [1102, 1104])
      assert.equal(a.accepts(task, quote(task, { observedAt }), 1106), false);
    assert.equal(a.accepts(task, quote(task, { observedAt: 1107 }), 1108), true);
  }
});
test("Previously observed validity cannot be shortened by rewriting the seller history across restarts", () => {
  const history = list([90, 100], [88, 98]);
  history[1].validUntil = 1102;
  history[2].observedAt = 1102;
  const packet = publish(history);
  for (const restore of [false, true]) {
    const a = watch(grant),
      { task } = send(a);
    const w = restore ? resume(a) : a;
    assert.throws(() => send(w, packet));
    assert.equal(w.accepts(task, quote(task), 1104), false);
    const adjacent = publish([...history.slice(0, 2), { ...history[2], observedAt: 1150 }]);
    assert.equal(send(w, adjacent).state, "check");
  }
});
