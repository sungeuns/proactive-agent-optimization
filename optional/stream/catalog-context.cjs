"use strict";
// Compare UTF-8 application payloads while holding selected price and stock fixed.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const reader = require("../../docs/offer.js");

const sizes = [1,10,100,500];
const probes = 5;
const bytes = value => Buffer.byteLength(JSON.stringify(value));
const sku = i => "Q-" + String(i).padStart(4,"0");
const timestamp = s => new Date(s*1000).toISOString().replace(".000Z","Z");
const reportPath = path.resolve(__dirname,"../../results/catalog-context.json");

function catalog(size, epoch, version) {
  const terms = {price:650000, shipping:20000, stock:true, until:timestamp(epoch+600)};
  const items = Array.from({length:size}, (_,i) =>
    reader.product(sku(i), {...terms,price:terms.price+i+version},"KRW"));
  const fee = {...items[0].offers.shippingDetails,"@id":"#kr"};
  const nodes = items.map(({sku,offers}) => ({
    "@type":"Product",sku,offers:{...offers,shippingDetails:{"@id":"#kr"}}
  }));
  const block = {"@context":"https://schema.org","@graph":[...nodes,fee]};
  return {items, snapshot:{version, observedAt:timestamp(epoch), scope:"KRW-KR-all-in", blocks:[block]}};
}

async function run() {
  const {connect} = require("./catalog-client.cjs");
  const folder = fs.mkdtempSync(path.join(os.tmpdir(),"offerwatch-size-"));
  const file = path.join(folder,"prices.json");
  let client;
  try {
    client = await connect(file);
    const listing = await client.listTools();
    const discovery = bytes(listing);
    const rows = [];
    for (const [offset,n] of sizes.entries()) {
      const epoch = Math.floor(Date.now()/1000);
      const version = offset+1;
      const {snapshot,items} = catalog(n, epoch, version);
      fs.writeFileSync(file+".next", JSON.stringify(snapshot), {mode:0o600});
      fs.renameSync(file+".next",file);
      const row = {products:n, calls:probes, snapshot:bytes(snapshot), block:bytes(snapshot.blocks[0])};
      for (let i=0; i<probes; i++) {
        const index = Math.floor((n-1)*i/(probes-1));
        const id = sku(index);
        const args = {name:"offerwatch_get",arguments:{sku:id,currency:"KRW"}};
        const reply = await client.callTool(args);
        assert.ok(!reply.isError);
        const q = reply.structuredContent;
        assert.deepEqual(q, {sku:id,currency:"KRW",status:"ready",version,observed_at:epoch,
          valid_until:epoch+60,total:670000+index+version});
        assert.deepEqual(JSON.parse(reply.content[0].text), q);
        for (const blocks of [snapshot.blocks,[items[index]]]) {
          assert.equal(reader.inspect(blocks,id,snapshot.observedAt).quote.total,q.total);
        }
        const counts = {selected:bytes(items[index]), structured:bytes(q),
          request:bytes(args), reply:bytes(reply)};
        if (!i) Object.assign(row,counts);
        else for (const k of Object.keys(counts)) assert.equal(row[k],counts[k]);
      }
      const call = row.request+row.reply;
      row.cold = discovery+call;
      row.max_calls_below_one_cached_block = Math.max(0,Math.floor((row.block-discovery-1)/call));
      rows.push(row);
    }
    return {synthetic:true, unit:"UTF-8 JSON bytes",discovery,rows};
  } finally {
    if (client) await client.close();
    fs.rmSync(folder,{recursive:true,force:true});
  }
}

if (require.main === module) {
  run().then(report => {
    const text = JSON.stringify(report,null,2)+"\n";
    if (process.argv[2] === "--save") fs.writeFileSync(reportPath,text);
    else assert.equal(fs.readFileSync(reportPath,"utf8"),text);
    console.log(JSON.stringify(report));
  }).catch(e => { console.error(e); process.exitCode = 1; });
}
module.exports = {catalog};
