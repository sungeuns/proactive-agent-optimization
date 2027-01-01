"use strict";
// Runnable from this repository or the flat offline example package.
const assert = require("node:assert/strict");
const { existsSync, readFileSync } = require("node:fs");
const { join } = require("node:path");

const converter = "offerwatch_renew_crossing_publish.js";
const flat = existsSync(join(__dirname, converter));
const tool = (name) => join(__dirname, flat ? "." : "../tools", name);
const sample = (name) =>
  readFileSync(
    join(__dirname, flat ? "." : "../examples/renew-crossing", name),
    "utf8",
  );
const { publish, convert } = require(tool(converter));
const codec = require(tool("offerwatch_renew_crossing.js"));
const checker = require(tool("offerwatch_renew_crossing_check.js"));
const agent = require(tool("offerwatch_renew_finishline.js"));

const p = sample("prices.csv"),
  q = sample("receipts.csv");
const scope = {
  shop: "Lab",
  zone: "04524",
  revision: 3,
  issued: 1800000000000,
  until: 1800000025000,
  now: 1800000000200,
};
const text = publish(p, q, scope);
const parsed = codec.parse(text, false, scope, scope.now);
assert.equal(parsed.csv, p);
assert.deepEqual(parsed.head, [
  "OfferWatch1",
  "Lab",
  "04524",
  3,
  scope.issued,
  scope.until,
]);
assert.equal(parsed.prices.size, 3);
assert.deepEqual(JSON.parse(text).slice(-3), [
  ["Q", "OW-A", 201, 100000, 1800000000100],
  ["Q", "OW-B", 201, 100001, 1800000000110],
  ["Q", "OW-C", 400, 0, 1800000000120],
]);

let rejections = 0;
function reject(a, b, s = scope) {
  assert.throws(() => publish(a, b, s), /^Error: hold$/);
  rejections++;
}
for (const [original, other] of [
  ["shop,sku", "shop,user_id,sku"],
  ["Lab", "Other"],
  ["04524", "63122"],
  ["OW-A", "a@b.test"],
  ["OW-A", "ow-a"],
  [",2,179", ",1,179"],
  ["1799999999000", "1799999969999"],
  ["1800000000000", "1800000000001"],
  [",96001,", ",096001,"],
  [",4000,", ",4e3,"],
  [",4000,", ",-0,"],
  [",4000,", ",9007199254740992,"],
  [",4000,", ",=1+1,"],
  [",4000,1,", ",4000,2,"],
  ["1800000030000", "1800000024999"],
  ["\n", "\r\n"],
]) {
  assert(p.includes(original));
  reject(p.replace(original, other), q);
}
for (const [original, other] of [
  ["checked_ms", "member_id"],
  ["Lab", "Other"],
  ["04524", "63122"],
  ["OW-A", "OW-X"],
  ["OW-B", "OW-A"],
  [",3,1,", ",2,1,"],
  [",3,1,", ",3,2,"],
  ["KRW", "USD"],
  ["public", "private"],
  ["public", "personal"],
  ["public", "PUBLIC"],
  ["public", "public,secret"],
  ["201,100000", "201,0"],
  ["400,0", "400,100000"],
  ["201,100000", "200,100000"],
  ["1800000000100", "1799999999999"],
  ["1800000000100", "1800000000201"],
]) {
  assert(q.includes(original));
  reject(p, q.replace(original, other));
}
reject(p, q.split("\n").slice(0, 3).join("\n") + "\n");
reject(p, q.split("\n")[0] + "\n");
reject(p.split("\n").slice(0, 4).join("\n") + "\n", q);
reject(p.slice(0, -1), q);
reject(p, q + "\n");
reject(p, q, { ...scope, now: scope.until });
reject(p, q, { ...scope, until: scope.until + 1 });
reject(p, q, { ...scope, budget: 1 });
reject(p, q, { ...scope, issued: String(scope.issued) });
reject(p, q, { ...scope, zone: 4524 });

function many(n) {
  return [p, q].map((csv) => {
    const [head, ...lines] = csv.trimEnd().split("\n");
    const a = lines.filter((x) => x.includes("OW-A"));
    return [
      head,
      ...Array.from({ length: n }, (_, i) =>
        a.map((x) => x.replace("OW-A", "X" + i)),
      ).flat(),
      "",
    ].join("\n");
  });
}
const max = publish(...many(128), scope);
assert.equal(codec.parse(max, false, scope, scope.now).bills.size, 128);
reject(...many(129));

async function integration() {
  const args = Object.values(scope).map(String);
  assert.equal(
    await convert(args, [
      Buffer.from(p),
      Buffer.from(q.slice(0, 2)),
      Buffer.from(q.slice(2)),
    ]),
    text,
  );
  for (const input of [
    q + p,
    p + q + q,
    p + q.replace("public", "secret"),
    p + q + "X".repeat(262144),
  ]) {
    await assert.rejects(convert(args, [Buffer.from(input)]), /^Error: hold$/);
  }
  await assert.rejects(
    convert([...args, "extra"], [Buffer.from(p + q)]),
    /^Error: hold$/,
  );
  const now = () => scope.now;
  const { shop, zone, revision, until } = scope;
  const view = checker.attach(
    text,
    { shop, zone, html: false },
    { now, publicTerms: true, allowed: () => true },
  );
  const drawn = [];
  const decisions = await agent.run(
    {
      shop,
      zone,
      checks: {
        status: "check",
        items: ["OW-A", "OW-B", "OW-C"].map((sku) => ({
          sku,
          revision,
          total: 100000,
          until,
        })),
      },
    },
    {
      now,
      cart: view.cart,
      allowed: view.allowed,
      show: (r) => {
        drawn.push(r.sku);
        return true;
      },
    },
  );
  assert.deepEqual(decisions, [
    ["OW-A", "drawn"],
    ["OW-B", "hold"],
    ["OW-C", "hold"],
  ]);
  assert.deepEqual(drawn, ["OW-A"]);
  console.log(
    "Publisher OK,",
    rejections,
    "rejected module inputs, 6 input stream checks, 3 local decisions",
  );
}
integration().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
