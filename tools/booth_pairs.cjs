"use strict";
// Flat, de-identified guest observations only. No quoting, formulas or free text.
(() => {
  const header = "scope,rev,sku,mode,unit,ship,fee,total";
  const valid = (x) => /^[a-zA-Z0-9][a-zA-Z0-9._-]{0,63}$/.test(x);
  function check(ok, line) {
    if (!ok)
      throw Error(
        (line ? line + "행의 " : "") +
          "열 이름과 식별자, 금액 합계, 경로 중복을 확인하세요.",
      );
  }
  function audit(source) {
    check(typeof source === "string" && source.length <= 2000000);
    const lines = source
      .replace(/^\uFEFF/, "")
      .replace(/\r\n/g, "\n")
      .replace(/\n$/, "")
      .split("\n");
    check(lines.length >= 2 && lines.length <= 40001 && lines[0] === header, 1);
    const map = new Map(),
      modes = new Set();
    for (let i = 1; i < lines.length; i++) {
      const row = lines[i].split(","),
        [scope, rev, sku, mode] = row;
      check(
        row.length === 8 &&
          valid(scope) &&
          valid(sku) &&
          /^[1-9][0-9]{0,14}$/.test(rev) &&
          ["full", "single", "read", "address"].includes(mode),
        i + 1,
      );
      check(
        row
          .slice(4)
          .every((x) => /^(0|[1-9][0-9]{0,12})$/.test(x) && Number(x) <= 1e12),
        i + 1,
      );
      const amounts = row.slice(4).map(Number);
      check(amounts[0] + amounts[1] + amounts[2] === amounts[3], i + 1);
      const key = [scope, rev, sku].join("/");
      if (!map.has(key)) map.set(key, new Map());
      check(!map.get(key).has(mode), i + 1);
      map.get(key).set(mode, { amounts, line: i + 1 });
      if (mode !== "full") modes.add(mode);
    }
    check(modes.size > 0);
    const result = [];
    for (const mode of [...modes].sort()) {
      let missing = 0,
        wrong = 0,
        split = 0,
        first = null;
      for (const group of map.values()) {
        const a = group.get("full"),
          b = group.get(mode);
        if (!a || !b) missing++;
        else if (a.amounts[3] !== b.amounts[3]) wrong++;
        else if (a.amounts.some((v, i) => v !== b.amounts[i])) split++;
        else continue;
        first ??= group.values().next().value.line;
      }
      result.push({
        mode,
        groups: map.size,
        matched: map.size - missing - wrong - split,
        missing,
        wrong,
        split,
        first,
      });
    }
    return result;
  }
  if (typeof module === "undefined") {
    window.BoothPairs = Object.freeze({ audit });
    return;
  }
  module.exports = { audit };
  if (require.main !== module) return;
  try {
    const fs = require("node:fs");
    check(process.argv.length === 3);
    const file = fs.lstatSync(process.argv[2]);
    check(file.isFile() && file.size <= 2000000);
    console.log(
      JSON.stringify(audit(fs.readFileSync(process.argv[2], "utf8"))),
    );
  } catch (e) {
    console.error("CSV 입력을 확인하세요.");
    process.exitCode = 1;
  }
})();
