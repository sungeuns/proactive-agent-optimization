"use strict";
// Optional for a trusted single owner with independent carts and no FIFO promise.
// Keep ordering local. Do not export position, budget or eligibility to the shop.
const R = require("./rung.js");
const { dispatch } = require("./stamp_agent.cjs");
function check(x) {
  if (!x) throw Error("같은 총액 상한 공지와 등록별 승인을 확인하세요.");
}
async function readyFirst({ text, entries, parallel = 4, order = "upper" }) {
  check(["unit", "upper"].includes(order));
  check(Array.isArray(entries) && entries.length > 0 && entries.length <= 2000);
  const method = entries[0].config.method,
    spec = R.parse(method);
  check(["totalSafe", "totalJSON"].includes(spec.mode));
  // Public scoring only. dispatch revalidates the entire edition before
  // authorizing any work, even when a registration is already closed.
  const [, , , rev, , , rows] = R.decode(text, spec);
  const byItem = new Map(rows.map((r) => [r[0], r]));
  const first = [],
    rest = [];
  for (const [i, { config, signal, saved }] of entries.entries()) {
    check(config.method === method && config.approved === true);
    const row = byItem.get(config.item);
    check(row);
    const open = !signal.aborted && !saved?.state?.spent;
    const fits =
      order === "unit"
        ? row[1] !== null && row[1] <= config.budget
        : R.decide(spec, row, rev, null, config.budget).check;
    (open && fits ? first : rest).push(i);
  }
  const positions = first.concat(rest);
  const result = await dispatch({ text, entries: positions.map((i) => entries[i]), parallel });
  const outcomes = Array(entries.length);
  positions.forEach((i, j) => {
    outcomes[i] = result[j];
  });
  return outcomes;
}
module.exports = { readyFirst };
