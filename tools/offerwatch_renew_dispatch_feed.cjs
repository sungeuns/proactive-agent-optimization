"use strict";
const fs = require("node:fs"),
  api = require("./offerwatch_renew_dispatch_feed.js");
try {
  const [name, at, ...extra] = process.argv.slice(2);
  if (
    !name ||
    extra.length ||
    (at !== undefined && !/^[1-9][0-9]{0,14}$/.test(at))
  )
    throw Error();
  const stat = fs.statSync(name);
  if (!stat.isFile() || stat.size > 1000000) throw Error();
  const report = api.inspect(
    fs.readFileSync(name, "utf8"),
    at === undefined ? Date.now() : Number(at),
  );
  console.log(JSON.stringify(report, null, 2));
  if (report.products !== report.order.length) process.exitCode = 1;
} catch {
  console.error(
    "Expected a local Woo Product JSON file and optional epoch milliseconds.",
  );
  process.exitCode = 2;
}
