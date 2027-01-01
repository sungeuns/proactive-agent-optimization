"use strict";
// Private parent pipes connect a single transient store to a single local agent.
const { createInterface } = require("node:readline");
const assert = require("node:assert/strict");
const { trial } = require("../tools/tray_demo.cjs");
async function main() {
  assert.deepEqual(process.argv.slice(2), ["--lab"]);
  const input = createInterface({ input: process.stdin });
  const iterator = input[Symbol.asyncIterator]();
  const send = (value) => process.stdout.write(JSON.stringify(value) + "\n");
  const get = async () => JSON.parse((await iterator.next()).value);
  try {
    const { initial, current, items, batchSize } = await get();
    const record = await trial({
      initial,
      current,
      items,
      batchSize,
      approved: true,
      async read(skus, signal) {
        signal.throwIfAborted();
        send({ skus });
        const rows = await get();
        signal.throwIfAborted();
        return rows;
      },
    });
    send({ record });
  } finally {
    input.close();
  }
}
main().catch((e) => {
  console.error(e.name, e.message);
  process.exitCode = 1;
});
