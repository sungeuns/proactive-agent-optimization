"use strict";

const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const {
  begin,
  move,
  names,
  number,
  simulated,
  floors,
} = require("../docs/lantern-flock.js");
const order = ["A", "B", "C", "D"];
const fresh = (total) => ({ state: "new", total });
const example = () => ({
  A: fresh(104200),
  B: { state: "old" },
  C: fresh(94200),
  D: fresh(89500),
});
const unreadable = new Proxy(
  {},
  {
    get() {
      throw new Error("Unexpected read");
    },
  },
);
const permutations = (rows) =>
  rows.length
    ? rows.flatMap((id) =>
        permutations(rows.filter((row) => row !== id)).map((rest) => [
          id,
          ...rest,
        ]),
      )
    : [[]];

test("a successful grant selects the first affordable new offer and suppresses repeats", () => {
  const g = begin(order, 100000, 3);
  const r = g.run("full", example());
  assert.deepEqual(r.winner, { id: "C", rank: 3, total: 94200 });
  assert.deepEqual(
    [r.used, r.remaining, r.carts, r.alerts, r.added],
    [2, 1, 2, 1, 1],
  );
  assert.deepEqual(
    r.trace.map((t) => t.reason),
    ["over", "old", "found"],
  );
  assert.throws(() => {
    r.winner.id = "D";
  }, TypeError);
  for (let i = 0; i < 4; i++) {
    const again = g.run("full", unreadable);
    assert.deepEqual(
      [again.status, again.used, again.carts, again.alerts, again.added],
      ["spent", 2, 0, 1, 0],
    );
  }
});
test("24 orderings, 4 cart budgets and 16 fresh sets preserve priority and totals", () => {
  const totals = { A: 104200, B: 100000, C: 94200, D: 89500 };
  let checked = 0;
  for (const permutation of permutations(order)) {
    for (let mask = 0; mask < 16; mask++) {
      const eligible = order.filter((_, i) => mask & (1 << i));
      const rows = Object.fromEntries(
        order.map((id) => [
          id,
          eligible.includes(id) ? fresh(totals[id]) : { state: "none" },
        ]),
      );
      for (let limit = 1; limit <= 4; limit++) {
        const prefix = permutation
          .filter((id) => eligible.includes(id))
          .slice(0, limit);
        const winner = prefix.find((id) => totals[id] <= 100000);
        const result = begin(permutation, 100000, limit).run("full", rows);
        assert.equal(result.winner?.id, winner);
        assert.equal(
          result.carts,
          winner ? prefix.indexOf(winner) + 1 : prefix.length,
        );
        assert.equal(result.alerts, winner ? 1 : 0);
        assert.equal(result.used + result.remaining, limit);
        checked++;
      }
    }
  }
  assert.equal(checked, 1536);
});
test("a rank move swaps the two products without a duplicate or a lost row", () => {
  assert.deepEqual(Object.keys(names), order);
  for (const permutation of permutations(order)) {
    for (const id of permutation)
      for (let rank = 1; rank <= 4; rank++) {
        const changed = move(permutation, id, rank);
        assert.equal(changed[rank - 1], id);
        assert.deepEqual([...changed].sort(), order);
        assert.deepEqual(
          move(changed, id, permutation.indexOf(id) + 1),
          permutation,
        );
      }
  }
  const personal = order.slice();
  const g = begin(personal, 100000, 3);
  personal.reverse();
  assert.equal(g.run("full", example()).winner.id, "C");
});
test("no catalog reads on partial data or withdrawn permission", () => {
  const g = begin(order, 100000, 3);
  for (const scope of ["partial", null, "", "FULL"]) {
    const r = g.run(scope, unreadable);
    assert.deepEqual([r.status, r.used, r.winner], ["partial", 0, null]);
  }
  assert.equal(g.revoke().status, "revoked");
  const r = g.run("full", unreadable);
  assert.deepEqual(
    [r.status, r.remaining, r.used, r.added],
    ["revoked", 3, 0, 0],
  );
  assert.equal(g.revoke().alerts, 0);
});
test("an unresolved higher candidate must never cause a fallback", () => {
  for (const flag of ["unknown", "multiple", "bogus", undefined]) {
    const r = begin(order, 100000, 3).run("full", {
      A: { state: flag },
      B: unreadable,
    });
    assert.deepEqual(
      [r.status, r.carts, r.winner],
      [flag === "multiple" ? "multiple" : "unknown", 0, null],
    );
  }
  const r = begin(order, 100000, 3).run("full", {
    A: fresh(120000),
    B: { state: "multiple" },
    C: unreadable,
  });
  assert.deepEqual([r.status, r.used, r.winner], ["multiple", 1, null]);
});
test("only the selected new candidates expose a total", () => {
  const blocked = (state) => ({
    state,
    get total() {
      throw new Error("unexpected total");
    },
  });
  const r = begin(order, 100000, 3).run("full", {
    A: blocked("old"),
    B: blocked("none"),
    C: fresh(100000),
    D: unreadable,
  });
  assert.deepEqual([r.used, r.winner.id, r.winner.total], [1, "C", 100000]);
  const empty = begin(order, 100000, 3).run("full", {
    A: blocked("old"),
    B: blocked("none"),
    C: blocked("old"),
    D: blocked("none"),
  });
  assert.deepEqual(
    [empty.status, empty.used, empty.winner],
    ["empty", 0, null],
  );
});
test("every failed cart consumes consent once, while a later wake starts at the top", () => {
  const g = begin(order, 100000, 2);
  const r = g.run("full", { A: { state: "error" }, B: unreadable });
  assert.deepEqual([r.status, r.used, r.remaining], ["error", 1, 1]);
  const second = g.run("full", { A: fresh(99000), B: unreadable });
  assert.deepEqual(
    [
      second.status,
      second.winner.id,
      second.carts,
      second.used,
      second.remaining,
    ],
    ["found", "A", 1, 2, 0],
  );
  assert.equal(g.run("full", unreadable).status, "spent");
  assert.equal(g.revoke().alerts, 1);
  assert.equal(g.run("full", unreadable).status, "revoked");
});
test("the lifetime cart cap survives repeated checks and higher over-budget results", () => {
  const g = begin(order, 100000, 2);
  const first = g.run("full", {
    A: fresh(100001),
    B: { state: "unknown" },
    C: unreadable,
  });
  assert.deepEqual(
    [first.status, first.used, first.remaining],
    ["unknown", 1, 1],
  );
  const second = g.run("full", example());
  assert.deepEqual(
    [second.status, second.used, second.carts, second.alerts],
    ["limit", 2, 1, 0],
  );
  assert.equal(g.run("full", unreadable).status, "limit");
  assert.equal(begin(order, 100000, 1).run("full", example()).status, "limit");
});
test("wrong values and duplicate products cannot select a cheaper substitute", () => {
  for (const bad of [
    ["A", "B", "C", "C"],
    ["A", "B"],
    [...order, "E"],
    ["A", "B", "C", "X"],
  ]) {
    assert.throws(() => begin(bad, 100000, 3), RangeError);
    assert.throws(() => move(bad, "A", 1), RangeError);
  }
  for (const v of [
    -1,
    0,
    1.1,
    1e9,
    NaN,
    Infinity,
    "1",
    true,
    null,
    undefined,
  ]) {
    assert.throws(() => begin(order, v, 1), RangeError);
    assert.throws(() => begin(order, 10, v), RangeError);
    const r = begin(order, 100000, 3).run("full", {
      A: fresh(v),
      B: unreadable,
    });
    assert.deepEqual([r.status, r.used, r.winner], ["error", 1, null]);
  }
  for (const value of [
    "1e3",
    " 1",
    "0",
    "001",
    "1,000",
    "1000000000",
    "",
    null,
    5,
  ])
    assert.equal(number(value), null);
  assert.equal(number("999999999"), 999999999);
  assert.equal(number("1"), 1);
});
const approved = () =>
  Object.fromEntries(
    order.map((id) => [
      id,
      simulated(id, id === "B" ? "old" : "new", floors[id]),
    ]),
  );
