#!/usr/bin/env node
"use strict";

const fs = require("node:fs");
const {parse, audit, limit, sample} = require("../docs/audit-core.js");
const usage = [
  "node tools/audit.cjs [--require-clean] input.json",
  "node tools/audit.cjs [--require-clean] -",
  "node tools/audit.cjs --sample",
  "",
  "One local file or UTF-8 standard input, up to 1 MiB.",
  "See research/audit.md for the independent checkout requirement.",
].join("\n");

async function read(file) {
  const source = file === "-" ? process.stdin : fs.createReadStream(file);
  const parts = [];
  let size = 0;
  for await (const part of source) {
    size += part.byteLength;
    if (size > limit) throw Object.assign(new Error(), {code:"size"});
    parts.push(part);
  }
  return new TextDecoder("utf-8", {fatal:true}).decode(Buffer.concat(parts));
}

async function main(args) {
  if (args.length === 1 && args[0] === "--help") return console.log(usage);
  if (args.length === 1 && args[0] === "--sample") return console.log(JSON.stringify(sample,null,2));
  const strict = args[0] === "--require-clean";
  if (strict) args.shift();
  if (args.length !== 1 || !args[0] || args[0].startsWith("--") || args[0].includes("://")) {
    process.exitCode = 2;
    return console.error(usage);
  }
  const report = audit(parse(await read(args[0])));
  console.log(JSON.stringify(report,null,2));
  if (strict && (report.unknown || !report.eligible || !report.negative ||
      report.after.exact !== report.comparable)) process.exitCode = 1;
}

module.exports = {read};
if (require.main === module) main(process.argv.slice(2)).catch(err => {
  // A reader error can include a sensitive file name or line of input.
  const code = ["size","json","shape","row","duplicate"].includes(err.code) ? err.code : "read";
  const row = Number.isSafeInteger(err.row) ? " at row " + err.row : "";
  console.error("Audit rejected (" + code + ")" + row + ". See research/audit.md.");
  process.exitCode = 2;
});
