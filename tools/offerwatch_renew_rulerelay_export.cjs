"use strict";
// One approved complete export only. The time belongs to the source, not the reader.
const { publisher } = require("./offerwatch_renew_rulerelay.cjs");
const { fromBytes, maxBytes } = require("./offerwatch_renew_rulefeed.js");
function integer(s) {
  if (!/^(0|-?[1-9][0-9]{0,12})$/.test(s)) throw Error("hold");
  return Number(s);
}
async function run() {
  const [approval, channel, product, count, offset, time] =
    process.argv.slice(2);
  if (process.argv.length !== 8 || approval !== "--approve-all-times")
    throw Error("hold");
  const publish = publisher({
    channel,
    product: integer(product),
    count: integer(count),
    offset: integer(offset),
    shareAllTimes: true,
    ttl: 6000,
  });
  let size = 0;
  const chunks = [];
  for await (const b of process.stdin) {
    size += b.length;
    if (size > maxBytes) throw Error("hold");
    chunks.push(b);
  }
  const raw = fromBytes(Buffer.concat(chunks));
  const packet = publish(raw, integer(time));
  process.stdout.write(JSON.stringify(packet) + "\n");
}
run().catch(() => {
  console.error("hold");
  process.exitCode = 2;
  process.stdin.destroy();
});
