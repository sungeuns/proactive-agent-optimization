"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const {spawnSync} = require("node:child_process");
const {parse,inspect,major,compare,sampleUS,product} = require("../docs/offer.js");
const audit = require("../docs/audit-core.js");
const replay = require("../docs/replay-core.js");
const {catalog} = require("../optional/stream/catalog-context.cjs");
const at = "2030-01-01T00:00Z", until = "2030-01-01T01:00Z";
const current = amount => product("Q",{price:amount,shipping:"2.99",until,stock:true},"USD");
const raw = JSON.stringify(current("39.99")).replace('"39.99"',"39.99").replace('"2.99"',"2.99");
const read = block => inspect([block],"Q",at,"USD");

test("lexical fractional dollars preserve both cents without relaxing the existing scorer", () => {
  assert.equal(read(parse(raw)).quote.total,4298);
  assert.equal(read(parse(raw.replace('"price"', '"\\u0070rice"'))).quote.total,4298);
  assert.throws(() => read(JSON.parse(raw)), {code:"amount"});
  for (const parser of [audit.parse,replay.parse]) assert.throws(()=>parser('{"price":1.09}'));
  for (const num of ["1e2","1.001","37.990","39.99999999999999999","-0","-2.1","9007199254740993"]) {
    assert.throws(()=>parse(raw.replace("39.99",num)), {code:"json"});
  }
  for (const text of ['{"sku":1.23}', '{"stock":1.00}', '{"price":[1.01]}',
    '{"a":[2.01]}','{"price":1.11,"p\\u0072ice":1.10}']) assert.throws(()=>parse(text));
  assert.throws(()=>inspect([parse(raw)],"Q",at),{code:"amount"});
  assert.throws(()=>inspect([parse(raw)],"Q",at,"CAD"),{code:"scope"});
  assert.throws(()=>read(current(39.99)),{code:"amount"});
  assert.throws(()=>read(current("0.00")),{code:"amount"});
});

test("dollar amounts round trip as exact minor units including the maximum safe sum", () => {
  for (const v of [1,2,9,10,19,99,100,199,123000,Number.MAX_SAFE_INTEGER-299]) {
    const text = major(v,"USD");
    assert.equal(read(current(text)).quote.total,v+299);
    assert.equal(current(text).offers.price,text);
  }
  assert.equal(major(Number.MAX_SAFE_INTEGER,"USD"),"90071992547409.91");
  assert.throws(()=>read(current("90071992547406.93")),{code:"amount"});
  assert.equal(read(current("1.1")).quote.total,409);
  const item = current(12);
  assert.equal(item.offers.price,"12.00");
  item.offers.shippingDetails.shippingDestination.addressCountry = "KR";
  assert.throws(()=>read(item),{code:"route"});
});

test("exact-cent replay and scope attestation prevent mixing domestic terms", () => {
  const examples = sampleUS();
  const rows = examples.map((job,i)=>compare(job,i+1).row);
  assert.deepEqual(rows.map(row=>row.checks[0].after.total),[4298,4299]);
  const report = replay.replay(rows);
  assert.deepEqual([report.gained,report.invalidFixed,report.failures.length],[1,1,0]);
  const buyer = examples[0];
  buyer.checkout.total = "42.99";
  assert.equal(replay.replay([compare(buyer).row]).after.invalid,1);
  buyer.scope = "US";
  assert.throws(()=>compare(buyer),{code:"scope"});
  delete buyer.scope;
  assert.throws(()=>compare(buyer));
});

test("US diagnostic and strict conversion accept raw decimal price input", () => {
  function run(args,input) {
    const result = spawnSync(process.execPath,["tools/offer.cjs",...args],{input,encoding:"utf8"});
    assert.equal(result.status,0,result.stderr);
    return JSON.parse(result.stdout);
  }
  assert.deepEqual(run(["--inspect-us","Q",at,"-"],raw),{readable:true,issues:[]});
  const sample = run(["--sample-us"]);
  assert.deepEqual(sample,sampleUS());
  const rows = run(["--replay","-"],JSON.stringify(sample).replaceAll('"42.98"',"42.98"));
  assert.deepEqual(replay.replay(rows).failures,[]);
});

test("the SDK payload comparison measures identical terms with a shared and selected price", () => {
  const report = require("../results/catalog-context.json");
  for (const row of report.rows) {
    const {items,snapshot} = catalog(row.products,1900000000,1);
    assert.equal(Buffer.byteLength(JSON.stringify(snapshot.blocks[0])),row.block);
    assert.equal(Buffer.byteLength(JSON.stringify(items[0])),row.selected);
    for (const item of [items[0],items.at(-1)]) {
      const read = blocks=>inspect(blocks,item.sku,snapshot.observedAt);
      assert.deepEqual(read(snapshot.blocks),read([item]));
    }
    const warm = row.request+row.reply;
    assert.equal(row.cold,warm+report.discovery);
    const n = row.max_calls_below_one_cached_block;
    if (n) assert.ok(n*warm+report.discovery < row.block);
    assert.ok((n+1)*warm+report.discovery >= row.block);
  }
});
