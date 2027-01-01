"use strict";
const { test } = require("node:test");
const assert = require("node:assert/strict");
const { resume } = require("../examples/lantern/resume.cjs");
const { allowed, plan, decide } = require("../tools/lantern_binding.cjs");
const { tool, descriptions } = require("../examples/lantern/contract.json");
const now = 1800000000,
  watch = "2".repeat(32),
  check = "a".repeat(32);
const merchant = "https://offerwatch.invalid",
  label = "LAB-LIGHTS";
const grant = {
  watch,
  merchant,
  label,
  purpose: "both",
  approved: true,
  start: now,
  end: now + 120,
  at: now + 60,
  early: true,
  lead: 2,
};
const listed = { ...tool, description: descriptions.ko };
const session = {
  watch,
  merchant,
  active: true,
  trusted: true,
  tools: [listed],
};
function reply(patch = {}) {
  const obs = {
    label,
    check,
    read: now,
    until: now + 10,
    expires: null,
    last: true,
    ...patch,
  };
  return {
    isError: false,
    structuredContent: obs,
    content: [{ type: "text", text: JSON.stringify(obs) }],
  };
}
function blocked(g, s, clock = now, token = check) {
  assert.equal(plan(g, s, token, clock), null);
  assert.deepEqual(decide(g, s, token, reply(), clock), { state: "hold" });
}
test("only the reviewed tool and per-read token are sent across stdio", () => {
  const other = { ...listed, name: "get_list_price" };
  for (const description of Object.values(descriptions)) {
    const item = { ...listed, description };
    for (const tools of [
      [item, other],
      [other, item],
    ]) {
      const live = { ...session, tools };
      assert.equal(allowed(grant, live, now), true);
      assert.deepEqual(plan(grant, live, check, now), {
        name: "get_coupon_timing",
        arguments: { check },
      });
    }
  }
  for (const token of [watch, 1, "", check + "0", check.toUpperCase()])
    blocked(grant, session, now, token);
});
test("tool omission, duplicates, unrelated tools and contract changes block the read", () => {
  const changed = [
    { name: "other" },
    { description: "read" },
    { annotations: { readOnlyHint: true } },
    { inputSchema: { ...tool.inputSchema, additionalProperties: true } },
    { outputSchema: { ...tool.outputSchema, required: [] } },
    { url: merchant },
  ];
  for (const tools of [
    null,
    [],
    [null],
    [listed, listed],
    Array(101).fill(listed),
    ...changed.map((patch) => [{ ...listed, ...patch }]),
  ])
    blocked(grant, { ...session, tools });
});
test("recommendations and unconfirmed or personal scopes cannot authorize the public read", () => {
  for (const patch of [
    { approved: false },
    { approved: 1 },
    { purpose: "unsure" },
    { purpose: "personal" },
    { purpose: null },
    { label: "LAB-OTHER" },
    { merchant: "https://other.invalid" },
    { early: 1 },
    { lead: 0 },
    { lead: 3601 },
    { at: now - 1 },
    { at: grant.end },
    { start: now + 1, at: now + 2 },
    { end: now + 86401 },
    { recommendation: listed.name },
  ])
    blocked({ ...grant, ...patch }, session);
  blocked(null, session);
  blocked(grant, null);
  blocked(grant, session, grant.end);
  blocked(grant, session, now - 1);
  assert.equal(allowed(grant, session, grant.end - 1), true);
});
test("check again after the read if the live session changed", () => {
  assert.ok(plan(grant, session, check, now));
  for (const patch of [
    { watch: check },
    { active: false },
    { active: 1 },
    { trusted: false },
    { trusted: 1 },
    { merchant: merchant + "/" },
    { tools: [] },
    { extra: "unexpected" },
  ])
    blocked(grant, { ...session, ...patch }, now + 1);
  const short = { ...grant, at: now + 1, end: now + 2 };
  assert.ok(plan(short, session, check, now));
  blocked(short, session, now + 2);
});
test("a public observation can advance only the explicitly selected condition", () => {
  for (const purpose of ["end", "global", "both"]) {
    for (const last of [null, false, true]) {
      for (const expires of [null, now + 62, now + 63]) {
        const advance =
          (purpose !== "end" && last) ||
          (purpose !== "global" && expires === now + 62);
        assert.deepEqual(
          decide(
            { ...grant, purpose },
            session,
            check,
            reply({ last, expires }),
            now,
          ),
          { state: advance ? "now" : "later" },
        );
      }
    }
  }
});
test("a new observation is needed once the due time or approval begins", () => {
  const scheduled = { ...grant, early: false, at: now + 2 };
  blocked(scheduled, session, now + 1);
  assert.ok(plan(scheduled, session, check, now + 2));
  assert.deepEqual(decide(scheduled, session, check, reply(), now + 2), {
    state: "hold",
  });
  const future = { ...grant, start: now + 1 };
  assert.deepEqual(decide(future, session, check, reply(), now + 2), {
    state: "hold",
  });
  for (const t of [now + 2, now + 3])
    assert.deepEqual(
      decide(scheduled, session, check, reply({ read: t, last: false }), t),
      { state: "now" },
    );
});
test("discard stale, unrelated, future, out-of-range or malformed observations", () => {
  for (const patch of [
    { check: watch },
    { read: now + 1 },
    { until: now + 11 },
    { expires: now },
    { last: "yes" },
    { label: "OTHER" },
    { budget: 0 },
  ])
    assert.deepEqual(decide(grant, session, check, reply(patch), now), {
      state: "hold",
    });
  assert.deepEqual(decide(grant, session, check, reply(), now + 9), {
    state: "now",
  });
  assert.deepEqual(decide(grant, session, check, reply(), now + 10), {
    state: "hold",
  });
});
test("reject mismatches between the two MCP representations and nonstandard envelopes", () => {
  const value = reply(),
    [part] = value.content;
  for (const patch of [
    { isError: true },
    { isError: 0 },
    { structuredContent: null },
    { foo: true },
    { structuredContent: reply({ last: false }).structuredContent },
    { content: [part, part] },
    { content: { 0: part, length: 1 } },
    { content: [] },
    { content: [{ ...part, type: "image" }] },
    { content: [{ ...part, extra: true }] },
    { content: [{ ...part, text: part.text + " ".repeat(2048) }] },
    {
      content: [
        { ...part, text: part.text.replace('"last":', '"last":false,"last":') },
      ],
    },
  ])
    assert.deepEqual(
      decide(grant, session, check, { ...value, ...patch }, now),
      { state: "hold" },
    );
});
test("offline restore reads the synthetic Korean merchant once without exposing identifiers", async () => {
  assert.deepEqual(await resume(), {
    publicReads: 1,
    nextCheck: {
      end: "later",
      global: "now",
      unsure: "no_request",
      revoked: "no_request",
      otherStore: "no_request",
    },
  });
});
