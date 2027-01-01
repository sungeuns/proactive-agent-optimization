"use strict";
const { round } = require("../tools/offerwatch_renew_dropwave_stream.cjs");
const input = require("node:readline")
  .createInterface({ input: process.stdin })
  [Symbol.asyncIterator]();
const take = async () => JSON.parse((await input.next()).value);
const tell = (v) => process.stdout.write(JSON.stringify(v) + "\n");
let serial = Promise.resolve();
function shop(op, amount) {
  const result = serial.then(async () => {
    tell({ op, amount });
    return take();
  });
  serial = result;
  return result;
}
async function main() {
  const plan = await take();
  for (const conf of plan) tell({ op: "run", run: await round(conf, shop) });
  tell({ op: "finish" });
}
main().catch((e) => {
  console.error(e);
  process.exit(1);
});
