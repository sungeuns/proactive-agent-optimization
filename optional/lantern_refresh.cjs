"use strict";
const refresh = require("../tools/lantern_refresh.cjs");
const { parse } = require("../tools/bookmark.cjs");
const rows = parse(require("node:fs").readFileSync(0, "utf8"));
const now = Math.floor(Date.now() / 1000);
console.log(
  JSON.stringify(
    rows.map(({ grant, permission, first, last, receipt }) =>
      last
        ? refresh.confirm(grant, permission, first, receipt, last, now)
        : refresh.choose(grant, permission, first, now),
    ),
  ),
);
