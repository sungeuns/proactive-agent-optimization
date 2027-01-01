#!/usr/bin/env node
"use strict";
const {read} = require("./audit.cjs");
const {parse, compare, inspect, sample, sampleUS} = require("../docs/offer.js");
const usage = [
  "node tools/offer.cjs --sample",
  "node tools/offer.cjs --sample-us",
  "node tools/offer.cjs --inspect SKU ISO_TIMESTAMP product.json",
  "node tools/offer.cjs --inspect-us SKU ISO_TIMESTAMP product.json",
  "node tools/offer.cjs --replay jobs.json | node tools/replay.cjs --require-clean -",
  "node tools/offer.cjs --product single-job.json",
  "Read a UTF-8 file or - for stdin. See research/offer.md for scope and privacy."
].join("\n");
const print = value => console.log(JSON.stringify(value,null,2));
let row;
async function main(args) {
  const [mode, ...options] = args;
  if (!options.length && mode === "--help") return console.log(usage);
  if (!options.length && mode === "--sample") return print(sample());
  if (!options.length && mode === "--sample-us") return print(sampleUS());
  const single = mode === "--inspect" || mode === "--inspect-us";
  const file = options.at(-1);
  if ((!single && !["--product","--replay"].includes(mode)) || options.length !== (single ? 3 : 1) ||
      !file || file.startsWith("--") || file.includes("://")) throw new Error();
  const input = parse(await read(file));
  if (single) {
    const {issues} = inspect([input],options[0],options[1],mode === "--inspect-us" ? "USD" : "KRW");
    print({readable:!issues.length, issues});
    if (issues.length) process.exitCode = 1;
    return;
  }
  if (!Array.isArray(input) || !input.length || input.length > (mode === "--product" ? 1 : 1000))
    throw Object.assign(new Error(), {code:"count"});
  const jobs = input.map((item,i) => {
    row = i+1;
    return compare(item, row);
  });
  if (mode === "--product") return print(jobs[0].item);
  print(jobs.map(j => j.row));
}
main(process.argv.slice(2)).catch(error => {
  const code = /^[a-zA-Z]+$/.test(error.code ?? "") ? error.code : "input";
  console.error("Offer rejected (" + code + ")" + (row ? " at row " + row : "") + ".\n" + usage);
  process.exitCode = 2;
});
