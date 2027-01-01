"use strict";
const path = require("node:path"),
  fs = require("node:fs"),
  assert = require("node:assert/strict");
const flat = fs.existsSync(path.join(__dirname, "offerwatch_renew_honour.js"));
const tool = (s) =>
  require(
    path.join(
      __dirname,
      flat ? "." : "../tools",
      "offerwatch_renew_honour" + s + ".js",
    ),
  );
const trial = require(
  flat ? "./offer.cjs" : "../examples/renew-honour/offer.cjs",
).exercise();
assert.deepEqual(
  trial.results.map((r) => r.fits),
  [true, true, false, false],
);
assert(trial.results.every((r) => r.candidate && !r.withdrawn));
const { open } = tool(""),
  pulse = tool("_window"),
  { fields, audit } = tool("_compare");
let time = 3400,
  consent = true;
const item = {
  zone: "04524",
  shop: "Lab",
  sku: "OA",
  revision: 3,
  quantity: 1,
};
const permit = ["C", "OA", 1, 96000, 4000, 1000, 2000, 7000];
const rows = [
  ["OfferWatch1", "Lab", "04524", 3, 2000, 7000],
  ["P", "OA", 3, 2000, 96000, 4000, 1, 7000],
  ["Q", "OA", 201, 100000, 2100],
  permit,
];
const text = JSON.stringify(rows);
const html =
  "<table>" +
  rows
    .map((r) => "<tr>" + r.map((x) => "<td>" + x + "</td>").join("") + "</tr>")
    .join("") +
  "</table>";
const approval = { ...item, terms: permit };
const host = {
  now: () => time,
  allowed: () => consent,
  publicTerms: true,
  approval,
};
const start = (h = host) => open(text, false, item, h);
const bill = {
  ...item,
  route: "cap",
  currency: "KRW",
  status: 201,
  total: 100000,
  checked: 3400,
};
assert.equal(start().csv, open(html, true, item, host).csv);
for (const wrong of [
  html + " ",
  html.replace("1000</td>", "01000</td>"),
  html.replace("<td>C", "<td>X"),
  html.replace("Lab", "<img>"),
])
  assert.throws(() => open(wrong, true, item, host));
for (const delta of [
  { sku: "B" },
  { quantity: 2 },
  { zone: "63122" },
  { revision: 4 },
  { shop: "Else" },
  { terms: [] },
]) {
  assert.throws(() => start({ ...host, approval: { ...approval, ...delta } }));
}
for (const k of [undefined, null, 0, false, "true"])
  assert.throws(() => start({ ...host, publicTerms: k }));
for (const delta of [
  { route: "base" },
  { zone: "63122" },
  { revision: 2 },
  { sku: "OB" },
  { quantity: 2 },
  { currency: "USD" },
  { checked: 3500 },
  { checked: 1000 },
  { status: 400 },
  { total: 100001 },
  { total: -1 },
]) {
  const g = start();
  assert.equal(g.check({ ...bill, ...delta }), false);
  assert(!g.check(bill));
}
const t = start();
assert(t.allowed());
time--;
assert(!t.allowed());
time = 3400;
assert(!t.allowed());
const c = start();
consent = false;
assert(!c.allowed());
consent = true;
assert(!c.allowed());
const end = start();
time = 7000;
assert(!end.check(bill));
assert.throws(() => start());
for (const period of [125, 200]) {
  for (let gap = 1; gap <= 300; gap++) {
    time = 3000;
    const w = pulse.create({
      key: 2999,
      now: () => time,
      period,
      uncertainty: 5,
    });
    assert(!w.visible());
    assert(w.update([2999, 3000, "ok"]));
    time += gap;
    assert.equal(w.visible(), gap + 5 < period);
    if (gap + 5 >= period) assert(!w.update([2999, time, "ok"]));
    w.stop();
    assert(!w.visible());
  }
  for (const event of [
    [3000, 3100, "ok"],
    [2999, 3000, "ok"],
    [2999, 3500, "ok"],
    [2999, 3100, "before"],
    [2999, 3100, "after"],
    null,
  ]) {
    time = 3000;
    const w = pulse.create({
      key: 2999,
      now: () => time,
      period,
      uncertainty: 0,
    });
    assert(w.update([2999, 3000, "ok"]));
    time = 3100;
    assert(!w.update(event));
    assert(!w.visible());
  }
}
const row =
  "r1,trial,OA,04524,96000,4000,1000,0,5000,OA,04524,1,3000,1,97000,4000,0,100000";
const pair =
  fields +
  "\n" +
  row +
  "\n" +
  row.replace("trial", "base").replace("100000", "101000") +
  "\n";
assert.equal(audit(pair).rows[0].within, 1);
assert.equal(audit(pair).rows[1].within, 0);
for (const value of [
  pair.replace("trial", "base"),
  pair.replace("04524", "00001"),
  pair.replace("r1", "r2"),
  pair.replace("100000", "0"),
  pair.replace("100000", "102000"),
  pair.replace("OA", "oA"),
  pair + "\n",
  pair.replace("r1", "=r"),
  pair.replace("trial", ""),
  pair.replace("100000", "1e5"),
  pair.replace("5000", "0"),
  pair.replace("cart_total", "user"),
  pair.replace("3000", "5000"),
])
  assert.throws(() => audit(value));
if (flat)
  assert.equal(
    audit(fs.readFileSync(path.join(__dirname, "carts.csv"), "utf8")).pairs,
    28,
  );
console.log(
  "Quote and cart guard, 600 expiry boundaries, matched merchant comparisons passed",
);
