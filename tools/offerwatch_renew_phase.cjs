"use strict";
const fs = require("node:fs"),
  model = require("./offerwatch_renew_phase_estimate.js");
try {
  const [, , file, ms] = process.argv;
  if (process.argv.length !== 4 || !/^(0|[1-9]\d{0,3})$/.test(ms))
    throw new Error();
  const fd = fs.openSync(file, fs.constants.O_RDONLY | fs.constants.O_NONBLOCK);
  try {
    const info = fs.fstatSync(fd);
    if (!info.isFile() || info.size > 131072) throw new Error();
    const buf = Buffer.alloc(info.size);
    if (fs.readSync(fd, buf) !== buf.length || fs.readSync(fd, Buffer.alloc(1)))
      throw new Error();
    const text = new TextDecoder("utf-8", { fatal: true }).decode(buf);
    console.log(JSON.stringify(model.compare(text, Number(ms))));
  } finally {
    fs.closeSync(fd);
  }
} catch {
  console.error("Use a timing CSV and a wait from 0 to 1999 milliseconds.");
  process.exitCode = 2;
}
