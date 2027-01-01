"use strict";
// Synthetic one-shop replay. Public history and private input never share stdin.
const fs = require("node:fs");
const lib = require("./offerwatch_renew_inbox.js");
function get(file) {
  const fd = file === 0 ? 0 : fs.openSync(file, "r");
  try {
    const bytes = Buffer.alloc(524289);
    let len = 0;
    while (len < bytes.length) {
      const n = fs.readSync(fd, bytes, len, bytes.length - len, null);
      if (!n) break;
      len += n;
    }
    if (len === 0 || len > 524288) throw Error();
    return new TextDecoder("utf-8", { fatal: true }).decode(
      bytes.subarray(0, len),
    );
  } finally {
    if (fd !== 0) fs.closeSync(fd);
  }
}
function bundle(page, patch) {
  const sum = require("node:crypto")
    .createHash("sha256")
    .update(JSON.stringify([page, patch]))
    .digest("hex");
  return [page, patch, sum];
}
function load(file) {
  const text = get(file).trim();
  const data = JSON.parse(text);
  if (
    text !== JSON.stringify(data) ||
    !Array.isArray(data) ||
    data.length !== 3 ||
    data[2] !== bundle(data[0], data[1])[2]
  )
    throw Error();
  return data;
}
function n(s) {
  if (!/^[1-9][0-9]{0,12}$/.test(s)) throw Error();
  return Number(s);
}
function main(argv) {
  const [op, ...args] = argv;
  if (op === "publish" && args.length >= 1) {
    const { page, patch } = lib.publish(get(0), n(args[0]), args.slice(1));
    return bundle(page, patch);
  }
  if (
    op === "review" &&
    args.length === 5 &&
    args[4] === "--allow-local" &&
    ["wait", "amend"].includes(args[3])
  ) {
    const [page, patch] = load(args[0]);
    return lib.review(
      page,
      args[3] === "amend" ? patch : null,
      get(0),
      n(args[1]),
      n(args[2]),
      true,
    );
  }
  throw Error();
}
try {
  process.stdout.write(JSON.stringify(main(process.argv.slice(2))) + "\n");
} catch {
  process.stderr.write(
    "보류 · 입력 자료, 파일, 동의와 가격표 기한을 확인하세요.\n",
  );
  process.exitCode = 2;
}
