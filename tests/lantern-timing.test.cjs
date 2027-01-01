"use strict";
const { test } = require("node:test");
const assert = require("node:assert/strict");
const { run } = require("../tools/lantern_timing.cjs");
const now = 1800000000,
  label = "LAB-LIGHTS",
  check = "a".repeat(32);
function sample(expires = null, last = null) {
  return {
    now,
    at: now + 60,
    lead: 2,
    early: true,
    limited: true,
    label,
    check,
    format: "json",
    body: JSON.stringify({
      label,
      check,
      read: now,
      until: now + 3,
      expires,
      last,
    }),
  };
}
const checkState = (d, want = "hold") =>
  assert.deepEqual(run(typeof d === "string" ? d : JSON.stringify(d)), {
    state: want,
  });
test("observation lifetime is not the end of the offer", () => {
  checkState(sample(), "later");
  checkState(sample(now + 62), "now");
  checkState(sample(now + 63), "later");
  checkState(sample(now + 63, true), "now");
  checkState({ ...sample(now + 63, true), limited: false }, "later");
  checkState({ ...sample(now + 62, true), early: false }, "later");
  checkState({ ...sample(null, false), at: now, early: false }, "now");
});
test("fail closed for unknown or expired signals", () => {
  const s = sample(now + 4, true);
  for (const patch of [
    { now: now + 3 },
    { at: now - 1 },
    { at: now + 86401 },
    { lead: 0 },
    { lead: 3601 },
    { early: 1 },
    { limited: null },
    { format: "HTML" },
    { label: "LAB-OTHER" },
    { check: "a".repeat(33) },
    { url: "" },
    { body: "" },
  ])
    checkState({ ...s, ...patch });
  for (const patch of [
    { last: 1 },
    { expires: now },
    { expires: "" },
    { until: now + 11 },
    { read: now + 1 },
    { code: "TEST" },
  ])
    checkState({
      ...s,
      body: JSON.stringify({ ...JSON.parse(s.body), ...patch }),
    });
});
test("reject duplicate keys, malformed UTF-8 and noninteger representations", () => {
  const s = sample();
  checkState(JSON.stringify(s).replace('"now":', '"now":7,"now":'));
  checkState({
    ...s,
    body: s.body.replace('"last":', '"la\\u0073t":false,"last":'),
  });
  checkState(JSON.stringify(s).replace('"lead":2', '"lead":2.0'));
  checkState(JSON.stringify(s).replace('"lead":2', '"lead":2e0'));
  assert.equal(run(Buffer.from([255])).state, "hold");
  checkState(JSON.stringify(s) + " ".repeat(8192));
});
test("a new observation is required after the first expires", () => {
  const input = sample(now + 500, true);
  checkState(input, "now");
  checkState({ ...input, now: now + 4 });
  const row = JSON.parse(input.body);
  const updated = {
    ...row,
    read: now + 4,
    until: now + 7,
    last: false,
    check: "f".repeat(32),
  };
  checkState({ ...input, now: now + 4, body: JSON.stringify(updated) });
  checkState(
    {
      ...input,
      now: now + 4,
      body: JSON.stringify(updated),
      check: updated.check,
    },
    "later",
  );
});
test("HTML is limited to one approved canonical span", () => {
  const item = sample();
  const body =
    '<span data-label="' +
    label +
    '" data-check="' +
    check +
    '" data-read="1800000000" data-until="1800000010" data-expires="none" data-last="yes">offer</span>';
  const d = { ...item, format: "html", body };
  checkState(d, "now");
  for (const variant of [
    body + body,
    body + "\n",
    body.replace("offer", "Offer"),
    body.replace("yes", "YES"),
    body.replace("data-read", "data-readx"),
  ])
    checkState({ ...d, body: variant });
});
