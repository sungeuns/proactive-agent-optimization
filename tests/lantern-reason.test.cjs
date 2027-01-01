"use strict";
const { test } = require("node:test");
const assert = require("node:assert/strict");
const { withoutHolds } = require("../tools/lantern_reason.cjs");
const { sample, finish } = require("../examples/lantern/refresh.cjs");
function input() {
  const v = sample({ after: true });
  assert.equal(finish(v).state, "matched");
  v.last.reason = JSON.stringify({ check: v.last.response.check, held: false });
  return v;
}
function safe(v) {
  return withoutHolds(v.last, v.grant.label, v.now);
}
test("only an explicit no-hold observation for this check passes the extra filter", () => {
  assert.equal(safe(input()), true);
  const v = input();
  for (const x of [undefined, null, 0, 1, true, "false"]) {
    v.last.reason = JSON.stringify({ held: x, check: v.last.response.check });
    assert.equal(safe(v), false);
  }
});
test("stale, extra, repeated, personal or mismatched observations fail", () => {
  for (const f of [
    (v) => (v.last.reason = null),
    (v) =>
      (v.last.reason = v.last.reason.replace("false", 'false,"held":false')),
    (v) =>
      (v.last.reason = v.last.reason.replace(
        "false",
        'false,"customer":false',
      )),
    (v) =>
      (v.last.reason = v.last.reason.replace(
        v.last.response.check,
        v.first.response.check,
      )),
    (v) => (v.last.header = v.first.header),
    (v) =>
      (v.last.header = v.last.header.replace('"last":true', '"last":false')),
    (v) => (v.last.response.body.label = "OTHER"),
    (v) => (v.last.response.status = 404),
    (v) => (v.now += 10),
    (v) => v.last.response.body.read++,
    (v) => v.last.response.body.until--,
  ]) {
    const v = input();
    f(v);
    assert.equal(safe(v), false, String(f));
  }
});
