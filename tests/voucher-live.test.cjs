"use strict";
const test = require("node:test"),
  assert = require("node:assert/strict");
const lab = require("../optional/voucher_live.cjs");
const data = lab.read();
test("all one-won boundaries, real guest cart totals and coupon expirations", () => {
  const { comparisons, success, variants } = lab.references();
  assert.deepEqual([comparisons, success], [56, 30]);
  for (const k of ["small", "raise"]) {
    assert.equal(variants[k].coupon.total, 100000);
    assert.equal(variants[k + "Less"].coupon.total, 100001);
  }
});
test("only explicit threshold timing changes across the two eligible prices", () => {
  const a = data.scenes.current.current,
    b = data.scenes.before.current;
  for (const form of ["Html", "Json"]) {
    for (const key of ["price", "face"])
      assert.equal(lab.encode(a, key + form), lab.encode(b, key + form));
    assert.notEqual(lab.encode(a, "terms" + form), lab.encode(b, "terms" + form));
  }
  for (const { current } of Object.values(data.scenes))
    for (const kind of ["price", "face", "terms"]) {
      const parse = (fmt) => lab.parse(lab.encode(current, kind + fmt), kind + fmt);
      assert.deepEqual(parse("Html"), parse("Json"));
    }
});
test("matched price only, partial and complete offers reach the same displays per format", () => {
  const result = lab.audit(data);
  for (const [key, r] of Object.entries(result.tally)) {
    assert.equal(r.falseDisplays, 0);
    assert.equal(r.opportunities, 4);
    assert.equal(r.received, key.startsWith("price") ? 0 : 4);
    assert.equal(r.pairs, key.startsWith("price") ? 0 : key.startsWith("face") ? 7 : 4);
  }
});
test("reject mismatched guest receipt, swapped frame, short gap, early close or stale coupon", () => {
  for (const change of [
    (x) => (x.screen.second.start = x.screen.first.finish + 499),
    (x) => (x.screen.first.image = x.screen.cleared.image),
    (x) => x.carts.coupon.total--,
    (x) => (x.closeMs = x.paintMs - 1),
    (x) => (x.rejected = "ready"),
    (x) => (x.decision[0].attempt = true),
  ]) {
    const d = structuredClone(data);
    change(d.scenes.small);
    assert.throws(() => lab.audit(d));
  }
});
