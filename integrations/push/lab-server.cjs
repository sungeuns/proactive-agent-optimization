"use strict";
// Only the synthetic driver invokes this entry. It cannot connect to an external host.
const { start } = require("./server.cjs");
const { number } = require("./state.cjs");
const port = number(process.env.OW_LAB_PORT, 1024, 65535);
start(process.env, (url, init) =>
  fetch("http://127.0.0.1:" + port + new URL(url).pathname, init),
).catch(() => {
  console.error("Lab server unavailable");
  process.exitCode = 1;
});
