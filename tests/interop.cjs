"use strict";
// Independent receiver for an ephemeral Python lab message, read only from stdin.
const assert = require("node:assert/strict");
const crypto = require("node:crypto");
const fs = require("node:fs");
const B = require("../docs/bindings.js");
const manifest = require("../examples/poppy.json");
const description = require("../examples/openapi.json");

async function exercise({headers,secret,body,now,snapshot,scope,subscription,port}) {
  const id = headers["webhook-id"];
  const ts = headers["webhook-timestamp"];
  assert.equal(headers["X-MCP-Subscription-Id"],subscription);
  assert.equal(Number(ts),now);
  const key = Buffer.from(secret.slice("whsec_".length),"base64");
  const sig = crypto.createHmac("sha256",key).update([id,ts,body].join(".")).digest("base64");
  assert.equal(headers["webhook-signature"],"v1,"+sig);
  const event = JSON.parse(body);
  assert.equal(event.eventId,id);
  const ref = B.fromA2A(B.toA2A(event,scope,"relay-1"), scope,scope.peer,now);
  assert.deepEqual(ref,event);
  const origin="https://shop.example";
  const readURL=B.discoverOffer(origin,scope.sku,origin+"/.well-known/poppy.json",manifest,description);
  assert.equal(new URL(readURL.url).pathname, "/offers/Q");
  assert.ok(Number.isInteger(port) && port > 0 && port < 65536);
  // Use only the fixture port pinned by the operator, never a message URL.
  const read = async () => {
    const r=await fetch("http://127.0.0.1:"+port+new URL(readURL.url).pathname,{redirect:"error"});
    assert.equal(r.status,200);
    return r.json();
  };
  const [get,propose] = B.makeTools({...scope,read,now:()=>now});
  const current=await get.execute({});
  assert.deepEqual(current,snapshot);
  assert.equal(current.version,ref.data.version);
  assert.equal((await propose.execute({})).state,"proposal");
  console.log(JSON.stringify({scope:ref.data,verified:true,price:current.total}));
}
exercise(JSON.parse(fs.readFileSync(0,"utf8"))).catch(e=>{console.error(e.name);process.exitCode=1});
