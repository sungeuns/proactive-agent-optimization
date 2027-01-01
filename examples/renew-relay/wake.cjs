"use strict";
// Isolated agent exercise. No browser, network, input files, notification or order.
const agent = require("../../tools/offerwatch_renew_wake.js");

function demo(limit = 3, scenario = "normal") {
  if (
    ![1, 2, 3, 4, 5].includes(limit) ||
    !["normal", "late", "changed", "mismatch", "denied"].includes(scenario)
  )
    throw Error("options");
  const at = 1768089600100;
  const prices = [
    ["PEN", 95000, at + 30000, at - 1000, 120000],
    ["CUP", 95000, at + 30000, at - 1000, 90000],
    ["BOX", 94500, at + 30000, at - 500, 110000],
    ["BAG", 94300, at + 30000, at - 400, 105000],
  ];
  const caps = new Map(prices.map(([key]) => [key, [at - 3600000, 100000]]));
  const allowed = scenario !== "denied";
  const checks = allowed ? agent.choose(prices, caps, at, limit, true) : [];
  const verified = [],
    held = [];
  for (const [i, item] of checks.entries()) {
    const token = require("node:crypto").randomBytes(12).toString("hex");
    const query = agent.request(item, token, at);
    // A real adapter must use the matching seller's fresh cart response.
    const charge = scenario === "changed" && i === 0 ? 6000 : 4000;
    const mocked = [
      "q1",
      query[1],
      "KRW",
      item.unit,
      charge,
      item.unit + charge,
      true,
      at + 100,
      query[5],
    ];
    if (scenario === "mismatch" && i === 0) mocked[1] = "MUG";
    try {
      verified.push(agent.verify(item, query, mocked, at, at + 120));
    } catch {
      held.push(item.name);
    }
  }
  const preview = allowed
    ? agent.message(verified, scenario === "late" ? at + 10000 : at + 450, true)
    : null;
  return {
    preview,
    checked: checks.map((x) => x.name),
    held,
    sent: 0,
    orders: 0,
  };
}
if (require.main === module) {
  const [limit = "3", mode = "normal", ...other] = process.argv.slice(2);
  try {
    if (other.length || !/^[1-5]$/.test(limit)) throw Error();
    console.log(JSON.stringify(demo(Number(limit), mode)));
  } catch {
    console.error("node wake.cjs [1..5] [normal|late|changed|mismatch|denied]");
    process.exitCode = 2;
  }
}
module.exports = demo;
