"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const {spawnSync} = require("node:child_process");
const path = require("node:path");
const A = require("../docs/audit-core.js");
const R = require("../docs/replay-core.js");
const base = () => JSON.parse(JSON.stringify(R.sample[0]));
const run = (args, input) => spawnSync(process.execPath,
  [path.join(__dirname, "../tools/replay.cjs"), ...args], {input, encoding:"utf8"});
const outcome = (watch, delay) => R.replay([watch], delay).details[0].after;

test("display is graded once per grant against independent checkout", () => {
  const report = R.replay(R.sample);
  assert.deepEqual([report.rows, report.comparable, report.eligible, report.negative, report.controls],
    [10,9,7,1,1]);
  assert.deepEqual([report.gained, report.lost, report.invalidCreated, report.invalidFixed], [3,1,0,1]);
  assert.equal(report.readsPerArm, 10);
  assert.equal(report.details[5].after.reason, "changed");
  assert.equal(report.details[6].after.reason, "permission");
  assert.equal(report.details[7].after.check, null);
  assert.equal(report.details[8].comparable, false);
  assert.equal(report.details[9].after.check, 2);
  for (const delay of [0, 1, 9, 15, 25, 900, 86400]) {
    const r = R.replay(R.sample, delay);
    for (const arm of [r.before, r.after]) {
      assert.equal(arm.hit + arm.miss, r.eligible);
      assert.ok(arm.timely <= arm.hit);
    }
    assert.equal(r.gained - r.lost, r.after.hit - r.before.hit);
    assert.equal(r.invalidCreated - r.invalidFixed, r.after.invalid - r.before.invalid);
  }
  assert.doesNotMatch(JSON.stringify(report), /short-sale|690000|KRW|ceiling/);
});

test("exact end, overlapping in-flight checks, rollback and second opening", () => {
  const row = base();
  assert.equal(outcome(row, 24).outcome, "hit");
  assert.equal(outcome(row, 25).reason, "queue");
  row.checks.push({...row.checks[0], at:85, after:{...row.checks[0].after, valid_until:300}});
  row.windows.push({start:110, end:160, total:690000});
  assert.deepEqual(outcome(row, 25), {outcome:"hit", reason:"matched", check:2, delay:50});
  row.checks[0].after.valid_until = 300;
  const report = R.replay([row], 25);
  assert.deepEqual(report.details[0].after, {outcome:"invalid", reason:"changed", check:1, delay:null});
  assert.equal(report.after.hit, 0);
  assert.equal(report.after.miss, 1);
  assert.equal(report.after.invalid, 1);
});

test("cross quote, deadline, permission and price with an independent oracle", () => {
  let count = 0;
  for (const total of [null, 689999, 690000, 700001])
  for (const stock of [true, false])
  for (const sku of ["Q","S"])
  for (const currency of ["KRW", "USD"])
  for (const revoked of [0, 60, 75, 90, 91, null])
  for (const intent of ["browse", "interest", "watch"])
  for (const end of [90, 91]) {
    const row = base();
    row.intent = intent;
    row.revoked_at = revoked;
    row.windows[0].end = end;
    Object.assign(row.checks[0].after, {total, stock, sku, currency});
    const allowed = intent === "watch" && (revoked === null || revoked > 90);
    const wouldShow = allowed && stock && sku === "Q" && currency === "KRW" &&
      total !== null && total <= 700000;
    const hit = wouldShow && total === 690000 && end > 90;
    const r = R.replay([row], 15);
    assert.equal(r.after.hit, Number(hit));
    assert.equal(r.after.invalid, Number(wouldShow && !hit));
    assert.equal(r.eligible, Number(intent === "watch" && (revoked === null || revoked > 60)));
    count++;
  }
  assert.equal(count, 1152);
});

test("missing data does not hide harm or become a known abstention", () => {
  const row = base();
  row.checks.push({at:85, before:null, after:null});
  const late = R.replay([row]);
  assert.equal(late.after.hit, 1);
  assert.equal(late.missingChecks, 1);
  assert.ok(late.failures.includes("incomplete"));
  row.checks[0].before = null;
  row.checks[0].after.total--;
  const unknown = R.replay([row]);
  assert.equal(unknown.comparable, 0);
  assert.equal(unknown.after.unpairedInvalid, 1);
  assert.ok(unknown.failures.includes("invalid"));
  row.windows = null;
  assert.equal(outcome(row).reason, "ledger");
  row.windows = [];
  assert.equal(outcome(row).outcome, "invalid");
  row.checks[0].after = "unreadable";
  assert.equal(outcome(row).outcome, "unknown");
  row.checks.pop();
  assert.equal(outcome(row).outcome, "quiet");
});

test("reject ambiguous nested input, overlapping windows and bad timing", () => {
  const raw = JSON.stringify([base()]);
  assert.throws(() => A.parse(raw), {code:"shape"});
  assert.deepEqual(R.parse(raw), [base()]);
  assert.throws(() => R.parse(raw.replace('"stock":true', '"stock":true,"\\u0073tock":false')),
    {code:"row", row:1});
  assert.throws(() => R.parse(raw.replace('"at":75','"at":75.0')), {code:"row"});
  assert.throws(() => R.parse("[[[[[[1]]]]]]"), {code:"shape"});
  assert.throws(() => R.replay([base(),base()]), {code:"duplicate", row:2});
  for (const change of [
    r => r.checks.push(r.checks[0]), r => r.windows.push(r.windows[0]),
    r => r.checks[0].at = Number.MAX_SAFE_INTEGER, r => r.windows[0].end = 60,
    r => r.checks[0].after.token = "hidden", r => r.checks = [],
    r => r.intent = "auto", r => r.checks[0].before = [], r => r.until = -1,
    r => r.checks = Array(65).fill(r.checks[0]), r => r.windows = Array(65).fill(r.windows[0])
  ]) {
    const row = base();
    change(row);
    assert.throws(() => R.replay([row]), {row:1});
  }
});

test("CLI gate needs observed negatives, known evidence and each watch hit", () => {
  const example = run(["--sample"]);
  assert.equal(example.status, 0);
  assert.deepEqual(JSON.parse(run(["--delay","25","-"], example.stdout).stdout), R.replay(R.sample,25));
  const strict = rows => run(["--require-clean","-"], JSON.stringify(rows));
  assert.equal(strict(R.sample).status, 1);
  const negative = structuredClone(R.sample[3]);
  assert.equal(strict([base(),negative]).status, 0);
  for (const q of ["unreadable", null, {...negative.checks[0].after, sku:"S"}]) {
    negative.checks[0].after = q;
    assert.equal(strict([base(),negative]).status, 1);
  }
  for (const args of [["--delay","86401","-"], ["--delay","5.5","-"], ["https://invalid.example"], ["-"]]) {
    const result = run(args, "private-987");
    assert.equal(result.status, 2);
    assert.equal(result.stdout, "");
    assert.doesNotMatch(result.stderr, /private-987/);
  }
});
