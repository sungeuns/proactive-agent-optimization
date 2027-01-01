"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const { groups } = require("../tools/stow.cjs");
const { prepare, correlate } = require("../tools/stow_lookup.cjs");
const sample = require("../examples/stow/variants.json");
const selected = groups(
  sample.links.map(({ sku }, i) => ({ sku, approved: i !== 3, anchor: 10001 + i, cap: 10000 })),
  16,
);
const ids = sample.links.slice(0, 3).map((x) => x.variant);
const row = (id, match = "exact", variant = id) => ({ id: variant, inputs: [{ id, match }] });
test("Only approved mapped variant IDs are included; honor smaller merchant limits", () => {
  for (let size = 1; size <= 16; size++) {
    const draft = prepare(selected, sample, "lab", size);
    assert.deepEqual(
      draft.flatMap((x) => x.ids),
      ids,
    );
    assert(draft.every((x) => Object.keys(x).join() === "ids" && x.ids.length <= size));
  }
  assert.deepEqual(prepare([["X00"], ["X01", "X02"]], sample, "lab", 8), [
    { ids: [ids[0]] },
    { ids: ids.slice(1) },
  ]);
  assert.deepEqual(prepare([], sample, "lab", 10), []);
});
test("Conflicting mappings or unknown identities cannot trigger partial drafts", () => {
  for (const bad of ["elsewhere", "", null]) assert.throws(() => prepare(selected, sample, bad, 5));
  for (const bad of [0, -1, NaN, {}, 1.5])
    assert.throws(() => prepare(selected, sample, "lab", bad));
  for (const bad of [[], ["X00", "X00"], ["X00", "X99"], [null]])
    assert.throws(() => prepare([bad], sample, "lab", 10));
  for (const link of [
    { sku: "new", variant: ids[0] },
    { sku: "X00", variant: "other" },
    { sku: "new", variant: "" },
  ])
    assert.throws(() =>
      prepare(selected, { issuer: "lab", links: [...sample.links, link] }, "lab", 10),
    );
});
test("Outcome independent of order, omitted, featured, ambiguous or multiple matches held", () => {
  for (const a of ids)
    for (const b of ids)
      for (const c of ids) {
        const response = [c, b, a].map((v) => ({ variants: [row(v)] }));
        const expected = ids.filter((v) => [a, b, c].filter((s) => s === v).length === 1);
        assert.deepEqual(correlate({ ids }, response), {
          matched: expected,
          unresolved: ids.filter((x) => !expected.includes(x)),
        });
      }
  const base = ids.map((id) => row(id));
  for (const bad of [
    row(ids[0], "featured"),
    row(ids[0], "exact", "alien"),
    { id: ids[0], inputs: [{ id: ids[0] }] },
    { id: ids[0] },
  ])
    assert.deepEqual(correlate({ ids }, [{ variants: [bad, ...base.slice(1)] }]), {
      matched: ids.slice(1),
      unresolved: [ids[0]],
    });
  assert.deepEqual(correlate({ ids }, []), { matched: [], unresolved: ids });
  assert.deepEqual(
    correlate({ ids }, [{ variants: [...base, row(ids[1], "featured", "other")] }]).unresolved,
    [ids[1]],
  );
  assert.throws(() => correlate({ ids: Array(1) }, []));
  assert.throws(() => correlate({ ids }, [{}]));
  assert.throws(() => correlate({ ids: [...ids, ids[1]] }, []));
});
