"use strict";

// Local merchant audit. Read an approved public terms file and a one-item
// TSV. Output sizes and a decision only, never the input rows or their IDs.
const fs = require("node:fs");
const promotion = require("./relaytime_agent.cjs");
const agent = require("./splitfare_agent.cjs");
function check(ok) {
  if (!ok) throw Error("공개를 승인한 한 상품의 설정과 쿠폰 파일을 확인하세요.");
}
function audit(settings, tsv) {
  const { info, approved, extraPer10000: extra } = settings;
  check(
    Object.keys(settings).length === 3 &&
      Object.hasOwn(settings, "approved") &&
      Object.hasOwn(settings, "info") &&
      Object.hasOwn(settings, "extraPer10000"),
  );
  check(
    approved === true &&
      (extra === null || (Number.isSafeInteger(extra) && extra >= 0 && extra <= 10000)),
  );
  const rows = promotion.promotions(tsv, info, approved);
  const sizes = {};
  let kept;
  for (const encoding of ["identity", "gzip"]) {
    const p = agent.build(info, rows, true, encoding);
    const { fullBytes, reducedBytes } = p;
    kept = p.kept;
    // Ties favor one complete file. A null frequency is unknown, not zero.
    const threshold = Math.ceil(((fullBytes - reducedBytes) * 10000) / fullBytes) - 1;
    const eligible = threshold >= 0 && extra !== null && extra <= threshold;
    const expected = extra === null ? null : reducedBytes + (fullBytes * extra) / 10000;
    sizes[encoding] = {
      fullBytes,
      reducedBytes,
      expectedWithRecovery: expected,
      maxExtraPer10000: threshold < 0 ? null : threshold,
      recommendation: eligible ? "bands" : "full",
      reason:
        threshold < 0
          ? "full-no-larger"
          : extra === null
            ? "unknown-recovery-rate"
            : eligible
              ? "lower-expected-bytes"
              : "prefer-full-after-recovery",
    };
  }
  return { rows: rows.length, kept, extraPer10000: extra, sizes };
}
function demo() {
  const fsPath = require("node:path");
  const settings = JSON.parse(
    fs.readFileSync(fsPath.join(__dirname, "../examples/twin/clearwin.json"), "utf8"),
  );
  const text = fs.readFileSync(fsPath.join(__dirname, "../examples/twin/relaytime.tsv"), "utf8");
  return audit(settings, text);
}
async function run() {
  if (process.argv.length === 3 && process.argv[2] === "demo") return demo();
  check(process.argv.length === 4 && process.argv[2] === "audit");
  const path = process.argv[3],
    stat = fs.lstatSync(path);
  check(stat.isFile() && stat.size <= 16384);
  const settings = JSON.parse(fs.readFileSync(path, "utf8"));
  const chunks = [];
  let bytes = 0;
  for await (const chunk of process.stdin) {
    bytes += chunk.length;
    check(bytes <= 4194304);
    chunks.push(chunk);
  }
  return audit(settings, new TextDecoder("utf-8", { fatal: true }).decode(Buffer.concat(chunks)));
}
if (require.main === module)
  run()
    .then((data) => console.log(JSON.stringify(data, null, 2)))
    .catch(() => {
      console.error(
        "공개 설정과 한 상품의 쿠폰 파일을 확인하세요. node tools/clearwin_agent.cjs audit examples/twin/clearwin.json < examples/twin/relaytime.tsv",
      );
      process.exitCode = 1;
    });
module.exports = { audit, demo };
