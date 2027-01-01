#!/usr/bin/env node
"use strict";
const {read} = require("./audit.cjs");
const {parse, replay, sample, maxDelay} = require("../docs/replay-core.js");
const usage = [
  "node tools/replay.cjs [--require-clean] [--delay SECONDS] input.json",
  "node tools/replay.cjs [--require-clean] [--delay SECONDS] -",
  "node tools/replay.cjs --sample",
  "Compare one-shot displays using paired observations and an independent checkout ledger.",
  "Delay defaults to 15 seconds (0 to " + maxDelay + "). See research/replay.md."
].join("\n");

async function main(args) {
  if (args.length === 1 && args[0] === "--help") return console.log(usage);
  if (args.length === 1 && args[0] === "--sample") return console.log(JSON.stringify(sample, null, 2));
  let strict = false, delay;
  while (args.length > 1) {
    const flag = args.shift();
    if (flag === "--require-clean" && !strict) strict = true;
    else if (flag === "--delay" && delay === undefined && /^\d+$/.test(args[0])) delay = Number(args.shift());
    else throw new Error();
  }
  const path = args[0];
  if (!path || path.startsWith("--") || path.includes("://")) throw new Error();
  const report = replay(parse(await read(path)), delay);
  console.log(JSON.stringify(report, null, 2));
  if (strict && report.failures.length) process.exitCode = 1;
}

main(process.argv.slice(2)).catch(error => {
  const codes = ["shape", "size", "delay", "row", "duplicate", "windows", "checks", "json"];
  const problem = codes.includes(error.code) ? error.code : "arguments or input";
  const where = Number.isSafeInteger(error.row) ? " at row " + error.row : "";
  console.error("Replay rejected (" + problem + ")" + where + ".\n" + usage);
  process.exitCode = 2;
});
