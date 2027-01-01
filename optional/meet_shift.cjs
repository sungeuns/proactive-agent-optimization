"use strict";
const { lab } = require("./postage_live.cjs"),
  { palette } = require("./pricewindow_live.cjs");
const { trial } = require("./meet_live.cjs");
if (require.main === module && process.argv[2] === "--lab")
  lab({ ...trial(1), palette }).catch((e) => {
    console.error(e);
    process.stdin.destroy();
    process.exitCode = 1;
  });
