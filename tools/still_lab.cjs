"use strict";
// Counterfactual choices on a local, de-identified trace. This is not a cart.
const { parseTrace, project } = require("./patrol.cjs");
const S = require("./stamp.js");
const P = require("./still.cjs");
const check = (ok) => {
  if (!ok) throw Error("관측 기록과 실험 범위를 확인하세요.");
};
function read(text) {
  const trace = parseTrace(text);
  check(trace[1].at(-1)[1] < 86400000);
  return trace;
}
function replay({ text, zone, budget, keep, complete, index }) {
  const trace = read(text),
    prices = project(trace, zone);
  check([100, 300, 1000, 3000, 10000, 60000].includes(keep) && typeof complete === "boolean");
  check(Number.isSafeInteger(budget) && budget >= 500 && budget < 1e12 && budget % 500 === 0);
  check(Number.isSafeInteger(index) && index >= 1 && index < prices.length);
  const until = 86400000,
    market = ["shop", "local", "KRW", zone];
  let first,
    state = null;
  for (let t = 0; t <= index; t++) {
    const rows = prices[t].map((pair, i) => ["P" + (i + 1), ...(pair ?? [null, null])]);
    state = S.next(state, { market, approved: true, at: trace[1][t][0], until, rows });
    first ??= state;
  }
  const now = trace[1][index][1];
  const records = [];
  let newMatches = 0;
  const total = (p) => (p === null ? null : p[0] + p[1]);
  for (const [i, p] of prices[0].entries()) {
    const before = total(p),
      after = total(prices[index][i]);
    const fresh = after !== null && after <= budget;
    if (before === null || before > budget) {
      newMatches += Number(fresh);
      continue;
    }
    const repeated = before === after && state[6][i][4] > 1;
    records.push({ i, sku: "P" + (i + 1), before, after, fresh, repeated });
  }
  const kept = {},
    bytes = {};
  for (const [name, size] of [
    ["store", prices[0].length],
    ["pair", 2],
    ["item", 1],
  ]) {
    const original = P.publish(first, size, "json"),
      current = P.publish(state, size, "json");
    bytes[name] = current.length;
    const entries = records.map(({ sku: item, i, before }) => {
      const grant = {
        market,
        approved: true,
        item,
        budget,
        at: 0,
        keep,
        until,
        grant: "local-" + item,
      };
      const [unit, fee] = prices[0][i];
      const saved = P.keep({
        grant,
        checked: 0,
        quote: [item, unit, before, fee],
        format: "json",
        text: original,
      });
      return { grant, saved };
    });
    const statuses = entries.length
      ? P.reviewBatch({ entries, current, head: index + 1, now, complete })
      : [];
    records.forEach((r, i) => {
      r[name] = statuses[i];
    });
    kept[name] = statuses.filter((x) => x === "ready").length;
  }
  const eligible = records.filter((r) => r.fresh).length;
  const repeat = records.filter((r) => r.repeated).length;
  return { now, kept, bytes, eligible, repeat, records, newMatches };
}
module.exports = { read, replay };
