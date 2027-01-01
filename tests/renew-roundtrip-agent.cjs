"use strict";
const fs = require("node:fs"),
  path = require("node:path"),
  assert = require("node:assert/strict");
const local = fs.existsSync(path.join(__dirname, "data.json"));
const where = (name) => path.join(__dirname, local ? "" : "../tools", name);
const core = require(where("offerwatch_renew_roundtrip.js"));
const { audit, conditions, observations } = require(
  where("offerwatch_renew_roundtrip_audit.js"),
);
const read = (file) => fs.readFileSync(path.join(__dirname, file), "utf8");
const data = JSON.parse(
  local
    ? read("data.json")
    : read("../docs/renew-roundtrip.ko.html").match(/const data = (.+);/)[1],
);
if (local) {
  assert.equal(read("events.csv"), data.shop);
  assert.equal(read("receipts.csv"), data.observations);
}
const totals = [0, 0, 0, 0];
let checks = 0,
  hits = 0;
for (const [i, [policy, format]] of data.lanes.entries()) {
  let state;
  for (const e of data.events) {
    if (e.rev % 2) state = core.begin(policy);
    const input = data.native[e.offer],
      r = e.reports[i];
    const doc = {
      sku: "Mug",
      zone: "63122",
      currency: "KRW",
      rev: e.rev,
      shipping: input.shipping,
      until: e.start + data.due,
      format,
      raw: input[format],
    };
    if (policy === "public") doc.previous = e.public;
    if (policy === "cart") doc.previous = e.previous || null;
    assert.equal(core.listing(doc).total, e.offer);
    const d = core.review(state, doc, r.loaded, e.allowed);
    state = d.state;
    assert.equal(core.review(state, doc, r.loaded, e.allowed).status, "repeat");
    assert.equal(!!d.request, !!r.bill);
    let status = d.status;
    if (d.request) {
      checks++;
      status = core.accept(
        d.request,
        r.bill,
        r.received,
        e.allowed && !e.revoked,
      );
      if (status === "candidate") {
        status = "sent";
        assert.equal(
          core.accept(d.request, r.bill, doc.until - 1250, true),
          "late",
        );
        assert.equal(core.accept(d.request, r.bill, r.received, false), "off");
        for (const key of [
          "rev",
          "currency",
          "sku",
          "unit",
          "zone",
          "shipping",
          "total",
          "quantity",
          "at",
          "status",
          "available",
        ]) {
          assert.equal(
            core.accept(
              d.request,
              { ...r.bill, [key]: null },
              r.received,
              true,
            ),
            "reject",
          );
        }
      }
    }
    assert.equal(status, r.status);
    assert.equal(status === "sent", r.first !== null);
    assert.equal(r.wrong + r.stale + r.unknown, 0);
    if (status === "sent") {
      hits++;
      assert(
        r.span >= 1000 && r.last < data.due && r.first >= r.received - e.start,
      );
      if (e.rev <= 8 && (e.kind === "front") === !!(e.rev % 2))
        totals[Math.floor(i / 2)]++;
    }
    if (e.rev <= 8 && e.rev % 2 === 0) assert.equal(state.paid, 1);
  }
}
assert.deepEqual([checks, hits, ...totals], [72, 54, 4, 4, 8, 8]);
assert.throws(() => core.unit(data.native[99000].html.repeat(2), "html"));
assert.throws(() =>
  core.unit(data.native[99000].json.replace("InStock", "OutOfStock"), "json"),
);
const result = audit(data.shop, data.observations, 100000);
assert.deepEqual(result.totals, {
  events: 8,
  eligible: 4,
  both: 2,
  onlyA: 0,
  onlyB: 2,
  neither: 0,
  unknown: 0,
  controls: 4,
});
assert.equal(result.byArm.A.unwanted, 2);
assert.equal(result.byArm.B.unwanted, 0);
assert.equal(audit(data.shop, "", 100000).totals.unknown, 4);
const one = conditions + "\na,100001,99000,99000,1,2600",
  entry = "a,A,shown,99000,1599,2599";
const examine = (row, event = one) =>
  audit(event, observations + "\n" + row, 100000).byArm.A;
assert.equal(examine(entry).match, 1);
assert.equal(examine(entry.replace("1599", "1600")).match, 0);
assert.equal(examine(entry.replace("2599", "2600")).stale, 1);
assert.equal(examine(entry + "\n" + entry).duplicate, 1);
assert.equal(examine(entry, one.replace(",1,2600", ",0,2600")).revoked, 1);
assert.equal(examine(entry, one.replace("100001", "0")).unwanted, 1);
assert.equal(examine(entry, one.replace("99000,1,", "99001,1,")).wrong, 1);
assert.equal(examine("a,A,blank,,,").unknown, 0);
assert.equal(examine("a,A,unknown,,,").unknown, 1);
for (const row of [
  "a,A,blank,,,1",
  "a,B,shown,0,0,1",
  "a,A,shown,12,2,1",
  "a,A,unknown,,,\n" + entry,
  "b,A,blank,,,",
])
  assert.throws(() => examine(row));
for (const event of [
  one + one.slice(conditions.length),
  one.replace("a,", "=a,"),
  one.replace("100001", "01"),
])
  assert.throws(() => examine(entry, event));
console.log(
  "Verified 176 decisions, 72 checks, 54 screens. Correct windows out of 8:",
  totals,
  "CSV:",
  result.totals,
);
