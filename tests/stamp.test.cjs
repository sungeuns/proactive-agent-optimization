"use strict";
// Offline comparison against the raw, private seller timelines.
const test = require("node:test");
const assert = require("node:assert/strict");
const S = require("../tools/stamp.js");
const methods = ["price", "change", "bit", "gap", "item", "stamp", "json", "full"];
const market = ["shop", "edition", "KRW", "special"];
const limit = 10000;
const over = [9700, 301],
  free = [9700, 0],
  out = [null, null];
const request = (
  at = 11,
  rows = [
    ["A", ...over],
    ["B", ...out],
  ],
) => ({ approved: true, market: [...market], at, until: 200, rows });
const restore = (v) => JSON.parse(JSON.stringify(v));
const read = (s, method) => S.decode(S.pack(s, method), method);

test("Stamp only advances an approved, ordered edition within its original deadline", () => {
  assert.deepEqual(S.methods, methods);
  const input = request(),
    original = S.next(null, input);
  input.market[0] = "elsewhere";
  input.rows[0][1] = 1;
  assert.deepEqual(original, S.next(null, request()));
  for (const edit of [
    (x) => delete x.approved,
    (x) => (x.approved = 1),
    (x) => (x.approved = false),
    (x) => x.market.pop(),
    (x) => delete x.market[1],
    (x) => (x.market[1] = ""),
    (x) => (x.market[3] = "<br>"),
    (x) => (x.market[0] = "a".repeat(101)),
    (x) => (x.market[2] = "EUR"),
    (x) => (x.at = -0),
    (x) => (x.at = 1.2),
    (x) => (x.at = x.until),
    (x) => (x.until = x.at + 86400001),
    (x) => (x.until = Number.MAX_SAFE_INTEGER + 1),
    (x) => (x.rows = []),
    (x) => (x.rows = Array.from({ length: 2001 }, (_, i) => ["A" + i, 1, 1])),
    (x) => (x.rows[1][0] = "a"),
    (x) => (x.rows[0][0] = ".A"),
    (x) => (x.rows[0][0] = "A\n"),
    (x) => (x.rows[1][1] = 1),
    (x) => (x.rows[1][2] = 0),
    (x) => (x.rows[0][1] = 0),
    (x) => (x.rows[0][1] = "9700"),
    (x) => (x.rows[0][1] = Infinity),
    (x) => (x.rows[0][2] = NaN),
    (x) => (x.rows[0][2] = -0),
    (x) => (x.rows[0][2] = -1),
    (x) => (x.rows[0][2] = 1.5),
    (x) => (x.rows[0][2] = 1e12 - 9700),
    (x) => x.rows[0].push(3),
    (x) => x.rows[1].pop(),
  ]) {
    const x = request();
    edit(x);
    assert.throws(() => S.next(null, x), String(edit));
  }
  for (const edit of [
    (x) => (x.at = 11),
    (x) => (x.at = 10),
    (x) => x.until--,
    (x) => x.until++,
    (x) => x.rows.pop(),
    (x) => x.rows.reverse(),
    (x) => (x.rows[0][0] = "a"),
    (x) => (x.market[0] = "other"),
    (x) => (x.market[1] = "new"),
    (x) => (x.market[2] = "USD"),
    (x) => (x.market[3] = "default"),
  ]) {
    const x = request(12);
    edit(x);
    assert.throws(() => S.next(original, x), String(edit));
  }
  const boundary = {
    ...request(
      0,
      Array.from({ length: 2000 }, (_, i) => ["SKU." + i, 1, 1e12 - 2]),
    ),
    until: 86400000,
    market: ["m", "v", "USD", "us"],
  };
  assert.equal(read(S.next(null, boundary), "full")[6].length, 2000);
});