test("the same one-cart permission finds zero or one offer depending on the seller minimum", () => {
  const rows = approved();
  const base = begin(order, 100000, 1).run("full", rows);
  assert.deepEqual([base.status, base.used, base.alerts], ["limit", 1, 0]);
  const grant = begin(order, 100000, 1, true);
  const result = grant.run("full", rows);
  assert.deepEqual(
    result.trace.map((s) => s.reason),
    ["skip", "old", "found"],
  );
  assert.deepEqual(
    [result.winner.id, result.winner.total, result.used, result.alerts],
    ["C", 94200, 1, 1],
  );
  assert.equal(grant.run("full", unreadable).status, "spent");
  assert.throws(() => begin(order, 100000, 1, "false"), RangeError);
});
test("only a strict excess prunes, and every actual winner requires a cart", () => {
  const rows = approved();
  rows.A = simulated("A", "new", 110000);
  const equal = begin(order, 104200, 1, true).run("full", rows);
  assert.deepEqual(
    [equal.trace[0].reason, equal.used, equal.alerts],
    ["over", 1, 0],
  );
  rows.A = {
    state: "new",
    minimum: floors.A,
    get total() {
      throw new Error("skipped cart");
    },
  };
  rows.C = simulated("C", "new", 100001);
  const higher = begin(order, 100000, 2, true).run("full", rows);
  assert.deepEqual([higher.winner.id, higher.used], ["D", 2]);
  const none = begin(order, 1000, 1, true).run("full", rows);
  assert.deepEqual([none.used, none.alerts, none.status], [0, 0, "empty"]);
});
test("an inconsistent simulated offer cannot prune or choose a substitute", () => {
  const grant = begin(order, 100000, 1, true);
  for (const total of [null, 0, 104199, 99000, Infinity, "104200"]) {
    const r = grant.run("full", {
      A: simulated("A", "new", total),
      B: unreadable,
    });
    assert.deepEqual([r.status, r.used, r.alerts], ["invalid", 0, 0]);
  }
  assert.equal(grant.run("full", example()).status, "invalid");
  assert.equal(grant.run("full", approved()).winner.id, "C");
});
test("a minimum cannot override uncertainty, failed checks, priority, consent or partial data", () => {
  for (const flag of ["multiple", "unknown", "error"]) {
    const grant = begin(order, 100000, 2, true);
    assert.equal(grant.run("partial", unreadable).status, "partial");
    const r = grant.run("full", {
      A: simulated("A", flag, 104200),
      B: unreadable,
    });
    assert.deepEqual(
      [r.status, r.used, r.alerts],
      [flag, flag === "error" ? 1 : 0, 0],
    );
    grant.revoke();
    assert.equal(grant.run("full", unreadable).status, "revoked");
  }
  for (const sequence of permutations(order)) {
    for (const target of [89499, 89500, 94200, 100000, 104200]) {
      const truth = begin(sequence, target, 4).run("full", approved());
      const actual = begin(sequence, target, 1, true).run("full", approved());
      assert.deepEqual(actual.winner, truth.winner);
      assert.equal(actual.used, truth.alerts);
    }
  }
});
test("the decision demo has no remote requests, persistent records or notifications", () => {
  const read = (ext) =>
    fs.readFileSync(
      path.join(__dirname, "../docs/lantern-flock." + ext),
      "utf8",
    );
  const html = read("ko.html");
  assert.match(html, /connect-src 'none'/);
  assert.deepEqual(
    [...html.matchAll(/(?:src|href)="([^"]+)"/g)].map((m) => m[1]),
    ["lantern-flock.js", "lantern-islands.ko.html"],
  );
  assert.doesNotMatch(
    read("js"),
    /\b(?:fetch|Notification|XMLHttpRequest|localStorage|sessionStorage|indexedDB|innerHTML|WebSocket|sendBeacon)\b/,
  );
  for (const id of order) {
    for (const field of ["row", "rank", "state", "total", "floor", "out"])
      assert.equal(html.split('id="' + field + "-" + id + '"').length, 2);
  }
});
