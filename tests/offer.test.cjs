"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const {parse, inspect, compare, sample} = require("../docs/offer.js");
const {replay} = require("../docs/replay-core.js");

// Hand-written input keeps the reader tests independent of the proposal writer.
const at = "2028-02-29T09:00:00+09:00";
const until = "2028-02-29T00:01Z";
const context = "https://schema.org";
function product() {
  return {
    "@context":context, "@type":"Product", sku:"A",
    offers:{
      "@type":"Offer", price:"8000.00", priceCurrency:"KRW",
      availability:context+"/InStock", validThrough:until,
      shippingDetails:{
        "@type":"OfferShippingDetails",
        shippingDestination:{"@type":"DefinedRegion", addressCountry:"KR"},
        shippingRate:{"@type":"MonetaryAmount", currency:"KRW", value:2000}
      }
    }
  };
}
function read(edit) {
  const p = product();
  edit(p.offers, p.offers.shippingDetails);
  return inspect([p], "A", at);
}
function job() {
  return {sku:"A", at, ceiling:10000, current:[product()],
    proposed:{price:8000, shipping:2000, stock:true, until},
    checkout:{total:10000, until}};
}

test("strict JSON rejects duplicate decoded names, unsafe numbers and oversized input", () => {
  assert.deepEqual(parse(JSON.stringify(product())), product());
  for (const raw of [
    '{"offers":{"price":1,"\\u0070rice":2}}', '{"price":1,}', '{"price":1e3}',
    '{"price":1.00000000000000001}', '{"price":9007199254740993}',
    "[".repeat(17)+"0"+"]".repeat(17)
  ]) assert.throws(() => parse(raw), {code:"json"}, raw);
  assert.throws(() => parse('"'+"가".repeat(350000)+'"'), {code:"size"});
});

test("exact SKU across blocks, flat arrays and schema.org graph inheritance", () => {
  const p = product(), other = {...product(), sku:"a"};
  const expected = {sku:"A", currency:"KRW", stock:true, total:10000, valid_until:60};
  assert.deepEqual(inspect([other, p], "A", at).quote, expected);
  assert.deepEqual(inspect([[other, p]], "A", at).quote, expected);
  delete p["@context"];
  const graph = {"@context":context+"/", "@graph":[{"@type":"WebSite"}, p]};
  assert.deepEqual(inspect([graph], "A", at).quote, expected);
  assert.throws(() => inspect([p], "A", at), {code:"context"});
  p["@context"] = "https://example.invalid";
  assert.throws(() => inspect([graph], "A", at), {code:"context"});
  assert.throws(() => inspect([other], "A", at), {code:"variant"});
  assert.throws(() => inspect([product(), product()], "A", at), {code:"variant"});
  assert.throws(() => inspect(Array(33).fill(other), "A", at), {code:"count"});
});

test("absent shipping is unknown, explicit free delivery counts as zero", () => {
  const missing = read(o => delete o.shippingDetails);
  assert.deepEqual(missing.issues, ["shipping"]);
  assert.equal(missing.shipping, null);
  assert.equal(missing.quote.total, null);
  const free = product(), o = free.offers, s = o.shippingDetails;
  s.shippingRate.value = "0.00";
  s.shippingDestination = [s.shippingDestination];
  o.shippingDetails = [s];
  free.offers = [o];
  assert.equal(inspect([free], "A", at).quote.total, 8000);
  assert.equal(read(o => o.availability = context+"/OutOfStock").quote.stock, false);
  for (const key of ["price", "priceCurrency", "availability", "validThrough"]) {
    assert.equal(read(o => delete o[key]).quote, "unreadable");
  }
});