test("Stamp publishes canonical HTML or JSON, omits private amounts and rejects malformed snapshots", () => {
  const s = S.next(null, request());
  const html =
    "<pre>stamp-1 S shop edition KRW special 1 11 200<br>Item Price LastFeeChange<br>A 9700 1<br>B - 1</pre>";
  assert.equal(S.pack(s, "stamp"), html);
  const json = JSON.stringify([
    "stamp-1",
    "S",
    market,
    1,
    11,
    200,
    [
      ["A", 9700, 1],
      ["B", null, 1],
    ],
  ]);
  assert.equal(S.pack(s, "json"), json);
  assert.deepEqual(read(s, "stamp"), read(s, "json"));
  for (const m of methods) {
    assert.equal(S.encode(read(s, m), m), S.pack(s, m));
    if (m !== "full") assert.doesNotMatch(S.pack(s, m), /301/);
  }
  for (const invalid of [
    html + "\n",
    html.replace("A ", "<i>A</i> "),
    html.replace("A ", "A  "),
    html.replace("9700", "9.7e3"),
    html.replace("9700", "+9700"),
    html.replace("9700", "9700.0"),
    html.replace("B -", "a -"),
    html.replace("<br>", "\n"),
    html.replace("Fee", ""),
    html.replace(" 11 ", " 11 11 "),
    html.replace("B - 1", "B - 2"),
    html.replace("B - 1", "B - 0"),
    html.replace("B - 1", "B - 1 1"),
    json,
    "z".repeat(400001),
  ])
    assert.throws(() => S.decode(invalid, "stamp"));
  for (const invalid of [
    html,
    json + " ",
    json.slice(0, -1),
    "{}",
    json.replace("9700", "9700.0"),
    json.replace("null", "0"),
    json.replace('"KRW"', "null"),
  ]) {
    assert.throws(() => S.decode(invalid, "json"));
  }
  for (const [method, row] of [
    ["price", ["A", 1, 1]],
    ["full", ["A", null, 0]],
    ["full", ["A", 1, 1e12 - 1]],
    ["bit", ["A", 1, 0]],
    ["gap", ["A", 1, true]],
    ["item", ["A", 1, 0, 0]],
    ["stamp", ["A", 9700, 2]],
    ["json", ["A", 0, 1]],
  ]) {
    const doc = read(s, method);
    doc[6] = [row];
    assert.throws(() => S.encode(doc, method));
  }
  for (const m of ["fake", "constructor", "__proto__", "full", "json"])
    assert.throws(() => S.decode(html, m));
  assert.throws(() => S.pack(s, "constructor"));
  assert.throws(() => S.next(read(s, "item"), request(12)));
  const same = S.next(s, request(12));
  const item = read(same, "item");
  item[6][0][3] = 1;
  assert.throws(() => S.encode(item, "item"));
  const jsonDoc = read(same, "json");
  jsonDoc[6][0][2] = 3;
  assert.throws(() => S.decode(JSON.stringify(jsonDoc), "json"));
});

test("A restart preserves the last observed fee change through price changes, reversions and restock", () => {
  const track = [over, free, over, [9701, 301], out, out, over, over];
  let state = null;
  for (const [i, pair] of track.entries()) {
    const old = restore(state);
    const x = request(11 + i, [
      ["A", ...pair],
      ["B", ...over],
    ]);
    const saved = state;
    state = S.next(state, x);
    assert.deepEqual(saved, old);
    assert.deepEqual(state, S.next(old, x));
    const fee = [1, 2, 3, 3, 5, 5, 7, 7][i];
    const item = [1, 2, 3, 4, 5, 5, 7, 7][i];
    const dirty = Number(fee === i + 1);
    assert.deepEqual(read(state, "stamp")[6], [
      ["A", pair[0], fee],
      ["B", 9700, 1],
    ]);
    assert.deepEqual(read(state, "json"), read(state, "stamp"));
    assert.deepEqual(read(state, "item")[6][0], ["A", pair[0], item, dirty]);
    assert.deepEqual(read(state, "bit")[6][0], ["A", pair[0], dirty]);
    assert.deepEqual(read(state, "full")[6][0], ["A", ...pair]);
  }
  for (const edit of [
    (x) => (x[3] = 0),
    (x) => (x[1] = "S"),
    (x) => (x[6][0][2] = null),
    (x) => (x[6][0][3] = 0),
    (x) => (x[6][0][3] = 8),
    (x) => (x[6][0][4] = 9),
    (x) => (x[6][1][0] = "A"),
  ]) {
    const saved = restore(state);
    edit(saved);
    assert.throws(() => S.pack(saved, "json"));
    assert.throws(() =>
      S.next(
        saved,
        request(20, [
          ["A", ...over],
          ["B", ...over],
        ]),
      ),
    );
  }
  const max = restore(state);
  max[3] = 1e6;
  assert.throws(() => S.next(max, request(20)));
});

test("Reject stale or contradictory last-change observations without mutating the prior decision", () => {
  for (const method of ["stamp", "json", "item"]) {
    const decide = (rev, unit, marker, prior, budget = limit) =>
      S.decide(
        method,
        method === "item" ? ["A", unit, marker, 0] : ["A", unit, marker],
        rev,
        prior,
        budget,
      );
    const prior = { ...decide(4, 9700, 2, null), fee: 301 };
    Object.freeze(prior);
    for (const r of [3, 4]) assert.throws(() => decide(r, 9700, 2, prior));
    for (const marker of [1, 3, 4]) assert.throws(() => decide(5, 9700, marker, prior));
    assert.throws(() => decide(5, null, 2, prior));
    if (method === "item") assert.throws(() => decide(5, 9701, 2, prior));
    for (const b of [0, -1, NaN, 1e12, "10000"]) assert.throws(() => decide(5, 9700, 2, prior, b));
    const expensive = decide(6, 10001, 5, prior);
    assert.equal(expensive.check, false);
    assert.equal(expensive.fee, null);
    assert.equal(decide(7, 9700, method === "item" ? 7 : 5, expensive).check, true);
  }
});

