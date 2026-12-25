"use strict";
// Local process pair only. Receive a disposable fixture on stdin, never as argv.
const fs = require("node:fs");
const assert = require("node:assert/strict");
const path = require("node:path");
const {dependencies} = require("./package.json");
const root = path.resolve(__dirname,"../../artifacts/interop/node_modules");

function sdk(name) {
  const dir = path.join(root,name);
  assert.equal(require(path.join(dir,"package.json")).version,dependencies[name]);
  return require(dir);
}

const {Webhook, WebhookVerificationError} = sdk("standardwebhooks");
const {HTTP} = sdk("cloudevents");
const {headers,body,secret,envelope} = JSON.parse(fs.readFileSync(0,"utf8"));
const signer = new Webhook(secret);
const original = Buffer.from(body,"utf8");
const verified = signer.verify(original,headers);
assert.equal(verified.eventId,headers["webhook-id"]);
assert.equal(verified.name,"offer.changed");
assert.equal(verified.timestamp,envelope.time);
assert.equal(verified.eventId,envelope.id);
assert.deepEqual(verified.data,envelope.data);

// The same JSON with an extra space requires its own signature.
const changed = Buffer.from(body+" ","utf8");
assert.throws(()=>signer.verify(changed,headers),WebhookVerificationError);
function resign(secondsAgo) {
  const stamp = Number(headers["webhook-timestamp"]) - secondsAgo;
  const signature = signer.sign(verified.eventId,new Date(stamp * 1000),changed);
  const outgoing = {...headers,"webhook-timestamp":String(stamp),"webhook-signature":signature};
  assert.deepEqual(signer.verify(changed,outgoing),verified);
  return outgoing;
}

// HTTP.toEvent alone does not guarantee schema validation. No network call here.
const event = HTTP.toEvent({
  headers:{"content-type":"application/cloudevents+json"},body:JSON.stringify(envelope)
});
assert.equal(event.validate(),true);
const outgoing = HTTP.structured(event);
assert.equal(outgoing.headers["content-type"].split(";")[0],"application/cloudevents+json");
process.stdout.write(JSON.stringify({
  versions:dependencies, fresh:resign(0), older:resign(120), structured:outgoing.body
}));