test("ambiguous terms cannot silently become unconditional domestic offers", () => {
  const p = product();
  assert.throws(() => inspect([{...p, offers:[p.offers,p.offers]}], "A", at));
  for (const edit of [
    o => o.sku = "B", o => o["@type"] = "AggregateOffer", o => o.priceCurrency = "USD",
    o => o.availability = context+"/PreOrder", o => o.eligibleQuantity = 2,
    o => o.priceSpecification = {price:1}, (o,s) => o.shippingDetails = [s,s],
    (o,s) => s.shippingDestination.addressCountry = "US",
    (o,s) => s.shippingDestination.postalCode = "12345",
    (o,s) => s.shippingRate.currency = "USD", (o,s) => s.doesNotShip = true
  ]) assert.throws(() => read(edit), String(edit));
});

test("positive won price, nonnegative shipping and safe combined amount", () => {
  const max = Number.MAX_SAFE_INTEGER;
  assert.equal(read(o => o.price = String(max-2000)).quote.total, max);
  for (const value of [0, -1, true, 1.5, "1.01", "12,000", "1e3", max, String(max+1)]) {
    assert.throws(() => read(o => o.price = value), {code:"amount"});
  }
  assert.throws(() => read((o,s) => s.shippingRate.value = -1), {code:"amount"});
  assert.throws(() => compare({...job(), ceiling:0}), {code:"amount"});
});

test("calendar validation and exclusive deadlines across offsets", () => {
  for (const value of ["2027-02-29T12:00Z", "2028-02-29T24:00Z", "2028-02-29",
    "2028-02-29T09:00", "2028-02-29T09:00-00:00", "2028-02-29T09:00+14:01"]) {
    assert.throws(() => read(o => o.validThrough = value), {code:"time"});
  }
  const expired = read(o => o.validThrough = "2028-02-28T19:00:00-05:00");
  assert.deepEqual(expired.issues, ["expired"]);
  assert.equal(expired.quote.valid_until, 0);
  const input = job();
  input.proposed.until = at;
  assert.throws(() => compare(input), {code:"proposal"});
  const {row} = compare(job());
  assert.equal(replay([row], 59).after.hit, 1);
  assert.equal(replay([row], 60).details[0].after.reason, "queue");
  const evidence = job();
  evidence.checkout.until = at;
  assert.throws(() => compare(evidence), {code:"ledger"});
  evidence.checkout.until = "2028-03-02T00:00:00Z";
  assert.deepEqual(compare(evidence).row.windows, [{start:0, end:86400, total:10000}]);
});

test("paired samples repair a missing fee and an invalid alert above budget", () => {
  const rows = sample().map((input, i) => compare(input, i+1).row);
  const r = replay(rows);
  assert.deepEqual([r.comparable, r.eligible, r.negative, r.gained, r.invalidFixed], [2,1,1,1,1]);
  assert.deepEqual(r.details.map(d => [d.before.reason, d.after.reason]),
    [["fees","matched"], ["mismatch","high"]]);
  assert.deepEqual(r.failures, []);
});

test("checkout changes grades only, without leaking into the proposal or public readings", () => {
  const input = job();
  input.current[0].name = "private label";
  input.current[0].url = "https://example.invalid/tracking";
  const {row, item} = compare(input);
  assert.doesNotMatch(JSON.stringify(item), /private label|tracking|checkout|ceiling/);
  assert.deepEqual(inspect([parse(JSON.stringify(item))], "A", at).quote, row.checks[0].after);
  for (const [checkout, expected] of [
    [null, "unknown"], [false, "invalid"], [{total:9999, until}, "invalid"],
    [{total:10000, until:"2028-02-29T00:00:15Z"}, "invalid"],
    [{total:10000, until:"2028-02-29T00:00:16Z"}, "hit"]
  ]) {
    const result = compare({...input, checkout});
    assert.deepEqual(result.item, item);
    assert.deepEqual(result.row.checks, row.checks);
    const report = replay([result.row], 15);
    assert.equal(report.details[0].after.outcome, expected);
    assert.equal(report.unknown, Number(checkout === null));
  }
  const absent = compare({...input, current:null}).row;
  const unreadable = compare({...input, current:[]}).row;
  assert.equal(replay([absent]).unknown, 1);
  assert.equal(replay([unreadable]).details[0].before.reason, "unreadable");
});
