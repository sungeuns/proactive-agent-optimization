"use strict";
const assert = require("node:assert/strict");
const path = require("node:path"),
  fs = require("node:fs");
const file = "offerwatch_renew_crossing_overlap.js";
const { sample, audit } = require(
  fs.existsSync(path.join(__dirname, file)) ? "./" + file : "../tools/" + file,
);
const head = sample.split("\n")[0] + "\n";
const read = (x) => audit(head + x, true);
assert.deepEqual(audit(sample, true), {
  requests: 8,
  calls: 5,
  shared: 3,
  private: 1,
  largest: 3,
});
assert.deepEqual(
  audit(sample, true),
  audit(sample.replaceAll("\n", "\r\n"), true),
);
assert.throws(() => audit(sample, false));
assert.throws(() => audit(sample, "true"));
for (const data of [
  "",
  ",",
  "A,12345,1,2,5,public,email",
  "A,12345,1,2,5,member",
  "A,12345,1,2,25003,public",
  "A,12345,1,02,5,public",
  "A,12345,0,2,5,public",
  "A,12345,1,2,2,public",
  "A,12345,1,2,5,public\nA,12345,1,1,5,public",
  "A,12345,2,2,5,public\nA,12345,1,3,5,public",
  "A,12345,1,2,5,public\na,12345,1,2,5,public",
  "A,12345,1,2,5,public\n".repeat(10001),
])
  assert.throws(() => read(data));
for (const [n, terms, expect] of [
  [64, "private", 64],
  [64, "public", 1],
  [10000, "public", 1],
]) {
  assert.equal(read(("A,12345,1,2,5," + terms + "\n").repeat(n)).calls, expect);
}
let count = 0;
// Exhaustive check against ordered grouping without using the keyed implementation.
for (let n = 0; n < 4096; n++) {
  let s = "",
    k = n,
    groups = [];
  for (let i = 0; i < 4; i++, k >>= 3) {
    const key = k % 2 ? "A" : "B",
      until = i + 1 + ((k >> 1) % 4);
    s += key + ",12345,1," + i + "," + until + ",public\n";
    if (!groups.some(([id, end]) => key === id && i < end))
      groups.push([key, until]);
  }
  assert.equal(read(s).calls, groups.length);
  count++;
}
assert.equal(
  read("A,12345,1,0,10,public\nA,12345,1,8,22,public\nA,12345,1,10,23,public")
    .calls,
  2,
);
console.log(count, "overlap cases and boundaries verified");
