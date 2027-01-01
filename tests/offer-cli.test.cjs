"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");
const {spawnSync} = require("node:child_process");
const reader = require("../docs/offer.js");
const {replay} = require("../docs/replay-core.js");
const bin = path.join(__dirname,"../tools/offer.cjs");

function run(args, input, expected = 0) {
  const result = spawnSync(process.execPath,[bin,...args], {input,encoding:"utf8",timeout:8000});
  assert.equal(result.error,undefined);
  assert.equal(result.status, expected, result.stderr);
  if (expected === 2) {
    assert.equal(result.stdout,"");
    assert.doesNotMatch(result.stderr,/clientX|private-name|shop\.example/);
    return result.stderr;
  }
  return JSON.parse(result.stdout);
}

test("two merchant examples exercise positive and negative replay gates", () => {
  const samples = run(["--sample"]);
  assert.deepEqual(samples,reader.sample());
  const rows = run(["--replay","-"], JSON.stringify(samples));
  assert.deepEqual(rows,samples.map((job,i)=>reader.compare(job,i+1).row));
  assert.deepEqual(replay(rows).failures,[]);
  const unknown = run(["--replay","-"], JSON.stringify([{...samples[0],checkout:null}]));
  assert.equal(replay(unknown).unknown,1);
});

test("public fragment excludes all private terms and CLI diagnostics omit identifiers", () => {
  const [p] = reader.sample();
  p.ceiling = 712345;
  p.checkout.total = 765432;
  p.current[0].name = "private-name";
  const raw = JSON.stringify([p]);
  const item = run(["--product","-"],raw);
  assert.doesNotMatch(JSON.stringify(item), /712345|765432|private-name/);
  assert.deepEqual(run(["--inspect",p.sku,p.at,"-"],JSON.stringify(item)), {issues:[],readable:true});
  assert.deepEqual(run(["--inspect",p.sku,p.at,"-"],JSON.stringify(p.current[0]),1),
    {issues:["shipping"],readable:false});
  run(["--product","-"],JSON.stringify([p,p]),2);
  run(["--inspect","clientX",p.at,"-"],JSON.stringify(item),2);
});

test("batch with an invalid second job emits no partial result", () => {
  const [q,r] = reader.sample();
  r.current[0].offers.eligibleQuantity = 3;
  const result = run(["--replay","-"], JSON.stringify([q,r]),2);
  assert.match(result,/at row 2/);
  for (const input of [Buffer.from([0xff]),'{}','[]','[{"a":1,"a":2}]'," ".repeat(1048577)]) {
    run(["--replay","-"],input,2);
  }
  run(["--replay","https://shop.example"],"",2);
});

test("local shipping policy resolution stays inside each block and variant", () => {
  const [p,q] = reader.sample();
  const first = p.current[0], other = q.current[0];
  const ship = {...other.offers.shippingDetails,"@id":"#kr"};
  other.offers.shippingDetails = {"@id":"#kr"};
  delete first["@context"];
  delete other["@context"];
  const group = {"@type":"ProductGroup","hasVariant":[first,other]};
  const graph = {"@context":"https://schema.org","@graph":[group,ship]};
  const inspect = (blocks,sku) => reader.inspect(blocks,sku,p.at);
  assert.equal(inspect([graph],p.sku).quote.total,null);
  assert.equal(inspect([graph],q.sku).quote.total,680000);
  const detached = {...graph,"@graph":[group]};
  assert.throws(()=>inspect([detached,{...ship,"@context":graph["@context"]}],q.sku),{code:"reference"});
  assert.throws(()=>inspect([{...graph,"@graph":[group,ship,ship]}],q.sku),{code:"reference"});
  other.offers.availability = "https://schema.org/BackOrder";
  assert.equal(inspect([graph],q.sku).quote.stock,false);
  const external = "https://shop.example/#kr";
  other.offers.shippingDetails["@id"] = ship["@id"] = external;
  assert.throws(()=>inspect([graph],q.sku),{code:"reference"});
});
