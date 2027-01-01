"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const {spawnSync} = require("node:child_process");
const {openCatalog} = require("../tools/snapshot.cjs");

const start = Date.parse("2030-01-01T00:00Z") / 1000;
const iso = offset => new Date((start+offset)*1000).toISOString().replace(".000Z","Z");
const scope = "KRW-KR-all-in";
function snapshot(version = 1, observed = 0, end = 120) {
  const product = {
    "@context":"https://schema.org", "@type":"Product", sku:"A",
    name:"private-title", url:"https://example.invalid/private-link",
    offers:{
      "@type":"Offer", price:"9000", priceCurrency:"KRW", validThrough:iso(end),
      availability:"https://schema.org/InStock",
      shippingDetails:{
        "@type":"OfferShippingDetails",
        shippingDestination:{"@type":"DefinedRegion", addressCountry:"KR"},
        shippingRate:{"@type":"MonetaryAmount", currency:"KRW", value:"1200"}
      }
    }
  };
  return {version, observedAt:iso(observed), scope, blocks:[product]};
}

function fixture(t) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "private-shop-"));
  t.after(() => fs.rmSync(dir, {recursive:true, force:true}));
  const file = path.join(dir, "private-source.json");
  let now = start;
  const lookup = openCatalog(file, () => now);
  function replace(data) {
    const raw = Buffer.isBuffer(data) || typeof data === "string" ? data : JSON.stringify(data);
    fs.writeFileSync(file+".next", raw);
    fs.renameSync(file+".next", file);
  }
  return {file, dir, replace, lookup, read:() => lookup("A","KRW"), time:offset => now = start+offset};
}

function withheld(result, status) {
  assert.equal(result.status, status);
  assert.equal(result.total, null);
  assert.deepEqual(Object.keys(result).sort(),
    ["currency","observed_at","sku","status","total","valid_until","version"]);
  assert.doesNotMatch(JSON.stringify(result), /private-|example\.invalid|9000|1200|10200/);
}

test("freshness and public expiry are exclusive, including cached bytes", t => {
  const c = fixture(t);
  c.replace(snapshot());
  c.time(-1);
  withheld(c.read(), "stale");
  for (const second of [0,59]) {
    c.time(second);
    assert.deepEqual(c.read(), {sku:"A", currency:"KRW", version:1, observed_at:start,
      valid_until:start+60, status:"ready", total:10200});
  }
  c.time(60);
  withheld(c.read(), "stale");
  c.replace(snapshot(2,60,64));
  assert.equal(c.read().valid_until,start+64);
  c.time(64);
  withheld(c.read(), "expired");
});

test("crossing a deadline or reversing the clock during inspection withholds the quote", t => {
  const c = fixture(t);
  for (const [first,last,end,status] of [[59,60,120,"stale"],[9,10,10,"expired"],[5,4,120,"stale"]]) {
    c.replace(snapshot(1,0,end));
    const ticks = [first,last];
    const lookup = openCatalog(c.file, () => start+ticks.shift());
    withheld(lookup("A","KRW"), status);
  }
});

test("unknown, incomplete, ambiguous and unavailable never expose a price", t => {
  const c = fixture(t);
  c.replace(snapshot());
  withheld(c.lookup("unknown","KRW"), "unknown");
  withheld(c.lookup("A","USD"), "invalid");
  let version = 1;
  for (const [change,status] of [
    [o => delete o.validThrough, "unknown"], [o => delete o.shippingDetails, "unknown"],
    [o => delete o.price, "unknown"], [o => delete o.availability, "unknown"],
    [o => o.availability = "https://schema.org/OutOfStock", "sold_out"],
    [o => o.priceCurrency = "USD", "invalid"], [o => o.eligibleQuantity = 2, "invalid"]
  ]) {
    const doc = snapshot(++version);
    change(doc.blocks[0].offers);
    c.replace(doc);
    withheld(c.read(), status);
  }
  const d = snapshot(++version);
  d.blocks.push(d.blocks[0]);
  c.replace(d);
  assert.equal(c.read().total, null);
});

