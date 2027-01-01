"use strict";
// Aggregate report only. The caller supplies trusted local files in acquisition
// order. No glob sorting, timestamps inferred from files, URLs or feed upload.
const fs = require("node:fs");
const { parseTrace, project } = require("./patrol.cjs");
const { parse } = require("./patrol_feed.js");
const { measure } = require("./patrol_signals.cjs");
function check(ok) {
  if (!ok) throw Error("입력 형식을 확인하세요.");
}
function report(args) {
  const [format, raw, ...paths] = args;
  const us = format === "usd";
  check(
    us
      ? paths.length >= 2 && paths.length <= 32
      : ["default", "special"].includes(format) && paths.length === 1,
  );
  check(
    typeof raw === "string" &&
      (us ? /^(0|[1-9][0-9]{0,9})\.[0-9]{2}$/ : /^[1-9][0-9]{0,11}$/).test(raw),
  );
  const budget = Number(raw.replace(".", ""));
  check(budget > 0);
  let size = 0;
  const unique = new Set();
  const records = paths.map((p) => {
    const stat = fs.lstatSync(p);
    check(stat.isFile() && stat.size > 0 && stat.size <= 4194304);
    const id = stat.dev + "-" + stat.ino;
    check(!unique.has(id));
    unique.add(id);
    size += stat.size;
    check(size <= 16777216);
    const bytes = fs.readFileSync(p);
    check(bytes.length === stat.size);
    return new TextDecoder("utf-8", { fatal: true }).decode(bytes);
  });
  const { frames, counts } = us
    ? parse(records)
    : { frames: project(parseTrace(records[0]), format) };
  const { summary } = measure(frames, budget);
  return { version: "patrol-report-1", format, budgetMinor: budget, counts, ...summary };
}
module.exports = { report };
if (require.main === module) {
  try {
    console.log(JSON.stringify(report(process.argv.slice(2))));
  } catch {
    console.error(
      "분석 보류 · 파일과 시간 순서를 확인하세요. 사용법은 pilot/patrol.ko.md에 있습니다.",
    );
    process.exitCode = 1;
  }
}
