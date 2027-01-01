"use strict";
// Single-owner, single-shop offline experiment. All files must be in a
// dedicated private local directory. Never accept a command from the seller.
const fs = require("node:fs");
const path = require("node:path");
const crypto = require("node:crypto");
const inbox = require("./offerwatch_renew_inbox.js");
function need(ok) {
  if (!ok) throw Error("hold");
}
function guard(dir) {
  const s = fs.lstatSync(dir);
  need(
    path.isAbsolute(dir) &&
      path.resolve(dir) === dir &&
      fs.realpathSync(dir) === dir &&
      s.isDirectory() &&
      s.uid === process.getuid() &&
      !(s.mode & 0o077),
  );
}
function read(dir, name, privateInput = false) {
  const fd = fs.openSync(
    path.join(dir, name),
    fs.constants.O_RDONLY | fs.constants.O_NOFOLLOW | fs.constants.O_NONBLOCK,
  );
  try {
    const s = fs.fstatSync(fd);
    need(
      s.isFile() &&
        s.size > 0 &&
        s.size <= 524288 &&
        s.uid === process.getuid() &&
        s.nlink === 1 &&
        !(s.mode & (privateInput ? 0o077 : 0o022)),
    );
    const bytes = Buffer.alloc(s.size);
    need(
      fs.readSync(fd, bytes, 0, s.size, 0) === s.size &&
        fs.fstatSync(fd).size === s.size,
    );
    return new TextDecoder("utf-8", { fatal: true }).decode(bytes);
  } finally {
    fs.closeSync(fd);
  }
}
const hash = (s) => crypto.createHash("sha256").update(s).digest("hex");
function inspect(dir, at) {
  need(read(dir, "enabled", true) === "on\n");
  const raw = read(dir, "public.json").trim(),
    data = JSON.parse(raw);
  need(
    Array.isArray(data) && data.length === 3 && raw === JSON.stringify(data),
  );
  const [page, patch, sum] = data;
  need(sum === hash(JSON.stringify([page, patch])));
  const watch = read(dir, "watch.csv", true);
  const info = inbox.review(page, patch, watch, at, 5, true);
  return {
    at,
    mode: "review",
    source: sum,
    check: info.check,
    revision: info.revision,
    until: info.until,
  };
}
function tick(dir, clock = Date.now) {
  guard(dir);
  const at = clock(),
    hold = { at, mode: "hold", check: [] };
  let view = hold;
  try {
    const first = inspect(dir, at);
    const second = inspect(dir, at);
    if (
      JSON.stringify(first) === JSON.stringify(second) &&
      clock() < first.until
    )
      view = first;
  } catch {}
  const tmp = path.join(dir, "." + crypto.randomUUID());
  fs.writeFileSync(tmp, JSON.stringify(view) + "\n", {
    flag: "wx",
    mode: 0o600,
  });
  fs.renameSync(tmp, path.join(dir, "review.json"));
  return view;
}
module.exports = { tick };
if (require.main === module) {
  try {
    need(process.argv.length === 3);
    tick(process.argv[2]);
    process.stdout.write("NO_REPLY\n");
  } catch {
    process.exitCode = 2;
  }
}
