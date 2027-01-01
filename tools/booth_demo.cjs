"use strict";
// Simulated device, virtual time and local SQLite. No real alerts or network.
const { DatabaseSync } = require("node:sqlite");
const { enroll, receive, revoke } = require("./booth.cjs");
const assert = require("node:assert/strict");
async function demo(trial) {
  const db = new DatabaseSync(":memory:");
  const id = "lesson",
    scope = "A.63122",
    sku = "X03";
  const outcomes = [];
  try {
    enroll(db, {
      id,
      scope,
      sku,
      budget: 10000,
      from: 0,
      until: 20000,
      approved: true,
    });
    for (let rev = 1; rev <= 2; rev++) {
      let ms = rev * 5000;
      const ship = rev === 1 ? 241 : 271;
      const offer = {
        id,
        scope,
        sku,
        rev,
        at: ms,
        until: ms + 4000,
        unit: 9703,
        ship,
        fee: 0,
        total: 9703 + ship,
      };
      if (trial === "missed" && rev === 1) {
        outcomes.push(null);
        continue;
      }
      const response = await receive(db, offer, {
        now: () => ms,
        quote: async () => {
          ms += 250;
          if (trial === "revoke") revoke(db, id);
          return trial === "changed" ? [301, 0, 10004] : [ship, 0, 9703 + ship];
        },
        present: async (row, live) => {
          assert(live() && row.total <= 10000);
          ms += 520;
          return trial !== "interrupted" && live();
        },
      });
      if (trial === "lost" && rev === 1) {
        outcomes.push(null);
        continue;
      }
      outcomes.push(response.stop);
      if (response.stop) break;
    }
    return {
      trial,
      outcomes,
      ...db
        .prepare("SELECT spent,displayed,revoked FROM booth WHERE id=?")
        .get(id),
    };
  } finally {
    db.close();
  }
}
async function main() {
  for (const [trial, displayed, results] of [
    ["normal", 1, [true]],
    ["missed", 2, [null, true]],
    ["lost", 1, [null, true]],
    ["changed", 0, [false, false]],
    ["interrupted", 0, [false, false]],
    ["revoke", 0, [true]],
  ]) {
    const actual = await demo(trial);
    assert.equal(actual.spent, 1);
    assert.equal(actual.displayed, displayed);
    assert.equal(actual.revoked, Number(trial === "revoke"));
    assert.deepEqual(actual.outcomes, results);
    console.log(JSON.stringify(actual));
  }
}
if (require.main === module)
  main().catch((e) => {
    console.error(e);
    process.exitCode = 1;
  });
