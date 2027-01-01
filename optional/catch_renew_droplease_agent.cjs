"use strict";
// Child process. Only the local merchant socket can supply a quote.
const http = require("node:http");
const assert = require("node:assert/strict");
const { act } = require("../tools/offerwatch_renew_droplease.cjs");
const fs = require("node:fs");
const file = process.argv[2];
function readBack() {
  return {
    ...act(file, "view"),
    html: fs.readFileSync(file + ".html", "utf8"),
  };
}
const send = (op, body = {}) => process.send({ op, at: Date.now(), ...body });
function connect(port, probe) {
  const req = http.get(
    { host: "127.0.0.1", port, path: "/quote", agent: false },
    (res) => {
      assert(!probe);
      assert.equal(res.statusCode, 200);
      let line = "",
        done = false;
      res.setEncoding("utf8");
      res.on("data", (chunk) => {
        line += chunk;
        if (!line.endsWith("\n")) return;
        assert(!done);
        const { p, html } = JSON.parse(line);
        const result = act(file, "quote", p);
        assert.deepEqual(result.watch.offer, p);
        done = true;
        fs.writeFileSync(file + ".html", html, { mode: 0o600 });
        send("received", { ...result, html });
      });
      res.once("aborted", () => {
        assert(done);
        send("offline", readBack());
      });
      res.on("error", (err) => assert.equal(err.code, "ECONNRESET"));
    },
  );
  req.once("error", (err) => {
    assert(probe);
    assert.equal(err.code, "ECONNREFUSED");
    send("failed", { error: err.code });
  });
}
process.on("message", (m) => {
  if (m.op === "enroll")
    send(
      "registered",
      act(file, "enroll", { cap: 110000, version: m.version }),
    );
  else if (m.op === "restore") send("loaded", readBack());
  else if (m.op === "close") process.exit(0);
  else {
    assert(["connect", "probe"].includes(m.op));
    connect(m.port, m.op === "probe");
  }
});
