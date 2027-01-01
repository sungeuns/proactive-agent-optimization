"use strict";
const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const {
  experiment,
  presets,
  methods,
  baskets,
  costs,
} = require("../docs/lantern-turn.js");

test("model independent notices and two HTTP requests per private cart", () => {
  for (let n = 0; n <= 100; n++) {
    const { reads, simple, full, saved } = costs(n);
    assert.equal(reads, 100 * 9 + n);
    assert.equal(simple, 1100 + n);
    assert.equal(full, 900 + 3 * n);
    assert.equal(saved, (200 * (100 - n)) / simple);
  }
  for (const bad of [1.5, -1, 101, true, "1", NaN])
    assert.throws(() => costs(bad), RangeError);
});

const trial = (options = {}) =>
  experiment({
    preset: "ab",
    consent: "first",
    beforeScope: "same",
    beforeLimit: 2,
    afterScope: "pool",
    afterLimit: 2,
    event: "none",
    ...options,
  });
const settings = {
  S2: ["same", 2],
  S0: ["same", 0],
  P2: ["pool", 2],
  P0: ["pool", 0],
};
function change(preset, from, to, consent, event = "none") {
  return trial({
    preset,
    beforeScope: settings[from][0],
    beforeLimit: settings[from][1],
    afterScope: settings[to][0],
    afterLimit: settings[to][1],
    consent,
    event,
  });
}