test("a reused version stays conflicted even when original bytes return", t => {
  const c = fixture(t);
  c.time(5);
  const original = JSON.stringify(snapshot(4,2));
  c.replace(original);
  assert.equal(c.read().status, "ready");
  for (const raw of [original+"\n", original, snapshot(3,4), snapshot(5,1), original]) {
    c.replace(raw);
    withheld(c.read(), "invalid");
  }
  const next = snapshot(5,3);
  next.blocks[0].offers.availability = "https://schema.org/OutOfStock";
  c.replace(next);
  withheld(c.read(), "sold_out");
  c.replace(original);
  withheld(c.read(), "invalid");
  c.replace(snapshot(6,4));
  assert.equal(c.read().version, 6);
  c.replace({...snapshot(7,5), scope:"USD-US-all-in"});
  withheld(c.lookup("A","USD"), "invalid");
});

test("invalid or missing replacement never falls back to the previous quote", t => {
  const c = fixture(t);
  const raw = JSON.stringify(snapshot());
  const limit = 1024*1024;
  c.replace(raw.padEnd(limit));
  assert.equal(c.read().status, "ready");
  fs.unlinkSync(c.file);
  withheld(c.read(), "invalid");
  for (const input of ["", raw.padEnd(limit+1), raw.slice(0,-1),
    Buffer.from(raw.replace("private-title","\xff"), "latin1"),
    raw.replace('"version":1','"version":1,"\\u0076ersion":2'),
    raw.replace('"version":1','"version":1.00000000000000001'),
    {...snapshot(2), scope:"KRW"}, {...snapshot(2), path:c.file}, {...snapshot(2), version:0}
  ]) {
    c.replace(input);
    withheld(c.read(), "invalid");
  }
  c.replace(snapshot(2));
  assert.equal(c.read().total, 10200);
  for (const sku of ["..","bad/path","file:///secret",{},null]) {
    assert.throws(() => c.lookup(sku,"KRW"), /Invalid lookup scope/);
  }
  assert.throws(() => c.lookup("A","EUR"), /Invalid lookup scope/);
  assert.throws(() => openCatalog("relative.json"), /absolute/);
});

test("POSIX refuses directories, symlink substitution and a FIFO without a writer",
  {skip:process.platform === "win32"}, t => {
    const c = fixture(t);
    c.replace(snapshot());
    assert.equal(c.read().status, "ready");
    withheld(openCatalog(c.dir, () => start)("A","KRW"), "invalid");
    fs.renameSync(c.file, c.file+".original");
    fs.symlinkSync(c.file+".original", c.file);
    withheld(c.read(), "invalid");
    fs.unlinkSync(c.file);
    const created = spawnSync("mkfifo", [c.file]);
    assert.ifError(created.error);
    assert.equal(created.status, 0);
    // Isolate this check so a blocking open cannot hang the test runner.
    const probe = spawnSync(process.execPath, ["-e",
      'const read = require(process.argv[1]).openCatalog(process.argv[2]);' +
      'console.log(JSON.stringify(read("A","KRW")));',
      require.resolve("../tools/snapshot.cjs"), c.file], {timeout:3000,encoding:"utf8"});
    assert.ifError(probe.error);
    assert.equal(probe.status, 0, probe.stderr);
    withheld(JSON.parse(probe.stdout), "invalid");
  });

test("a USD envelope cannot relabel a Korean offer", t => {
  const c = fixture(t);
  c.replace({...snapshot(), scope:"USD-US-all-in"});
  withheld(c.lookup("A","USD"), "invalid");
});

test("all-in US prices preserve exact cents for numeric and string fields", t => {
  const c = fixture(t);
  const doc = snapshot();
  doc.scope = "USD-US-all-in";
  const o = doc.blocks[0].offers;
  o.priceCurrency = "USD";
  o.price = "19.99";
  o.shippingDetails.shippingDestination.addressCountry = "US";
  o.shippingDetails.shippingRate = {"@type":"MonetaryAmount", currency:"USD", value:"0.30"};
  const read = () => c.lookup("A","USD");
  c.replace(doc);
  assert.equal(read().total, 2029);
  withheld(c.read(), "invalid");
  doc.version++;
  const raw = JSON.stringify(doc).replace('"19.99"','19.99').replace('"0.30"','0.30');
  c.replace(raw);
  assert.deepEqual(read(), {sku:"A", currency:"USD", status:"ready", total:2029,
    version:2, observed_at:start, valid_until:start+60});
  c.replace(raw.replace('"version":2','"version":3').replace("19.99","19.9900000000000001"));
  withheld(read(), "invalid");
  doc.version = 4;
  o.price = "90071992547409.62";
  c.replace(doc);
  withheld(read(), "invalid");
});
