"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const board = require("../tools/catch-share.js");
const { publish, open } = require("../tools/catch-share-repeat.js");

const scope = "QLD:ULP:tenths",
  id = "61477083";
const watch = { id, limit: 1579, since: 177240, active: true };
const start = board.enroll(scope, watch.since, [[id, 1599]]);
const first = [[178575, 0, 1559]];
const changes = [...first, [178690, 0, 1599], [178710, 0, 1559]];
const wire = (x) => JSON.parse(JSON.stringify(x));
const view = (base, at, edits) =>
  open(wire(base), wire(publish(base, at, edits)), scope, at);
const atStation = (now, path = changes) =>
  view(
    start,
    now,
    path.filter(([m]) => m <= now),
  );

test("Queensland 61477083: a second crossing and an unchanged offer look identical in a two-number reply", () => {
  // Queensland Treasury, Fuel price reporting 2025 (CC BY 4.0). UTC minutes
  // since Jan 1. Converted from the rows on May 5 at 00:15, 02:10 and 02:30.
  const noon = 178680,
    later = noon + 60;
  assert.equal(Date.UTC(2025, 4, 5, 2) - Date.UTC(2025, 0, 1), noon * 60000);
  assert.deepEqual(
    board.publish(start, later, changes),
    board.publish(start, later, first),
  );
  const a = atStation(noon).decide(watch);
  assert.equal(a.action, "review");
  assert.equal(a.entered, 178575);
  const after = atStation(later),
    unchanged = atStation(later, first);
  assert.deepEqual(after.quote(id, 1579), {
    total: 1559,
    high: 1599,
    entered: 178710,
  });
  assert.deepEqual(unchanged.quote(id, 1579), {
    total: 1559,
    high: 1599,
    entered: 178575,
  });
  assert.equal(unchanged.decide(watch, wire(a.state)).action, "repeat");
  const b = after.decide(watch, wire(a.state));
  assert.equal(b.action, "review");
  assert.equal(b.entered, 178710);
  assert.equal(b.until, 178890);
  assert.equal(after.decide(watch, wire(b.state)).action, "repeat");
});

test("Quiet readings, app restarts and retries on the five decision clocks", () => {
  let state = null;
  for (const [offset, action] of [
    [0, "review"],
    [15, "quiet"],
    [16, "quiet"],
    [59, "review"],
    [60, "repeat"],
  ]) {
    const now = 178680 + offset,
      reader = atStation(now);
    const decision = reader.decide(watch, wire(state));
    assert.equal(decision.action, action);
    assert.deepEqual(decision.state, {
      scope,
      id,
      limit: 1579,
      since: 177240,
      checked: now,
      revoked: false,
    });
    state = wire(decision.state);
    const again = atStation(now).decide(watch, state);
    assert.equal(again.action, action === "quiet" ? "quiet" : "repeat");
    assert.deepEqual(again.state, state);
  }
  assert.equal(atStation(178889).decide(watch, state).action, "repeat");
  assert.equal(atStation(178890).decide(watch, state).action, "quiet");
});

test("Two different limits use different exit times in the same precomputed reply", () => {
  const base = board.enroll(scope, 50, [[id, 132]]);
  const log = [
    [120, 0, 125],
    [201, 0, 109],
    [216, 0, 99],
    [230, 0, 97],
  ];
  const packet = publish(base, 235, log);
  assert.deepEqual(packet[4], [[0, 97, 230, 99, 216, 109, 201, 125, 120, 132]]);
  const d = open(base, packet, scope, 235);
  for (const [cap, entry] of [
    [96, null],
    [97, 230],
    [98, 230],
    [99, 216],
    [109, 201],
    [124, 201],
    [125, 120],
    [131, 120],
    [132, null],
  ]) {
    assert.deepEqual(d.quote(id, cap), {
      total: 97,
      high: 132,
      entered: entry,
    });
  }
  const a = d.decide({ ...watch, since: 100, limit: 109 });
  assert.equal(a.entered, 201);
  assert.equal(a.until, 381);
  const later = view(base, 300, [...log, [236, 0, 101], [255, 0, 100]]);
  assert.deepEqual(later.quote(id, 109), {
    total: 100,
    high: 125,
    entered: 201,
  });
  assert.equal(
    later.decide({ ...watch, since: 100, limit: 109 }, wire(a.state)).action,
    "repeat",
  );
});

