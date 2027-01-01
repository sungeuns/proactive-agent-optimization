"use strict";
// Trusted local lab files. Public packets and private bookmarks have separate commands.
const fs = require("node:fs"),
  core = require("./offerwatch_renew_encore.js");
const check = (ok) => {
  if (!ok) throw Error("hold");
};
function load(file, privateFile = false) {
  const fd = fs.openSync(
    file,
    fs.constants.O_RDONLY | fs.constants.O_NOFOLLOW | fs.constants.O_NONBLOCK,
  );
  try {
    const before = fs.fstatSync(fd);
    check(before.isFile() && before.size > 0 && before.size <= 8388608);
    if (privateFile)
      check(
        before.nlink === 1 &&
          before.uid === process.getuid() &&
          (before.mode & 0o777) === 0o600,
      );
    const raw = fs.readFileSync(fd);
    check(
      raw.length === before.size && fs.fstatSync(fd).ctimeMs === before.ctimeMs,
    );
    return raw.toString("utf8");
  } finally {
    fs.closeSync(fd);
  }
}
function run(args) {
  const [cmd, file, extra, a, b, c] = args;
  if (cmd === "publish") {
    check(args.length === 4 && ["json", "html"].includes(a));
    const s = core.series(load(file));
    check(extra === "latest" || /^[1-9]\d{0,4}$/.test(extra));
    return core.serialize(
      core.publish(s, extra === "latest" ? s.rounds : Number(extra)),
      a === "html",
    );
  }
  const packet = core.read(load(file));
  if (cmd === "remember") {
    check(args.length === 4 && a === "--shown");
    return JSON.stringify(core.remember(packet, load(extra, true)));
  }
  const book = JSON.parse(load(extra, true));
  if (cmd === "review") {
    check(args.length === 3);
    return JSON.stringify({
      mode: "offline_replay",
      revision: packet.round,
      items: core.review(packet, book),
    });
  }
  check(
    cmd === "confirm" &&
      args.length === 6 &&
      c === "--shown" &&
      ["1", "2"].includes(b),
  );
  return JSON.stringify(core.confirm(packet, book, a, Number(b)));
}
if (require.main === module) {
  try {
    process.stdout.write(run(process.argv.slice(2)));
  } catch {
    process.stderr.write("hold\n");
    process.exitCode = 2;
  }
} else module.exports = run;
