"use strict";
const assert = require("node:assert/strict");
const test = require("node:test");
const { createHash } = require("node:crypto");
const F = require("../tools/frontier.js");
const G = require("../tools/frontier_groups.cjs");
const { watch } = require("../tools/frontier_agent.cjs");
const scope = { store: "shop", country: "KR", currency: "KRW", edition: "winter" };
const row = (id, value, total = value) =>
  value === null ? [id, null, null] : [id, String(value), String(total)];
const snapshot = (step, rows) => ({
  step,
  observedAt: 1000 + step * 100,
  validUntil: 1050 + step * 100,
  rows,
});
const prices = [
  [110, 150, 100, 70],
  [80, 140, 100, 70],
  [120, 90, 100, 70],
  [95, 100, 90, 70],
];
const history = prices.map((values, i) =>
  snapshot(
    i + 7,
    values.map((p, j) => row("ABCD"[j], p)),
  ),
);
const defaults = { scope, history, registeredSteps: [7, 9], depth: 1, width: 3, approved: true };
const expected = (result, registeredStep, index = 0) => ({
  ...result.manifest,
  approved: true,
  registeredStep,
  index,
});
const all = G.issue(defaults);
const unwrap = ({ text, stamp, view }) => {
  const d = F.read(text, { ...stamp, approved: true });
  return d.refresh ? view.rows : d.rows;
};
function recover(result, step) {
  return result.packets.flatMap((packet) => {
    const adapted = G.adapt(packet, expected(result, step, packet.index));
    return adapted ? unwrap(adapted) : [];
  });
}
test("one union preserves late A and shared C while excluding stale B", () => {
  assert.deepEqual(all.manifest.catalog, ["A", "B", "C", "D"]);
  assert.equal(all.manifest.pins[1], null);
  assert.equal(all.packets.length, 1);
  const rows = JSON.parse(all.packets[0].text).at(-1);
  assert.deepEqual(rows, [
    [...row("A", 95), "2"],
    [...row("C", 90), "3"],
  ]);
  assert.deepEqual(recover(all, 7), [row("C", 90)]);
  assert.deepEqual(recover(all, 9), [row("A", 95), row("C", 90)]);
  assert.equal(all.cost.receiverBytes, 6 * Buffer.byteLength(all.packets[0].text));
  const split = G.issue({ ...defaults, width: 1 });
  assert.equal(G.adapt(split.packets[0], expected(split, 7)), null);
  assert.deepEqual(recover(split, 9), recover(all, 9));
  const empty = G.issue({
    ...defaults,
    history: [snapshot(7, [row("A", 100)]), snapshot(8, [row("A", 100)])],
    registeredSteps: [7],
  });
  assert.deepEqual(empty.packets, []);
  assert.equal(empty.cost.publisherBytes, 0);
});

test("width, input order and cohort overlap leave every individual issue unchanged", () => {
  let seed = 19;
  const draw = (n) => (seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0) % n;
  for (let i = 0; i < 25; i++) {
    const joins = [2, 3, 6, 8];
    const h = Array.from({ length: 10 }, (_, j) =>
      snapshot(
        j + 2,
        Array.from({ length: 11 }, (_, k) => {
          const p = draw(10) + 10;
          return row(
            "S" + String(k).padStart(2, "0"),
            !joins.includes(j + 2) && !draw(8) ? null : p,
            p + draw(7),
          );
        }),
      ),
    );
    for (const depth of [1, 2]) {
      const one = joins.map(
        (step) => F.issue({ scope, approved: true, history: h.slice(step - 2), depth }).rows,
      );
      for (const width of [1, 4, 11, 500]) {
        const spec = { ...defaults, history: h, registeredSteps: joins, width, depth };
        const grouped = G.issue(spec);
        const reversed = G.issue({
          ...spec,
          history: h.map((frame) => ({ ...frame, rows: [...frame.rows].reverse() })),
        });
        assert.deepEqual(grouped, reversed);
        for (const [j, step] of joins.entries()) assert.deepEqual(recover(grouped, step), one[j]);
      }
    }
  }
});

test("only explicit available enrollments within a complete consecutive history are allowed", () => {
  for (const spec of [
    { approved: 1 },
    { width: 0 },
    { width: 501 },
    { width: "1" },
    { width: 1.5 },
    { depth: 3 },
    ...[[], [9], [7, 10], [7, 7], [7, 9, 8], [6, 7], [7, 9.2], [7, false], [7, "9"], [7, 11]].map(
      (registeredSteps) => ({ registeredSteps }),
    ),
    { history: history.filter((frame) => frame.step !== 8) },
    ...[7, 9].map((step) => ({
      history: history.map((r) =>
        r.step === step ? { ...r, rows: [row("A", null), ...r.rows.slice(1)] } : r,
      ),
    })),
  ])
    assert.throws(() => G.issue({ ...defaults, ...spec }));
  const sparse = [7, 8];
  delete sparse[1];
  assert.throws(() => G.issue({ ...defaults, registeredSteps: sparse }));
});