test("A recent registration can use only a crossing strictly after the user signed up", () => {
  const reader = atStation(178740);
  for (const since of [178708, 178709, 178710, 178711, 178740]) {
    const event = reader.decide({ ...watch, since });
    assert.equal(event.action, since < 178710 ? "review" : "quiet");
  }
  const old = reader.decide(watch).state;
  const changed = { ...watch, since: 178720, limit: 1581 };
  assert.throws(() => reader.decide(changed, old));
  assert.equal(reader.decide(changed).action, "quiet");
  assert.equal(reader.decide({ ...watch, limit: 1558 }).action, "quiet");
  assert.equal(reader.decide({ ...watch, limit: 1559 }).action, "review");
});

test("Withdrawing is sticky and independent of whether the price is currently eligible", () => {
  const previous = atStation(178680).decide(watch).state;
  const inactive = { ...watch, active: false };
  const stopped = atStation(178695).decide(inactive, wire(previous));
  assert.equal(stopped.action, "withdrawn");
  assert.equal(stopped.state.revoked, true);
  assert.equal(
    atStation(178740).decide(inactive, wire(stopped.state)).action,
    "withdrawn",
  );
  assert.throws(() => atStation(178740).decide(watch, wire(stopped.state)));
  const newRegistration = { ...watch, since: 178696 };
  assert.throws(() => atStation(178740).decide(newRegistration, stopped.state));
  assert.equal(atStation(178740).decide(newRegistration).entered, 178710);
});

test("The processed-through minute, not a last price or a guessed timestamp, suppresses old candidates", () => {
  const reader = atStation(178740),
    previous = atStation(178680).decide(watch).state;
  for (const [checked, action] of [
    [178689, "review"],
    [178709, "review"],
    [178710, "repeat"],
    [178729, "repeat"],
    [178740, "repeat"],
  ]) {
    assert.equal(reader.decide(watch, { ...previous, checked }).action, action);
  }
  const rollover = board.enroll(scope, 178400, [[id, 1599]]);
  assert.equal(
    view(rollover, 178740, changes).decide(watch, previous).action,
    "review",
  );
  const other = board.enroll(scope, 178400, [
    ["00000000", 1599],
    [id, 1599],
  ]);
  const two = view(other, 178740, changes);
  assert.equal(two.decide({ ...watch, id: "00000000" }).action, "review");
  assert.throws(() => two.decide({ ...watch, id: "00000000" }, previous));
  assert.throws(() => reader.decide(watch, { ...previous, checked: 178741 }));
});

