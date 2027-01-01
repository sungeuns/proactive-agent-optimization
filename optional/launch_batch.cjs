"use strict";
// Synthetic local objects only. No DOM, browser timing or connections.
const Launch = require("../tools/launch.js");
const {readFileSync} = require("node:fs");
const assert = require("node:assert/strict");
const {data, samples} = JSON.parse(readFileSync(0, "utf8"));
const {hrtime} = process;
const source = JSON.stringify({products: data.products});
const saved = JSON.stringify(data.admin);
const args = {source, saved, origin:"https://offerwatch.invalid",
  language:"en", label:"KR", now:Launch.time(data.at)};
const job = () => Launch.exportRows(Launch.audit(args), true);
const n = data.products.length;
const times = [];
const passes = n === 1 ? 40 : n === 10 ? 10 : n === 100 ? 2 : 1;
if (samples) {
  for(let i = 0; i < passes * 3; i++) job();
  for(let i = 0; i < samples; i++){
    const start = hrtime.bigint();
    for(let j = 0; j < passes; j++) job();
    times.push(Number((hrtime.bigint()-start)/BigInt(passes)));
  }
}
const result = job();
assert.equal(JSON.parse(result.json).checks.reduce((a,b)=>a+b[1].length,0),n);
process.stdout.write(JSON.stringify({times,result,version:process.version,passes}));