test("only the independently bound publication, catalog, membership and source are accepted", () => {
  const packet = all.packets[0],
    meta = expected(all, 9);
  for (const change of [
    { approved: false },
    { depth: 2 },
    { step: 11 },
    { observedAt: 1 },
    { validUntil: 2500 },
    { catalog: ["A", "B", "C", "Z"] },
    { catalog: ["B", "A", "C", "D"] },
    { registeredSteps: [7, 8, 9] },
    { registeredSteps: [7, 9, 10] },
    { registeredStep: 8 },
    { width: 2 },
    { groups: 1 },
    { index: 1 },
    { pins: [null, null] },
    { pins: [] },
    { scope: { ...scope, store: "other" } },
    { scope: { ...scope, edition: "new" } },
  ])
    assert.throws(() => G.adapt(packet, { ...meta, ...change }));
  for (const change of [
    { index: 1 },
    { body: packet.text },
    { text: packet.text + " " },
    { registeredStep: 9 },
    { text: packet.text.replace('"95"', '"92"') },
  ])
    assert.throws(() => G.adapt({ ...packet, ...change }, meta));
  // Even a locally pinned frame must not contain an unknown ordinal, a
  // duplicate/conflicting SKU, a row from another group or a bogus amount.
  for (const rows of [
    [["D", "1", "1", "1"]],
    [["A", "1", "1", "4"]],
    [["A", "1", "1", "0"]],
    [["A", "1", "1", "01"]],
    [["A", "9", "8", "1"]],
    [["A", null, null, "3"]],
    [
      ["A", "1", "2", "1"],
      ["A", "2", "3", "2"],
    ],
    [
      ["C", "2", "2", "1"],
      ["A", "1", "2", "1"],
    ],
    [],
    null,
  ]) {
    const data = JSON.parse(packet.text);
    data[11] = rows;
    const text = JSON.stringify(data);
    const pin = createHash("sha256").update(text).digest("hex");
    assert.throws(() => G.adapt({ ...packet, text }, { ...meta, pins: [pin, null] }));
  }
});

test("large unions demand the bound current body, compatible with agent restore and expiry", () => {
  const ids = Array.from({ length: 200 }, (_, i) => "P" + i);
  const h = [110, 108, 90].map((p, step) =>
    snapshot(
      step,
      ids.map((id) => row(id, p, p + 5)),
    ),
  );
  const result = G.issue({ ...defaults, history: h, registeredSteps: [0, 1], width: 200 });
  const packet = result.packets[0],
    meta = expected(result, 1);
  assert(packet.body.length > F.limit && packet.text.length <= F.limit);
  assert.equal(JSON.parse(packet.text).at(-1), null);
  assert.equal(result.cost.fetches, 1);
  assert.equal(
    result.cost.publisherBytes,
    Buffer.byteLength(packet.text) + Buffer.byteLength(packet.body),
  );
  assert.equal(result.cost.receiverBytes, result.cost.publisherBytes * 400);
  for (const change of [
    { text: packet.text + " " },
    { body: null },
    { body: packet.body.replace('"95"', '"96"') },
    { body: all.packets[0].text },
  ]) {
    assert.throws(() => G.adapt({ ...packet, ...change }, meta));
  }
  const { text, stamp, view } = G.adapt(packet, meta);
  assert.equal(view.rows.length, 200);
  assert.equal(F.read(text, { ...stamp, approved: true }).refresh, true);
  const config = {
    scope,
    approved: true,
    registeredStep: 1,
    registeredAt: 1100,
    item: "P77",
    localId: "agent",
    price: "108",
    unitLimit: "90",
    ceiling: "95",
    depth: 1,
    until: 1400,
    reserve: 1,
    maxAge: 45,
  };
  const agent = watch(config);
  assert.equal(agent.observe(text, stamp, 1201).state, "refresh");
  const saved = agent.checkpoint();
  assert.equal(watch(config, saved).complete(view, 1202).state, "check");
  assert.equal(watch(config, saved).complete(view, 1244).state, "expired");
  assert.throws(() => watch(config, saved).complete({ ...view, registeredStep: 0 }, 1202));
});

test("all 63 registration positions are distinct, including the upper word", () => {
  const tape = Array.from({ length: 64 }, (_, step) =>
    snapshot(step, [row("W", step === 63 ? 70 : 100)]),
  );
  const registeredSteps = Array.from({ length: 63 }, (_, i) => i);
  const result = G.issue({ ...defaults, history: tape, registeredSteps });
  assert.equal(JSON.parse(result.packets[0].text).at(-1)[0][3], "7fffffffffffffff");
  assert.deepEqual(recover(result, 62), [row("W", 70)]);
});

test("counting a fresh manifest per device reverses the narrowest group's advantage", () => {
  const catalog = Array.from({ length: 200 }, (_, i) => "SKU" + String(i).padStart(7, "0"));
  const history = [110000, 80000, 120000, 95000].map((p, i) =>
    snapshot(
      i,
      catalog.map((id) => row(id, p, p + 2000)),
    ),
  );
  for (const [width, signals, fetches, publisherBytes, receiverBytes, manifestBytes, total] of [
    [1, 200, 0, 34890, 69780, 16200, 6600870],
    [5, 40, 0, 12510, 125100, 5479, 2334689],
    [20, 10, 0, 8380, 335200, 3470, 1735050],
    [100, 2, 2, 7558, 1511600, 2934, 2695692],
    [200, 1, 1, 7279, 2911600, 2867, 4068546],
  ]) {
    const result = G.issue({
      scope,
      history,
      registeredSteps: [0, 2],
      width,
      depth: 1,
      approved: true,
    });
    assert.deepEqual(result.cost, { signals, fetches, publisherBytes, receiverBytes, manifestBytes });
    const published = result.packets.reduce(
      (sum, r) => sum + Buffer.byteLength(r.text) + Buffer.byteLength(r.body ?? ""),
      0,
    );
    assert.equal(published, publisherBytes);
    assert.equal(
      published * (1 + 2 * width) + 401 * Buffer.byteLength(JSON.stringify(result.manifest)),
      total,
    );
  }
});
