"use strict";
const assert = require("node:assert/strict"),
  path = require("node:path"),
  fs = require("node:fs");
const sha = (x) =>
  require("node:crypto").createHash("sha256").update(x).digest("hex");
const packed = path.basename(__filename) === "check.cjs";
const api = require(
  path.join(__dirname, packed ? "" : "../tools", "offerwatch_renew_twins.js"),
);
const key = (j, t) =>
  sha(
    [
      "OW-" + "AB"[j],
      "KR",
      "04524",
      "guest",
      "1",
      "KRW",
      t.minimum,
      t.paid,
    ].join("|"),
  ).slice(0, 24);
const examples = JSON.parse(
  fs.readFileSync(
    path.join(
      __dirname,
      packed ? "측정.json" : "../results/measured/catch-renew-twins.json",
    ),
    "utf8",
  ),
);
const registration = [
  { unit: 100000, shipping: 0 },
  { unit: 101000, shipping: 0 },
];
let paths = 0;
for (const event of examples.episodes) {
  const d = Number(event.run === "repeat");
  const flip = (x) => (d ? [x[1], x[0]] : x);
  const saved = flip(
    event.initial.map(([minimum, paid]) => ({ minimum, paid })),
  );
  const open = flip(registration),
    units = flip(event.units);
  const terms =
    event.case === "changed"
      ? [{ minimum: 100000, paid: 5000 }, saved[1]]
      : saved;
  for (const r of event.paths) {
    const fmt = r.format,
      policy = r.policy;
    let out;
    if (["one", "rules"].includes(policy)) {
      const files = saved.map((t, j) =>
        policy === "one" && d !== j ? null : api.document(t, fmt),
      );
      assert.equal(
        r.tableBytes,
        files.reduce((n, x) => n + (x ? Buffer.byteLength(x) : 0), 0),
      );
      out = api.reuse(
        open,
        units,
        files,
        terms.map((t, j) => files[j] && key(j, t)),
        fmt,
        policy,
        sha,
      );
    } else out = api.choose(open, units, terms, policy);
    assert.equal(out.goal, 100000);
    assert.equal(r.chosen, "AB"[Number(out.pick !== d)]);
    assert.equal(out.projected[out.pick], r.estimate);
    assert.equal(flip(event.totals)[out.pick], r.total);
    paths++;
  }
}
assert.equal(paths, 560);
let count = 0,
  dearer = 0;
for (const t of [
  { minimum: 100000, paid: 0 },
  { minimum: 1, paid: 999 },
  { minimum: 98000, paid: 4000 },
  { minimum: 100000, paid: 5000 },
]) {
  for (const fmt of ["html", "json"]) {
    const file = api.document(t, fmt);
    assert.deepEqual(api.read(file, fmt), t);
    for (const bad of [
      file + " ",
      file.replace("04524", "63122"),
      file.replace("KR", "US"),
      "",
      file + file,
    ]) {
      assert.throws(() => api.read(bad, fmt));
    }
    if (fmt === "json") {
      const altered = JSON.parse(file);
      altered.shippingConditions[0].orderValue.maxValue = t.minimum;
      assert.throws(() => api.read(JSON.stringify(altered), fmt));
    }
  }
}
for (const d of [0, 1]) {
  const open = d ? [...registration].reverse() : registration;
  const tariffs = [];
  for (const minimum of [97000, 99000, 100000])
    for (const paid of [0, 1, 3000, 5000]) tariffs.push({ minimum, paid });
  const amounts = [
    94000, 95000, 96999, 97000, 98000, 98999, 99000, 99999, 100000, 100001,
  ];
  for (const a of tariffs)
    for (const b of tariffs)
      for (const m of amounts)
        for (const n of amounts) {
          const units = [m, n],
            terms = [a, b];
          const totals = units.map(
            (u, j) => u + (u < terms[j].minimum ? terms[j].paid : 0),
          );
          const best = Math.min(...totals);
          const one = api.choose(open, units, terms, "one");
          assert.equal(one.projected[1 - d], null);
          assert.equal(totals[one.pick] < 100000, best < 100000);
          if (best < 100000 && totals[one.pick] > best) dearer++;
          const full = api.choose(open, units, terms, "rules");
          assert.deepEqual(full.projected, totals);
          assert.equal(totals[full.pick], best);
          assert.equal(full.pick, totals[d] === best ? d : 1 - d);
          count++;
        }
}
assert(dearer > 0);
for (const wrong of ["0", null, -1, 1.5, NaN, Infinity, 1e9 + 1, false]) {
  assert.throws(() => api.document({ minimum: 100000, paid: wrong }, "json"));
  assert.throws(() =>
    api.decide(registration, [wrong, 97000], [null, null], "unit"),
  );
}
const t = { minimum: 100000, paid: 4000 };
for (const fmt of ["html", "json"]) {
  const files = [api.document(t, fmt), api.document(t, fmt)];
  const result = api.reuse(
    registration,
    [96000, 95000],
    files,
    [key(1, t), key(0, t)],
    fmt,
    "rules",
    sha,
  );
  assert.deepEqual(result.projected, [null, null]);
}
console.log({ paths, count, dearer });
