"use strict";
const http = require("node:http");
const assert = require("node:assert/strict");
const { act } = require("../tools/offerwatch_renew_dropstart.cjs");
const file = process.argv[2];
const send = (op, data = {}) => process.send({ op, at: Date.now(), ...data });
function connect(port, op) {
  const req = http.get(
    { host: "127.0.0.1", port, path: "/" + op, agent: false },
    (res) => {
      assert.notEqual(op, "probe");
      assert.equal(res.statusCode, 200);
      let line = "",
        done = false;
      res.setEncoding("utf8");
      res.on("data", (chunk) => {
        line += chunk;
        if (!line.endsWith("\n")) return;
        assert(!done);
        const result = act(file, op, JSON.parse(line));
        done = true;
        send(op, { result });
      });
      if (op === "plan")
        res.once("aborted", () => {
          assert(done);
          send("offline");
        });
      res.on("error", (err) => assert.equal(err.code, "ECONNRESET"));
    },
  );
  req.once("error", (err) => {
    assert.equal(op, "probe");
    assert.equal(err.code, "ECONNREFUSED");
    send("failed", { error: err.code });
  });
}
process.on("message", (m) => {
  if (m.op === "enroll")
    send(m.op, { result: act(file, "enroll", { cap: 110000 }) });
  else if (m.op === "close") process.exit(0);
  else if (m.op === "timer") {
    const receipt = act(file, "timer");
    assert.equal(receipt.status, "armed");
    const wake = () => {
      const sleep = receipt.wake - Date.now();
      if (sleep > 0) setTimeout(wake, sleep);
      else send("alarm", { wake: receipt.wake, result: act(file, "alarm") });
    };
    wake();
  } else {
    assert(["plan", "cart", "probe"].includes(m.op));
    connect(m.port, m.op);
  }
});