test("Registration data, rows, replies, prior states and consumer objects remain detached", () => {
  const base = wire(start),
    log = wire(changes);
  const packet = publish(base, 178740, log);
  const snapshot = wire(packet);
  const reader = open(base, packet, scope, 178740);
  const previous = atStation(178680).decide(watch).state;
  const frozen = wire(previous);
  const request = wire(watch);
  const vote = reader.decide(request, previous);
  assert.deepEqual(packet, snapshot);
  assert.deepEqual(previous, frozen);
  assert.deepEqual(request, watch);
  assert.ok(Object.isFrozen(reader));
  base[3][0][0] = "gone";
  base[3][0][1] = 0;
  log[0][2] = 0;
  assert.deepEqual(packet, snapshot);
  packet[4][0][1] = 0;
  request.limit = 0;
  previous.id = "gone";
  vote.state.checked = 0;
  vote.total = 0;
  reader.quote(id, 1579).total = 1;
  assert.deepEqual(reader.quote(id, 1579), {
    total: 1559,
    high: 1599,
    entered: 178710,
  });
  assert.equal(reader.decide(watch, frozen).action, "review");
  assert.equal(reader.anchor, 177240);
  assert.equal(reader.through, 178740);
  assert.equal(reader.scope, scope);
});
test("Crossed clocks, product order, scope, edit order and base references fail closed", () => {
  const at = 178740;
  const packet = publish(start, at, changes);
  const altered = board.enroll(scope, 177240, [[id, 1569]]);
  const later = board.enroll(scope, 177241, [[id, 1599]]);
  for (const wrong of [altered, later])
    assert.throws(() => open(wrong, packet, scope, at));
  assert.throws(() => open(start, packet, "other", at));
  for (const wrong of [null, at - 1, at + 1, at + 0.5, Infinity])
    assert.throws(() => open(start, packet, scope, wrong));
  assert.throws(() =>
    open(start, board.publish(start, at, changes), scope, at),
  );
  assert.throws(() => publish(start, watch.since + 179, []));
  for (const log of [
    null,
    [[watch.since, 0, 110]],
    [[at + 1, 0, 150]],
    [[at, 0, 1599]],
    [[at, 1, 110]],
    [
      [at, 0, 110],
      [at, 0, 90],
    ],
    [
      [at, 0, 110],
      [at - 1, 0, 90],
    ],
    [[at, 0, NaN]],
  ])
    assert.throws(() => publish(start, at, log));
  const base = board.enroll(scope, 0, [
    ["A", 110],
    ["B", 200],
  ]);
  const ok = [
    [210, 0, 95],
    [210, 1, 145],
  ];
  assert.deepEqual(view(base, 240, ok).quote("B", 160), {
    total: 145,
    high: 200,
    entered: 210,
  });
  assert.throws(() => publish(base, 240, [...ok].reverse()));
});

test("Malformed local watches and incompatible saved states cannot affect the next choice", () => {
  const d = atStation(178740);
  const prior = atStation(178680).decide(watch).state;
  for (const patch of [
    { active: 1 },
    { active: null },
    { id: "unknown" },
    { since: -1 },
    { since: 178741 },
    { since: 100.5 },
    { limit: Infinity },
    { limit: -1 },
    { limit: "1579" },
    { limit: 1e12 + 1 },
  ]) {
    assert.throws(() => d.decide({ ...watch, ...patch }));
  }
  for (const patch of [
    { scope: "QLD:Other" },
    { id: "other" },
    { since: 177239 },
    { limit: 1580 },
    { revoked: true },
    { revoked: 1 },
    { checked: 178741 },
    { checked: 177239 },
    { checked: NaN },
    { checked: 177240.5 },
  ])
    assert.throws(() => d.decide(watch, { ...prior, ...patch }));
  assert.throws(() => d.quote("unknown", 2000));
  assert.throws(() => d.quote(id, null));
  assert.equal(d.decide(watch, prior).action, "review");
});

test("The first three-hour boundary includes the anchor price and excludes the price it replaced", () => {
  const base = board.enroll(scope, 200, [["A", 100]]);
  const original = publish(base, 380, [[201, 0, 50]]);
  assert.deepEqual(original[4], [[0, 50, 201, 100]]);
  assert.deepEqual(open(base, original, scope, 380).quote("A", 65), {
    total: 50,
    high: 100,
    entered: 201,
  });
  for (const row of [
    [0, 50],
    [0, 50, 201, 99],
    [0, 50, 201, 101],
    [0, 50, 202, 90],
    [0, 40, 250, 60, 201, 125],
  ]) {
    const bad = wire(original);
    bad[4] = [row];
    assert.throws(() => open(base, bad, scope, 380));
  }
  assert.deepEqual(view(base, 381, [[201, 0, 50]]).quote("A", 65), {
    total: 50,
    high: 50,
    entered: null,
  });
  const delayed = view(base, 380, [
    [201, 0, 110],
    [202, 0, 50],
  ]);
  assert.deepEqual(delayed.quote("A", 105), {
    total: 50,
    high: 110,
    entered: 202,
  });
});

