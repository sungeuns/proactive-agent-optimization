"use strict";
const fs = require("node:fs"),
  assert = require("node:assert/strict"),
  path = require("node:path");
const { DatabaseSync } = require("node:sqlite");
const api = require("../tools/offerwatch_renew_droplease.cjs");
const dir = fs.mkdtempSync(path.join(process.cwd(), ".droplease-test-"));
const file = path.join(dir, "state.db");
const now = (t, op = "view", o = {}) => api.act(file, op, o, () => t).answer;
const start = { cap: 110000, version: 0 };
function q(version, end, amount = 105000) {
  return {
    version,
    end,
    scope: api.scope,
    status: amount === null ? 400 : 201,
    amount,
    until: end + 500,
    closed: end + 2000,
  };
}
try {
  assert.deepEqual(
    api.demo().map((x) => x.status),
    "watching show show show hidden hidden hidden retired retired".split(" "),
  );
  for (const bad of [
    null,
    { ...start, cap: 1.2 },
    { ...start, cap: 120000 },
    { ...start, private: true },
  ])
    assert.throws(() => now(1, "enroll", bad));
  assert.equal(now(100, "enroll", start).status, "watching");
  assert.throws(() => now(100, "enroll", start));
  assert.equal(fs.statSync(file).mode & 0o077, 0);
  const alias = path.join(dir, "link");
  fs.symlinkSync(file, alias);
  assert.throws(() => api.act(alias, "view"));
  assert.equal(now(110, "quote", q(1, 99)).status, "hidden");
  const first = q(1, 120, 110000);
  assert.equal(now(125, "quote", first).until, 570);
  assert.equal(now(569).amount, 110000);
  assert.equal(now(570).status, "hidden");
  assert.equal(now(571, "quote", first).status, "hidden");
  assert.equal(now(580, "quote", q(2, 578, 110001)).status, "hidden");
  assert.equal(now(585, "quote", first).status, "superseded");
  assert.equal(now(590, "quote", q(3, 589, null)).status, "hidden");
  const offer = q(4, 601);
  assert.equal(now(603, "quote", offer).status, "show");
  assert.equal(now(602).status, "hidden");
  assert.equal(now(605, "quote", offer).status, "hidden");
  assert.equal(now(610, "quote", q(5, 609)).status, "show");
  assert.equal(now(611, "quote", q(5, 609, 100000)).status, "hidden");
  assert.equal(now(612, "quote", q(5, 609)).status, "hidden");
  assert.equal(now(620, "quote", q(6, 619)).status, "show");
  assert.equal(now(621, "withdraw").status, "hidden");
  assert.equal(now(622, "quote", q(6, 619)).status, "hidden");
  assert.equal(now(630, "quote", q(7, 631)).status, "hidden");
  assert.equal(now(635).status, "hidden");
  for (const extra of [
    { scope: "other" },
    { status: 400 },
    { amount: null },
    { amount: 1 },
    { until: 630 },
    { until: 3000 },
    { version: "8" },
    { extra: true },
  ]) {
    assert.equal(
      now(640, "quote", { ...q(8, 639), ...extra }).status,
      "hidden",
    );
  }
  assert.equal(now(650, "quote", q(9, 649)).status, "show");
  assert.equal(now(651, "quote", q(8, 630)).status, "superseded");
  assert.equal(now(652).status, "show");
  assert.equal(
    now(653, "quote", { ...q(10, 653), until: 653 }).status,
    "hidden",
  );
  assert.equal(now(1, "retire").status, "retired");
  assert.equal(now(680, "quote", q(11, 679)).status, "retired");
  assert.equal(now(681).status, "retired");
  const db = new DatabaseSync(file, { readOnly: true });
  try {
    assert.equal(db.prepare("SELECT data FROM watch").get().data, "{}");
  } finally {
    db.close();
  }
  console.log(
    "DropLease offline reader, expiry, stale replay, invalid scope and consent checks passed.",
  );
} finally {
  fs.rmSync(dir, { recursive: true, force: true });
}
