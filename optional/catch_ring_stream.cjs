"use strict";
// Local-only subscription. A fresh process resumes from the last committed event.
const fs = require("node:fs");
const assert = require("node:assert/strict");
const { execFileSync } = require("node:child_process");
const [port, dir, python] = process.argv.slice(2);
assert.ok(/^\d{4,5}$/.test(port) && +port > 1023 && +port <= 65535);
assert.ok(!process.env.NODE_OPTIONS && !process.env.NODE_USE_ENV_PROXY);
const cursor = dir + "/cursor";
let last = fs.existsSync(cursor) ? Number(fs.readFileSync(cursor, "ascii")) : 0;
assert.ok(Number.isInteger(last) && last >= 0 && last < 5);
const stream = new EventSource("http://127.0.0.1:" + port + "/events/" + last);
stream.onmessage = (event) => {
  const received = Number(process.hrtime.bigint() / 1000n);
  assert.equal(event.lastEventId, String(last + 1));
  const result = execFileSync(
    python,
    [
      "-B",
      "-c",
      "from optional.catch_ring_stream import wake; wake()",
      port,
      dir,
    ],
    {
      input: JSON.stringify([received, event.data]),
      encoding: "utf8",
      timeout: 3000,
      stdio: ["pipe", "pipe", "inherit"],
    },
  );
  fs.writeFileSync(cursor, String(++last), { mode: 0o600 });
  if (result.trim() === "done") {
    stream.close();
    process.exit(0);
  }
  assert.equal(result.trim(), "wait");
};
stream.onerror = () => {
  stream.close();
  process.exit(2);
};
