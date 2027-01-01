"use strict";
const engine = require("./catch-ledger.js"),
  fs = require("node:fs");

function sample() {
  const lines = [engine.header];
  for (const [batch, rows] of [
    [
      "winter",
      [
        ["first", 98000, 98000, "A", "B", 0, "?", 101000, 101000],
        ["second", 99000, 99000, "C", "C", 1, "?", 103000, 99000],
        ["third", 88000, 88000, "D", "D", 0, 0, 88000, 88000],
        ["fourth", 69000, 69000, "E", "E", 0, 0, 72000, 72000],
      ],
    ],
    [
      "weekend",
      [
        ["red", 75000, 75000, "F", "F", 0, 0, 78000, 78000],
        ["blue", 80000, 80000, "G", "H", 0, 1, 83000, 83000],
        ["grey", 78000, 78000, "K", "K", 0, 0, 81000, 81000],
        ["gold", 94000, 94000, "M", "M", 0, 0, 98000, 98000],
      ],
    ],
    [
      "early",
      [
        ["one", 70000, 69000, "J", "J", 1, 0, 72000, 70000],
        ["two", 72000, 72000, "L", "N", 1, 1, "?", "?"],
        ["three", 65000, 65000, "R", "R", 0, 0, 70000, 70000],
      ],
    ],
  ]) {
    for (const [sku, a, b, l, r, z, run, p, q] of rows) {
      lines.push(
        [
          batch,
          sku,
          a,
          b,
          "2026-12-01",
          "2026-12-01",
          "2026-12-31",
          "2026-12-31",
          l,
          r,
          z,
          run,
          p,
          q,
        ].join(","),
      );
    }
  }
  return lines.join("\n") + "\n";
}
function input(file) {
  const fd = fs.openSync(file, "r");
  try {
    const meta = fs.fstatSync(fd);
    if (!meta.isFile() || meta.size > engine.cap) throw Error();
    const data = Buffer.alloc(meta.size + 1);
    let n = 0;
    while (n < data.length) {
      const m = fs.readSync(fd, data, n, data.length - n, null);
      if (!m) break;
      n += m;
    }
    if (n !== meta.size) throw Error();
    return new TextDecoder("utf-8", { fatal: true }).decode(
      data.subarray(0, n),
    );
  } finally {
    fs.closeSync(fd);
  }
}
function main(args) {
  const [
    mode,
    file,
    label = "run",
    amount = "1",
    multiple = "1",
    source = "words",
    test = source === "words" ? "full" : "blend",
  ] = args;
  if (mode === "sample" && args.length === 1) return sample();
  if (mode === "queue" && args.length === 4)
    return (
      JSON.stringify(engine.shortlist(input(file), label, Number(amount))) +
      "\n"
    );
  if (!["audit", "review"].includes(mode) || args.length < 2 || args.length > 7)
    throw Error();
  const { out, review } = engine.audit(engine.parse(input(file)), {
    label,
    budget: Number(amount),
    target: Number(multiple),
    base: source,
    test,
  });
  return mode === "review"
    ? engine.worklist(review)
    : JSON.stringify(out, null, 2) + "\n";
}
if (require.main === module) {
  try {
    process.stdout.write(main(process.argv.slice(2)));
  } catch (err) {
    console.error(
      /^잘못된 자료 · \d+행$/.test(err.message)
        ? err.message
        : "사용법과 입력 조건을 확인하세요.",
    );
    process.exitCode = 2;
  }
}
module.exports = { sample, main };
