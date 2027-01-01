"use strict";
const fs = require("node:fs"),
  proof = require("./offerwatch_renew_evidence.js");
function input(name) {
  const fd = fs.openSync(name, fs.constants.O_RDONLY | fs.constants.O_NONBLOCK);
  try {
    const meta = fs.fstatSync(fd);
    if (!meta.isFile() || meta.size > proof.limit) throw new Error();
    const bytes = Buffer.alloc(meta.size);
    if (
      fs.readSync(fd, bytes) !== bytes.length ||
      fs.readSync(fd, Buffer.alloc(1))
    )
      throw new Error();
    return bytes;
  } finally {
    fs.closeSync(fd);
  }
}
try {
  const args = process.argv.slice(2);
  if (args.length === 3 && args[0] === "--compact") {
    process.stdout.write(proof.compact(input(args[1]), input(args[2])));
  } else {
    if (args.length !== 2) throw new Error();
    console.log(JSON.stringify(proof.read(input(args[0]), input(args[1]))));
  }
} catch {
  console.error(
    "Check store.json and evidence.json (version, run, codes, rows, limits).",
  );
  process.exitCode = 2;
}
