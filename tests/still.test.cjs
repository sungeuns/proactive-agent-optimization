"use strict";
const test = require("node:test"),
  assert = require("node:assert/strict");
const S = require("../tools/stamp.js"),
  Still = require("../tools/still.cjs");
const market = ["market", "event", "KRW", "west"];
function example(format = "json", size = 1) {
  const rows = [
    ["A", 9700, 299],
    ["B", 9699, 301],
    ["C", 9100, 0],
  ];
  function add(previous, rows) {
    return S.next(previous, {
      market,
      approved: true,
      at: (previous?.[4] ?? 0) + 100,
      until: 1000,
      rows,
    });
  }
  const state = add(null, rows),
    text = Still.publish(state, size, format);
  const entries = rows.map(([item, p, f]) => {
    const grant = {
      market,
      grant: "trial" + item,
      item,
      approved: true,
      budget: 10000,
      at: 10,
      until: 900,
      keep: 600,
    };
    return {
      grant,
      saved: Still.keep({ grant, text, format, quote: [item, p, p + f, f], checked: 120 }),
    };
  });
  function make(revisions) {
    let v = state;
    for (const r of revisions) v = add(v, r);
    return {
      entries,
      current: Still.publish(v, size, format),
      head: v[3],
      now: v[4] + 24,
      complete: true,
    };
  }
  return { text, rows, entries, make };
}
const repeat = (x) => [x, x, x];
function check(args, expected) {
  assert.deepEqual(Still.reviewBatch(args), expected);
  assert.deepEqual(
    args.entries.map((e) => Still.review({ ...args, ...e })),
    expected,
  );
}
test("A fee edit within a public band, a reversal and a stockout all revoke the old quote", () => {
  for (const format of ["json", "html"])
    for (const size of [1, 2, 3]) {
      const { rows, make } = example(format, size);
      check(make([]), repeat("ready"));
      check(make([rows]), repeat("ready"));
      const changed = rows.map((_, i) => (i < size ? "changed" : "ready"));
      for (const value of [
        [9700, 300],
        [9700, 301],
        [null, null],
        [9699, 300],
      ]) {
        const update = [["A", ...value], ...rows.slice(1)];
        check(make([update]), changed);
        check(make([update, rows]), changed);
      }
    }
});
test("Expiry and revocation stay private even when the same capture is shared", () => {
  const { rows, make } = example();
  const p = make([rows]);
  const [a, b, c] = p.entries;
  a.grant.approved = false;
  b.grant.grant = "replacement";
  c.grant.budget = 12000;
  check(p, ["revoked", "replaced", "replaced"]);
  const q = example().make([rows]);
  q.entries[0].grant.keep = 50;
  check({ ...q, now: 719 }, ["replaced", "ready", "ready"]);
  check({ ...q, now: 720 }, ["replaced", "expired", "expired"]);
});
test("Reject missing coverage, stale head, contradictory identities and false continuity", () => {
  const { rows, make } = example();
  const p = make([rows]);
  for (const extra of [
    { complete: false },
    { complete: 1 },
    { head: 3 },
    { head: 0 },
    { head: "2" },
  ])
    check({ ...p, ...extra }, repeat("unverified"));
  for (const [change, result] of [
    [(d) => d[6][1][1]--, "unverified"],
    [(d) => (d[6][1][2] += 500), "unverified"],
    [(d) => d[6].reverse(), "replaced"],
    [(d) => (d[3] = 115), "unverified"],
    [(d) => (d[3] = 99), "unverified"],
    [(d) => d[4]++, "replaced"],
  ]) {
    const doc = JSON.parse(p.current);
    change(doc);
    check({ ...p, current: JSON.stringify(doc) }, repeat(result));
  }
  const fork = JSON.parse(p.current);
  fork[2] = 1;
  check({ ...p, current: JSON.stringify(fork), head: 1 }, repeat("unverified"));
  assert.throws(() => Still.reviewBatch({ ...p, now: 198 }));
});
test("An attested stale source is outside this model and cannot be detected from the ceiling", () => {
  const { rows, make } = example();
  const missed = make([rows]);
  check(missed, repeat("ready"));
  check({ ...missed, complete: false }, repeat("unverified"));
});
test("Malformed wires and malformed private receipts fail closed", () => {
  for (const fmt of ["html", "json"]) {
    const { text, make } = example(fmt);
    const view = make([]);
    for (const broken of [
      "",
      text + "\n",
      text.replace("9700", "09700"),
      text.replace("9700", "9801.5"),
      text.replace("9700", "<em>X</em>"),
      text.replace("10000", "9999"),
    ]) {
      assert.throws(() => Still.decode(broken, fmt));
    }
    for (const row of [
      ["A", 9700, 9000, 299],
      ["D", 9700, 9999, 299],
      ["A", 9700, 10001, 301],
      ["A", 9700, 9999, -1],
      ["A", 9699, 9999, 300],
    ]) {
      const p = structuredClone(view);
      p.entries[0].saved.quote = row;
      assert.throws(() => Still.reviewBatch(p));
    }
  }
});
test("Member, ordering, format and document boundaries are enforced", () => {
  const { make } = example(),
    p = make([]);
  check({ ...p, entries: [...p.entries].reverse() }, repeat("ready"));
  for (const other of [example("html"), example("json", 2)]) {
    assert.throws(() => Still.reviewBatch({ ...p, entries: [p.entries[0], other.entries[1]] }));
  }
  for (const entries of [[], Array(2001).fill(p.entries[0]), [p.entries[0], null]])
    assert.throws(() => Still.reviewBatch({ ...p, entries }));
  const q = structuredClone(p);
  q.entries[0].grant.market = ["other", "event", "KRW", "west"];
  check(q, ["replaced", "ready", "ready"]);
});
test("Exhaustively compare independent pending decisions across two missed publications", () => {
  const changes = [
    [9700, 299],
    [9700, 300],
    [9700, 301],
    [null, null],
  ];
  for (const size of [1, 2, 3])
    for (const x of changes)
      for (const y of changes)
        for (const z of changes) {
          const { rows, make } = example("json", size);
          const v1 = [["A", ...x], ["B", ...y], rows[2]],
            v2 = [["A", ...z], ...rows.slice(1)];
          const expected = rows.map((_, i) => {
            const from = Math.floor(i / size) * size;
            const part = (r) => JSON.stringify(r.slice(from, from + size));
            return [v1, v2, rows].every((r) => part(rows) === part(r)) ? "ready" : "changed";
          });
          check(make([v1, v2, rows]), expected);
        }
});