// Publish all timelines together. Other products' changes must never rewrite
// this product's fee marker. Simulate a restart before each observation.
function publish(tracks) {
  let state = null;
  return tracks[0].map((_, i) => {
    const rows = tracks.map((t, j) => ["X" + j, ...t[i]]);
    state = S.next(restore(state), request(i + 1, rows));
    const docs = Object.fromEntries(methods.map((m) => [m, read(state, m)]));
    assert.deepEqual(docs.stamp, docs.json);
    return docs;
  });
}

function received(t, docs, index, method, seen) {
  let memory = null;
  const checked = [];
  for (const i of seen) {
    const doc = docs[i][method];
    const decision = S.decide(method, doc[6][index], doc[3], memory, limit);
    memory = decision;
    if (decision.check) {
      checked.push(i);
      const [price, fee] = t[i];
      memory = { ...decision, fee };
      if (price + fee <= limit) break;
    }
  }
  return checked;
}

test("Identical prices and adjacent dirty bits conceal different fees after a missed observation", () => {
  const tracks = [
    [over, free, free],
    [over, over, over],
    [over, [9701, 301], over],
  ];
  const docs = publish(tracks);
  const checks = (method) => tracks.map((t, j) => received(t, docs, j, method, [0, 2]));
  assert.deepEqual(checks("bit"), [[0], [0], [0]]);
  assert.deepEqual(checks("change"), checks("bit"));
  assert.deepEqual(checks("gap"), [
    [0, 2],
    [0, 2],
    [0, 2],
  ]);
  assert.deepEqual(checks("item"), [[0, 2], [0], [0, 2]]);
  assert.deepEqual(checks("stamp"), [[0, 2], [0], [0]]);
  assert.deepEqual(checks("json"), checks("stamp"));
  assert.deepEqual(checks("full"), [[2], [], []]);
});

// Look back from the current sample to the last actual check. Use raw
// observations throughout, never read the publisher's counters or dirty bits.
function expected(t, seen, method) {
  const checked = [];
  for (const [pos, i] of seen.entries()) {
    const [price, fee] = t[i];
    if (price === null || price > limit) continue;
    const valid = price + fee <= limit;
    if (method === "full" && !valid) continue;
    if (method === "change" && pos && t[seen[pos - 1]][0] === price) continue;
    if (checked.length && !["price", "change", "full"].includes(method)) {
      const last = checked.at(-1);
      const intervening = seen.slice(0, pos + 1).filter((k) => k >= last);
      const cached = t[last][1];
      let usable = true;
      for (let k = 1; k < intervening.length; k++) {
        const a = intervening[k - 1],
          b = intervening[k];
        const missed = b > a + 1;
        if (method === "gap" && missed) usable = false;
        if (t[b][0] === null || t[b][1] !== t[b - 1][1]) usable = false;
        if (method === "stamp" || method === "json" || (method === "item" && missed)) {
          for (const [unit, shipping] of t.slice(a + 1, b + 1)) {
            if (shipping !== t[a][1] || (method === "item" && unit !== t[a][0])) usable = false;
          }
        }
      }
      if (usable && price + cached > limit) continue;
    }
    checked.push(i);
    if (valid) break;
  }
  return checked;
}

test("All public policies match a private-history oracle on every 3-step path and reception mask", () => {
  const options = [over, free, [9700, 300], [9701, 301], [9701, 0], [10000, 0], [10001, 0], out];
  const tracks = options.flatMap((a) =>
    options.flatMap((b) => options.map((c) => [over, a, b, c])),
  );
  const docs = publish(tracks);
  for (const [j, t] of tracks.entries()) {
    for (let mask = 0; mask < 8; mask++) {
      const seen = [0, ...[1, 2, 3].filter((k) => mask & (1 << (k - 1)))];
      for (const method of methods) {
        const actual = received(t, docs, j, method, seen);
        assert.deepEqual(actual, expected(t, seen, method), method + " SKU " + j + " mask " + mask);
        if (method !== "change" && method !== "bit") {
          const first = seen.find((k) => t[k][0] !== null && t[k][0] + t[k][1] <= limit);
          if (first !== undefined) assert.equal(actual.at(-1), first);
        }
      }
    }
  }
});

test("Stamp cap includes initial quote and applies separately to each watch", () => {
  const { build, compare } = require("../tools/stamp_replay.js");
  const source = build([
    [over, over],
    [free, free],
    [free, free],
  ]);
  for (const n of [0, -1, 1.5, 4, NaN, true])
    assert.throws(() => compare(source, [0, 2], limit, n));
  const one = compare(source, [0, 2], limit, 1);
  const two = compare(source, [0, 2], limit, 2);
  assert.equal(one.totals.reachable, 2);
  assert.equal(one.totals.policies.full.found, 2);
  assert.equal(one.totals.policies.stamp.found, 0);
  assert.equal(one.totals.policies.stamp.checks, 2);
  assert.equal(two.totals.policies.stamp.found, 2);
  assert.equal(two.totals.policies.stamp.checks, 4);
  assert.deepEqual(two, compare(source, [0, 2], limit));
});
