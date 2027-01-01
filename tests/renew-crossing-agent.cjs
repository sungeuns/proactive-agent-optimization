"use strict";
const fs = require("node:fs"),
  path = require("node:path"),
  assert = require("node:assert/strict");
const flat = fs.existsSync(
  path.join(__dirname, "offerwatch_renew_crossing.js"),
);
const tool = (n) =>
  require(
    path.join(
      __dirname,
      flat ? "." : "../tools",
      "offerwatch_renew_" + n + ".js",
    ),
  );
const sample = (n) =>
  fs.readFileSync(
    path.join(__dirname, flat ? "." : "../examples/renew-crossing", n + ".csv"),
    "utf8",
  );
const { publish } = tool("crossing_publish"),
  codec = tool("crossing"),
  { attach } = tool("crossing_check"),
  { run } = tool("finishline");
const t = 1800000000000;
const scope = {
  shop: "Lab",
  zone: "04524",
  revision: 3,
  issued: t,
  until: t + 25000,
  now: t + 200,
};
const body = publish(sample("prices"), sample("receipts"), scope);
const view = { shop: "Lab", zone: "04524", html: false };
let time = t + 200;
const now = () => time;
const base = { publicTerms: true, allowed: () => true, now };
const row = {
  shop: "Lab",
  zone: "04524",
  revision: 3,
  sku: "OW-A",
  total: 100000,
  until: t + 1750,
};
const q = { shop: "Lab", zone: "04524", revision: 3, sku: "OW-A", quantity: 1 };
const table = JSON.parse(body);
const html =
  "<table>" +
  table
    .map((a) => "<tr>" + a.map((x) => "<td>" + x + "</td>").join("") + "</tr>")
    .join("") +
  "</table>";
assert.equal(codec.parse(html, true, view, time).csv, sample("prices"));
for (const s of [
  html + " ",
  html.replace("OW-A", "<img>"),
  html.replace("100000", "0100000"),
  html.replace("Lab", "Other"),
])
  assert.throws(() => codec.parse(s, true, view, time));
for (const f of [
  (r) => r.pop(),
  (r) => r.splice(1, 6),
  (r) => r.push(r.at(-1)),
  (r) => (r[1][1] = "ow-a"),
  (r) => (r[0][3] = 4),
  (r) => r[0][5]++,
  (r) => r[4][3]++,
  (r) => (r[7][4] = t + 201),
  (r) => (r[7][4] = t - 1),
  (r) => (r[9][3] = 2),
  (r) => (r[8][2] = 301),
]) {
  const d = JSON.parse(body);
  f(d);
  assert.throws(() => attach(JSON.stringify(d), view, base));
}
for (const publicTerms of [1, "true", false, null, undefined])
  assert.throws(() => attach(body, view, { ...base, publicTerms }));
const gate = attach(body, view, base);
assert(gate.allowed(row));
for (const delta of [
  { shop: "Store" },
  { zone: "00000" },
  { revision: 2 },
  { until: t },
  { until: t + 25001 },
  { sku: "OW-Z" },
])
  assert(!gate.allowed({ ...row, ...delta }));
const restored = { ...base, previous: gate.stamp, previousBody: body };
assert(attach(body, view, restored).allowed(row));
assert.throws(() =>
  attach(body.replace(",201,100000,", ",201,100001,"), view, restored),
);
assert.throws(() => attach(body, view, { ...base, previous: gate.stamp }));
assert.throws(() =>
  attach(body, view, {
    ...restored,
    previous: JSON.stringify([...table[0].slice(0, 3), 4, t + 100, t + 25000]),
  }),
);
async function check() {
  for (const delta of [
    { quantity: 2 },
    { zone: "00000" },
    { revision: 1 },
    { sku: "OW-X" },
  ])
    await assert.rejects(gate.cart({ ...q, ...delta }, t + 750));
  await assert.rejects(gate.cart(q, t + 200));
  gate.invalidate(3);
  assert(gate.allowed(row));
  gate.invalidate(4);
  assert(!gate.allowed(row));
  for (const action of [
    "invalidate",
    "revoke",
    "close",
    "clock",
    "timeout",
    "false",
    "error",
    "ok",
  ]) {
    time = t + 200;
    let calls = 0;
    const a = attach(body, view, {
      ...base,
      recheck: async (key, deadline) => {
        calls++;
        assert.deepEqual(key, { shop: "Lab", zone: "04524", revision: 3 });
        assert.equal(deadline, t + 750);
        await Promise.resolve();
        if (action === "invalidate") a.invalidate(4);
        if (action === "revoke") a.revoke("OW-A");
        if (action === "close") a.close();
        if (action === "clock") time--;
        if (action === "timeout") time = t + 750;
        if (action === "error") throw Error("lookup");
        return action !== "false";
      },
    });
    const drawn = [];
    await run(
      {
        ...view,
        checks: {
          status: "check",
          items: ["OW-A", "OW-B", "OW-C"].map((sku) => ({ ...row, sku })),
        },
      },
      {
        now,
        cart: a.cart,
        allowed: a.allowed,
        show: (x) => {
          drawn.push(x.sku);
          return true;
        },
      },
    );
    assert.equal(calls, 1);
    assert.deepEqual(drawn, action === "ok" ? ["OW-A"] : []);
  }
  time = t + 25000;
  assert.throws(() => attach(body, view, base));
  console.log(
    "Public terms, expiry, recheck, invalidation and withdrawal verified",
  );
}
check().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
