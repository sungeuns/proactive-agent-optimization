"use strict";

// Compare server accounting to client socket writes, interleaving unrelated
// traffic on the same connection and using a fresh socket for another watch.
const assert = require("node:assert/strict");
const { Agent, request } = require("node:http");
const { gateway } = require("../optional/markup-live-browser.cjs");

async function check(home, observe) {
  const origin = new URL(home).origin;
  const agent = new Agent({ keepAlive: true, maxSockets: 1 });
  const url = home + "watch/direct/notice-0123456789abcdef.json";
  const tag = 'W/"' + "0".repeat(64) + '"';
  const received = [];
  const endpoint = async (route, body) => {
    assert.equal(route, "open");
    assert.deepEqual(body, { item: "단품" });
    return {};
  };
  endpoint.serve = ({ route, req, res, sentBytes }) => {
    assert.equal(route, "watch/direct/notice-0123456789abcdef.json");
    received.push(sentBytes);
    res.writeHead(req.headers["if-none-match"] ? 304 : 200).end();
  };
  function call(address, options = {}, data) {
    return new Promise((resolve, reject) => {
      const req = request(address, { agent, ...options });
      let socket, before;
      req.once("socket", (s) => {
        socket = s;
        before = s.bytesWritten;
      });
      req.once("error", reject);
      req.once("response", (res) => {
        res.once("error", reject);
        res.once("end", () =>
          resolve({
            status: res.statusCode,
            bytes: socket.bytesWritten - before,
            reused: req.reusedSocket,
          }),
        );
        res.resume();
      });
      req.end(data);
    });
  }
  try {
    assert.equal((await call(home)).status, 200);
    assert.equal((await call(url)).status, 410);
    await observe(endpoint, async (base) => {
      const a = await call(url);
      assert(a.reused);
      assert.equal(a.status, 200);
      assert.equal(a.bytes, received[0]);
      const post = await call(
        origin + base + "open",
        {
          method: "POST",
          headers: { Origin: origin, "Content-Type": "application/json" },
        },
        JSON.stringify({ item: "단품" }),
      );
      assert(post.reused);
      assert.equal(post.status, 200);
      const b = await call(url, { headers: { "If-None-Match": tag } });
      assert(b.reused);
      assert.equal(b.status, 304);
      assert.equal(b.bytes, received[1]);
      assert.equal(
        b.bytes - a.bytes,
        Buffer.byteLength("If-None-Match: " + tag + "\r\n"),
      );
      const c = await call(url, { agent: false });
      assert(!c.reused);
      assert.equal(c.status, 200);
      assert.equal(c.bytes, received[2]);
    });
    await observe(endpoint, async () => {
      const d = await call(url);
      assert(d.reused);
      assert.equal(d.status, 200);
      assert.equal(d.bytes, received[3]);
    });
    assert.equal(received.length, 4);
    console.log(
      "Request bytes match client writes across 304, POST and reused sockets",
      received,
    );
  } finally {
    agent.destroy();
  }
}
async function main() {
  await gateway(check, { measureRequests: true });
  // A GET payload would break the bodyless request accounting contract.
  await assert.rejects(
    gateway(
      async (home, observe) => {
        const handle = () => {};
        handle.serve = ({ res }) => res.end();
        await observe(
          handle,
          () =>
            new Promise((resolve, reject) => {
              const req = request(home + "watch/test/product", {
                agent: false,
                headers: { "Content-Length": 1 },
              });
              req.once("error", reject);
              req.once("response", (res) => {
                res.once("end", resolve);
                res.resume();
              });
              req.end("x");
            }),
        );
      },
      { measureRequests: true },
    ),
    assert.AssertionError,
  );
}
main().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