test("Invalid event chains, duplicate products and malformed envelopes are rejected", () => {
  const base = board.enroll(scope, 0, [
    ["A", 90],
    ["B", 105],
  ]);
  const packet = publish(base, 400, [
    [300, 0, 60],
    [400, 0, 50],
  ]);
  const invalid = [
    null,
    {},
    [null],
    [[0]],
    [[0, 60, 330]],
    [[0, 90]],
    [[0, -1]],
    [[0, NaN]],
    [[2, 5]],
    [[-1, 3]],
    [[1.5, 6]],
    [
      [0, 45],
      [0, 55],
    ],
    [
      [1, 2],
      [0, 1],
    ],
    [[0, 55, 220, 112]],
    [[0, 55, 401, 115]],
    [[0, 55, 398, 55]],
    [[0, 55, 398, 20]],
    [[0, 55, 398, 120, 399, 125]],
    [[0, 55, 398, 120, 398, 131]],
    [[0, 55, 398, 120, 395, 119]],
    [[0, 55, 398, 120, 395, 120]],
    [[0, 55, 398, 1e12 + 1]],
    [[0, 55, 398.5, 120]],
    [[0, 0, ...Array(362).fill(1)]],
  ];
  for (const bad of invalid) {
    const p = wire(packet);
    p[4] = bad;
    assert.throws(() => open(base, p, scope, 400));
  }
  for (const bad of [
    null,
    packet.slice(1),
    [...packet, 0],
    ["v2", ...packet.slice(1)],
    [packet[0], "wrong", ...packet.slice(2)],
  ]) {
    assert.throws(() => open(base, bad, scope, 400));
  }
});

test("Full 180-minute chains fit and each exact ceiling chooses its own entry", () => {
  const base = board.enroll(scope, 0, [["A", 180]]);
  const log = Array.from({ length: 180 }, (_, j) => [j + 1, 0, 179 - j]);
  const packet = publish(base, 180, log);
  assert.equal(packet[4][0].length, 362);
  const reader = open(base, packet, scope, 180);
  for (let cap = 0; cap <= 180; cap++)
    assert.deepEqual(reader.quote("A", cap), {
      total: 0,
      high: 180,
      entered: cap === 180 ? null : 180 - cap,
    });
});

test("An old high or old change alone never keeps a price event active", () => {
  const base = board.enroll(scope, 0, [
    ["A", 130],
    ["B", 90],
    ["C", 90],
  ]);
  const packet = publish(base, 440, [
    [20, 0, 110],
    [260, 0, 100],
    [270, 1, 105],
    [430, 1, 90],
  ]);
  assert.deepEqual(packet[4], [
    [0, 100],
    [1, 90, 430, 105],
  ]);
  const reader = open(base, packet, scope, 440);
  assert.deepEqual(reader.quote("A", 100), {
    total: 100,
    high: 100,
    entered: null,
  });
  assert.deepEqual(reader.quote("B", 95), {
    total: 90,
    high: 105,
    entered: 430,
  });
  assert.deepEqual(reader.quote("C", 95), {
    total: 90,
    high: 90,
    entered: null,
  });
});

