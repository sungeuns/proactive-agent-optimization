"use strict";
const fs = require("node:fs"),
  lib = require("./offerwatch_renew_roundtrip_audit.js");
try {
  const [file, notes, limit, ...rest] = process.argv.slice(2);
  if (rest.length || !/^[1-9][0-9]{0,11}$/.test(limit)) throw Error();
  function read(name) {
    const s = fs.statSync(name);
    if (!s.isFile() || s.size > 1e6) throw Error();
    return fs.readFileSync(name, "utf8");
  }
  const { totals, byArm } = lib.audit(read(file), read(notes), Number(limit));
  console.log(JSON.stringify({ totals, byArm }, null, 2));
} catch {
  console.error(
    "Check arguments and records. Expected events.csv receipts.csv 100000",
  );
  process.exitCode = 2;
}
