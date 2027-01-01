"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const reader = require("../docs/offer.js");
const {get, extract} = require("../docs/window.js");
const context = "https://schema.org";
const start = Date.parse("2030-01-01T00:00:00Z") / 1000;
const expected = {start, end:start+60};
const product = () => ({
  "@context":context, "@type":"Product", sku:"A",
  offers:{"@type":"Offer", priceCurrency:"USD",
    validFrom:"2030-01-01T09:00+09:00", validThrough:"2029-12-31T19:01:00-05:00"}
});
const read = p => extract(JSON.stringify(p),"A","USD",start-1);

test("one future interval, with or without a currently observable price", () => {
  const p = product();
  assert.deepEqual(read(p), expected);
  const priced = reader.product("A", {price:"17.99", shipping:"2.01", stock:true,
    until:p.offers.validThrough}, "USD");
  priced.name = "private label";
  priced.offers.url = "https://example.invalid/private";
  priced.offers.validFrom = p.offers.validFrom;
  const raw = JSON.stringify(priced).replace('"17.99"', "17.99");
  assert.deepEqual(extract(raw, "A", "USD", 0), expected);
  assert.equal(extract(raw, "A", "KRW", 0), null);
  priced.offers.shippingDetails.shippingDestination.addressCountry = "CA";
  assert.equal(read(priced), null);
  p.offers.priceCurrency = "KRW";
  assert.deepEqual(get([p], "A", "KRW", start-1), expected);
  p.offers.price = "1.01";
  assert.equal(get([p], "A", "KRW", start-1), null);
});

test("exact identity and uniqueness across scripts, arrays and a flat graph", () => {
  const a = product(), b = {...product(),sku:"a"};
  const blocks = [[b], a];
  const original = JSON.stringify(blocks);
  assert.deepEqual(get(blocks, "A", "USD", 0), expected);
  assert.equal(JSON.stringify(blocks), original);
  assert.equal(get([a], "a", "USD", 0), null);
  assert.equal(get([a,[b,a]], "A", "USD", 0), null);
  assert.equal(get([a,{...b, offers:{...b.offers,sku:"A"}}], "A", "USD", 0), null);
  delete a["@context"];
  const graph = {"@context":context+"/", "@graph":[a,b]};
  assert.deepEqual(read(graph), expected);
  assert.equal(read(a), null);
  graph["@context"] = "https://example.invalid/context";
  assert.equal(read(graph), null);
  assert.equal(get(Array(33).fill(b), "a", "USD", 0), null);
  assert.equal(get([[product(), ...Array(1024).fill(b)]], "A", "USD", 0), null);
});

test("exclusive end, strict future start and explicit, valid time zones", () => {
  const raw = JSON.stringify(product());
  for (const t of [start, start+60, -1, 1.5, NaN, "0", null, 2**53]) {
    assert.equal(extract(raw, "A", "USD", t), null);
  }
  for (const validFrom of [
    "2030-01-01", "2030-01-01T00:00", "2029-02-29T00:00Z", "2030-01-01T00:00-00:00",
    "2030-01-01T00:01Z", "2030-01-01T00:02Z", "2030-01-01T00:00+14:01"
  ]) {
    const p = product();
    p.offers.validFrom = validFrom;
    assert.equal(read(p), null, validFrom);
  }
  for (const field of ["validFrom","validThrough","priceCurrency"]) {
    const p = product();
    delete p.offers[field];
    assert.equal(read(p), null);
  }
});

test("a different price, earlier availability, or a member deal cannot supply this interval", () => {
  for (const edit of [
    p => p.offers = [p.offers, p.offers],
    p => p.offers = {"@id":"#another"},
    p => p.offers["@type"] = "AggregateOffer",
    p => p.offers.sku = "B",
    p => p.offers.itemOffered = {"@id":"#B"},
    p => p.offers.validForMemberTier = {"@id":"#members"},
    p => p.offers.eligibleQuantity = 5,
    p => p.offers.priceValidUntil = "2030-01-02",
    p => p.offers.priceSpecification = {"@type":"UnitPriceSpecification",
      priceType:context+"/StrikethroughPrice", price:20, priceCurrency:"USD"},
    p => p.offers.availabilityStarts = p.offers.validFrom,
    p => p.offers.shippingDetails = {"@id":"#shipping"},
    p => p.offers.priceCurrency = "EUR",
    p => p["@context"] = {"validFrom":"https://example.invalid"},
    p => p.name = product()
  ]) {
    const p = product();
    edit(p);
    assert.equal(read(p), null, String(edit));
  }
});

test("raw input rejects duplicate names, unsupported data, excessive size and depth", () => {
  const raw = JSON.stringify(product());
  for (const invalid of [
    raw.replace('"validFrom":','"\\u0076alidFrom":"2031-01-01T00:00Z","validFrom":'),
    raw.replace('"priceCurrency":','"price":1.00000000000001,"priceCurrency":'),
    " ".repeat(1048576)+raw, "[".repeat(17)+raw+"]".repeat(17), "{}", null, "", "<html>"
  ]) assert.equal(extract(invalid,"A","USD",0), null);
});

test("browser globals and Node agree without any external service", () => {
  const browser = vm.createContext({TextEncoder});
  for (const name of ["audit-core","offer","window"]) {
    vm.runInContext(fs.readFileSync(require.resolve("../docs/"+name+".js"),"utf8"),browser);
  }
  const raw = JSON.stringify(product());
  assert.deepEqual({...browser.OfferWindow.extract(raw, "A", "USD", 0)}, expected);
  assert.equal(browser.OfferWindow.get([browser.OfferReader.parse(raw)], "A", "USD", start), null);
});