// Use each individual minute in the trailing window. No compressed histories,
// last-high heuristics or decision code from the implementation under test.
test("Exhaustive paths at irregular decision times agree with minute-by-minute replay", () => {
  const stamps = [0, 16, 149, 179, 180, 181, 235];
  const clocks = [
    180, 181, 190, 195, 196, 209, 234, 235, 239, 240, 329, 359, 360, 361, 414,
    415,
  ];
  let queries = 0;
  for (let seed = 0; seed < 3 ** stamps.length; seed++) {
    const prices = stamps.map((_, j) => Math.floor(seed / 3 ** j) % 3);
    const dense = Array(416);
    stamps.forEach((at, j) =>
      dense.fill(prices[j], at, stamps[j + 1] ?? dense.length),
    );
    const base = board.enroll(scope, 0, [[id, prices[0]]]);
    const log = stamps.flatMap((at, j) =>
      j && prices[j] !== prices[j - 1] ? [[at, 0, prices[j]]] : [],
    );
    const states = [null, null, null];
    for (const t of clocks) {
      const d = view(
        base,
        t,
        log.filter(([m]) => m <= t),
      );
      const values = dense.slice(t - 180, t + 1);
      const total = values.at(-1),
        high = Math.max(...values);
      for (let cap = 0; cap < 3; cap++) {
        const local = { id, limit: cap, since: 0, active: true };
        let last = t;
        while (last >= t - 180 && dense[last] <= cap) last--;
        const entered = last < t && last >= t - 180 ? last + 1 : null;
        assert.deepEqual(d.quote(id, cap), { total, high, entered });
        const vote = d.decide(local, states[cap]);
        const action =
          entered === null
            ? "quiet"
            : states[cap] && entered <= states[cap].checked
              ? "repeat"
              : "review";
        assert.equal(vote.action, action);
        if (action === "review") {
          assert.equal(vote.entered, entered);
          assert.equal(vote.until, entered + 180);
          assert.equal(vote.total, total);
        }
        states[cap] = wire(vote.state);
        assert.equal(
          d.decide(local, states[cap]).action,
          entered === null ? "quiet" : "repeat",
        );
        queries++;
      }
    }
  }
  assert.equal(queries, 104976);
});
test("Seeded multi-product delays, missed replies and per-watch histories stay independent", () => {
  const names = ["A", "B", "C", "D"];
  let rng = 817364;
  function pick(size) {
    rng = (1664525 * rng + 1013904223) >>> 0;
    return Math.floor((rng / 4294967296) * size);
  }
  let trials = 0;
  for (let trial = 0; trial < 50; trial++) {
    const timelines = names.map(() => [pick(8)]);
    const items = names.map((name, i) => [name, timelines[i][0]]);
    const base = board.enroll(scope, 0, items);
    const edits = [];
    for (let t = 1; t <= 1080; t++)
      for (const [i, record] of timelines.entries()) {
        const before = record[t - 1];
        const price = pick(9) === 0 ? pick(8) : before;
        if (before !== price) edits.push([t, i, price]);
        record.push(price);
      }
    const watches = names.map((name) => ({
      id: name,
      limit: pick(7),
      since: pick(181),
      active: true,
    }));
    const checked = names.map(() => null);
    for (let now = 180; now <= 1080; now += 1 + pick(248)) {
      const current = view(
        base,
        now,
        edits.filter(([t]) => t <= now),
      );
      for (const [i, watch] of watches.entries()) {
        const local = timelines[i];
        const prices = local.slice(now - 180, now + 1);
        const total = prices.at(-1);
        const high = Math.max(...prices);
        const last = prices.findLastIndex((v) => v > watch.limit);
        const entered = last < 0 || last === 180 ? null : now - 180 + last + 1;
        assert.deepEqual(current.quote(watch.id, watch.limit), {
          total,
          high,
          entered,
        });
        if (pick(3) === 0) continue;
        const action =
          entered === null || entered <= watch.since
            ? "quiet"
            : checked[i] && entered <= checked[i].checked
              ? "repeat"
              : "review";
        const vote = current.decide(watch, wire(checked[i]));
        assert.equal(vote.action, action);
        if (action === "review") assert.equal(vote.entered, entered);
        checked[i] = wire(vote.state);
        trials++;
      }
    }
  }
  assert.ok(trials > 800);
});
