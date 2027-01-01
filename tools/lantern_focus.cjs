"use strict";
// Only for the specifically approved single independent item trial.
// Validate each entire response before projecting the one authorized row.
const { isDeepStrictEqual: same } = require("node:util");
const { choose } = require("./lantern.cjs");
const { confirm } = require("./lantern_refresh.cjs");
function focused({ grant, permission, first, receipt, last }, scope, now) {
  try {
    const id = grant.items[0].id;
    if (
      grant.items.length !== 1 ||
      grant.customer !== false ||
      !same(scope, {
        watch: grant.watch,
        label: grant.label,
        id,
        independent: true,
      })
    )
      return { state: "hold" };
    const narrow = (env) => {
      const { response } = env;
      const choice = choose(grant, response, now);
      if (
        choice.state !== "verify" ||
        choice.id !== id ||
        choice.review !== "cart" ||
        !same(response.body.targets, [id])
      )
        throw Error("Unsupported scope");
      const rows = response.body.rows.filter((row) => row[0] === id);
      if (rows.length !== 1) throw Error("Missing item");
      return {
        ...env,
        response: { ...response, body: { ...response.body, rows } },
      };
    };
    const a = narrow(first),
      b = narrow(last);
    const ids = (env) => env.response.body.rows.map((row) => row.slice(0, 3));
    if (!same(ids(first), ids(last))) return { state: "hold" };
    return confirm(grant, permission, a, receipt, b, now);
  } catch {
    return { state: "hold" };
  }
}
module.exports = Object.freeze({ focused });
if (require.main === module) {
  const { parse } = require("./bookmark.cjs");
  const { row, scope } = parse(require("node:fs").readFileSync(0, "utf8"));
  console.log(
    JSON.stringify(focused(row, scope, Math.floor(Date.now() / 1000))),
  );
}