test("all ten planned first-eligibility and preference cases have the expected basket and exact bill", () => {
  const cases = [
    ["ab", "S2", "P2", null, "AB", 198400],
    ["abb", "S2", "P2", null, "ABB", 302600],
    ["aaa", "P2", "P0", null, "AAA", 297600],
    ["bbbb", "S2", "S0", null, "BBBB", 396800],
    ["aab", "S2", "P0", null, "AAB", 297600],
    ["abbb", "S2", "P0", null, "ABBB", 396800],
    ["rank", "S0", "P0", "AA", "AB", 198400],
    ["rank3", "S2", "P2", "BBB", "ABB", 302600],
    ["cap", "S2", "S0", "BBB", "AAA", 297600],
    ["rank4", "P2", "P0", "AAAA", "ABBB", 396800],
  ];
  for (const [preset, from, to, previous, id, amount] of cases) {
    const run = change(
      preset,
      from,
      to,
      previous ? "better" : "first",
      preset === "abbb" ? "pause" : "none",
    );
    assert.equal(run.initial.best?.id ?? null, previous);
    assert.equal(run.changed.best.id, id);
    assert.equal(run.permitted, true);
    for (const method of methods) {
      const [one, two] = run.results[method];
      assert.deepEqual([one.visits, one.carts, one.alerts], [1, 0, 0]);
      const paused =
        preset === "abbb" && ["targets", "html", "json"].includes(method);
      assert.equal(one.status, paused ? "paused" : "unchanged");
      if (method === "targets" || method === "stale") {
        assert.equal(two.status, method === "targets" ? "targets" : "missed");
        assert.deepEqual([two.alerts, two.carts, two.display], [0, 0, null]);
      } else {
        assert.deepEqual(
          [two.status, two.visits, two.alerts, two.carts],
          ["shown", 2, 1, 1],
        );
        assert.deepEqual(
          [two.display.id, two.display.total, two.display.rank],
          [id, amount, 1],
        );
        assert.equal("A".repeat(two.display.a) + "B".repeat(two.display.b), id);
      }
    }
  }
});
test("unchanged, worse, previously eligible, over budget and immaterial updates create no opportunity", () => {
  const runs = [
    change("ab", "S2", "S2", "first"),
    change("rank", "P0", "S0", "better"),
    change("rank", "S0", "P0", "first"),
    change("aab", "S2", "P2", "first"),
    change("ab", "P2", "P0", "first"),
    change("already", "S2", "S0", "better"),
    trial({ consent: "better" }),
    trial({ consent: "targets" }),
  ];
  for (const run of runs) {
    assert.equal(run.permitted, false);
    for (const method of methods)
      for (const item of run.results[method])
        assert.deepEqual([item.alerts, item.carts, item.display], [0, 0, null]);
  }
});
test("permission withdrawn before or during the second visit blocks displays, only an opened cart counts", () => {
  for (const event of ["revoke", "during"]) {
    const run = trial({ event });
    for (const method of methods) {
      const entry = run.results[method][1];
      const count =
        event === "during" && ["manual", "html", "json"].includes(method)
          ? 1
          : 0;
      assert.deepEqual(
        [entry.carts, entry.alerts, entry.display],
        [count, 0, null],
      );
      if (event === "revoke") assert.equal(entry.status, "revoked");
      else if (count) assert.equal(entry.status, "during");
    }
  }
});
test("restoring terms after cart exposes the stale manual notice and prevents both automatic displays", () => {
  const { results } = trial({ event: "rollback" });
  const manual = results.manual[1];
  assert.deepEqual(
    [manual.status, manual.display.id, manual.alerts, manual.carts],
    ["wrong", "AB", 1, 1],
  );
  for (const mode of ["html", "json"]) {
    assert.deepEqual(results[mode][1], {
      status: "hold",
      alerts: 0,
      carts: 1,
      visits: 2,
      display: null,
    });
  }
  for (const mode of ["stale", "targets"])
    assert.equal(results[mode][1].carts, 0);
});
test("2,640 combinations cannot exceed two visits, one cart and one display or leak a second result on replay", () => {
  let scenarios = 0;
  for (const preset of Object.keys(presets))
    for (const from of Object.keys(settings))
      for (const to of Object.keys(settings))
        for (const consent of ["first", "better", "targets"])
          for (const event of [
            "none",
            "revoke",
            "during",
            "rollback",
            "pause",
          ]) {
            const run = change(preset, from, to, consent, event);
            assert.deepEqual(run.results.html, run.results.json);
            const repeat = run.replay();
            const again = run.replay();
            for (const id of methods) {
              const [one, two] = run.results[id];
              assert.equal(one.visits, 1);
              assert.equal(two.visits, 2);
              assert.equal(one.carts, 0);
              assert.equal(one.alerts, 0);
              assert.ok(two.alerts <= two.carts && two.carts <= 1);
              if (consent === "targets" || id === "targets" || id === "stale")
                assert.equal(two.carts, 0);
              if (two.display) {
                assert.ok(two.display.total <= two.display.cap);
                assert.equal(two.display.id, run.changed.best.id);
                assert.ok(
                  consent === "first"
                    ? run.initial.best === null
                    : run.initial.best !== null &&
                        run.initial.best.rank > two.display.rank,
                );
              }
              for (const record of [repeat[id], again[id]]) {
                assert.equal(record.status, "closed");
                assert.equal(record.visits, 2);
                assert.equal(record.alerts + record.carts, 0);
                assert.equal(record.display, null);
              }
            }
            scenarios++;
          }
  assert.equal(scenarios, 2640);
});
test("cart rejection, promotion quantity and strict inputs", () => {
  const first = baskets("aab", "same", 2).rows[0];
  assert.deepEqual(
    [first.reason, first.total, first.discounted],
    ["mixed", 312600, 0],
  );
  const second = baskets("aab", "pool", 2).rows[0];
  assert.deepEqual(
    [second.reason, second.total, second.discounted],
    ["over", 302600, 2],
  );
  const third = baskets("aab", "pool", 0).rows[0];
  assert.deepEqual(
    [third.reason, third.total, third.discounted],
    ["ok", 297600, 3],
  );
  assert.throws(() => {
    third.total = 0;
  }, TypeError);
  for (const bad of [
    { preset: "fake" },
    { preset: "constructor" },
    { event: "send" },
    { consent: true },
    { beforeScope: null },
    { afterLimit: "0" },
    { beforeLimit: 1 },
    { afterScope: "any" },
  ])
    assert.throws(() => trial(bad), RangeError);
});
test("the local teaching model has only a script and its predecessor and no network, persistence or delivery", () => {
  const read = (ext) =>
    fs.readFileSync(
      path.join(__dirname, "../docs/lantern-turn." + ext),
      "utf8",
    );
  const page = read("ko.html");
  assert.match(page, /connect-src 'none'/);
  assert.deepEqual(
    [...page.matchAll(/(?:src|href)="([^"]+)"/g)].map((m) => m[1]),
    ["lantern-turn.js", "lantern-duet.ko.html"],
  );
  assert.doesNotMatch(
    read("js"),
    /\b(?:fetch|Notification|XMLHttpRequest|localStorage|sessionStorage|indexedDB|innerHTML|WebSocket|sendBeacon)\b/,
  );
  for (const id of [
    "preset",
    "event",
    "consent",
    "before-scope",
    "after-scope",
    "before-limit",
    "after-limit",
    "reset",
    "replay",
    "repeat",
    ...methods,
  ])
    assert.equal(page.split('id="' + id + '"').length, 2);
  for (const preset of Object.keys(presets))
    assert.ok(page.includes('value="' + preset + '"'));
});
