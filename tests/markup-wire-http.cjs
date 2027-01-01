"use strict";

// Real HTTP/1.1, including reused connections, with neither Chromium nor Woo.
const assert = require("node:assert/strict");
const { Agent, request } = require("node:http");
const { gunzipSync } = require("node:zlib");
const {
  digest,
  gateway,
  gate,
} = require("../optional/markup-live-browser.cjs");
const { send } = require("../optional/markup-wire-http.cjs");

function invalid() {
  const reject = (enc, condition, tagged = true) => {
    const headers = { "accept-encoding": enc, "if-none-match": condition };
    const req = { method: "GET", headers };
    assert.throws(
      () => send({ req }, 200, "product", "상품", tagged),
      assert.AssertionError,
    );
  };
  for (const enc of [
    undefined,
    "br",
    "gzip;q=0, br",
    "gzip;q=0.000",
    "gzip;q=1.1",
    "gzip, gzip",
    "somethinggzip",
  ])
    reject(enc);
  const tag = 'W/"' + "a".repeat(64) + '"';
  for (const bad of ["*", "", tag.slice(2), tag + ", " + tag, 'W/"bad"'])
    reject("gzip", bad);
  reject("gzip", tag, false);
}

async function check(home, observe) {
  const agent = new Agent({ keepAlive: true, maxSockets: 1 });
  function fetch(url, headers = {}, method = "GET") {
    return new Promise((resolve, reject) => {
      const get = request(url, {
        agent,
        method,
        headers: { "accept-encoding": "br, gzip;q=0.8", ...headers },
      });
      let before;
      get.once("socket", (socket) => (before = socket.bytesRead));
      get.once("error", reject);
      get.once("response", async (res) => {
        try {
          const socket = res.socket;
          const chunks = [];
          for await (const chunk of res) chunks.push(chunk);
          resolve({
            status: res.statusCode,
            headers: res.headers,
            data: Buffer.concat(chunks),
            wire: socket.bytesRead - before,
            reused: get.reusedSocket,
          });
        } catch (error) {
          reject(error);
        }
      });
      get.end();
    });
  }
  const product = home + "watch/a/product";
  const notice = home + "watch/a/n.json";
  const origin = new URL(home).origin;
  const html = "<!doctype html><p>상품 배송비 4,000원</p>";
  const json = JSON.stringify({ shipping: 4000 });
  const missing = JSON.stringify({ missing: true });
  const entries = [];
  const endpoint = gate({
    out: { revoked: false, requested: {} },
    pages: { plain: html },
  });
  let payload = html;
  endpoint.serve = (ctx) => {
    assert(endpoint.elapsed() >= 0);
    const options = {
      "watch/a/product": [200, "product", payload, true],
      "watch/a/n.json": [200, "notice", json, false],
      "watch/a/missing": [404, "notice", missing, true],
    };
    entries.push(send(ctx, ...options[ctx.route]));
  };
  async function compare(url, status, body, condition, tagged = true) {
    const reply = await fetch(
      url,
      condition ? { "If-None-Match": condition } : {},
    );
    assert.equal(reply.status, status);
    assert(reply.reused);
    assert.equal(reply.headers["cache-control"], "no-cache");
    assert(
      reply.headers["content-security-policy"].includes("default-src 'none'"),
    );
    assert.equal(reply.headers.vary, "Accept-Encoding");
    const sha = digest(body);
    const etag = tagged && status !== 404 ? 'W/"' + sha + '"' : null;
    assert.equal(reply.headers.etag ?? null, etag);
    if (status === 304) {
      assert.equal(reply.data.length, 0);
      assert.equal(reply.headers["content-length"], undefined);
    } else {
      const type = url === product ? "text/html" : "application/json";
      assert.equal(reply.headers["content-type"], type + "; charset=utf-8");
      assert.equal(reply.headers["content-encoding"], "gzip");
      assert.equal(reply.headers["content-length"], String(reply.data.length));
      assert.equal(gunzipSync(reply.data).toString(), body);
    }
    assert.deepEqual(entries.at(-1), {
      status,
      raw: status === 304 ? 0 : Buffer.byteLength(body),
      zip: reply.data.length,
      wire: reply.wire,
      sha,
      condition: condition ?? null,
      etag,
    });
    return etag;
  }
  try {
    assert.throws(() => endpoint.elapsed(), assert.AssertionError);
    assert.equal((await fetch(product)).status, 410);
    await observe(
      async () => assert.fail("Unexpected fallback"),
      async () => {
        assert.equal((await fetch(product)).status, 410);
      },
    );
    await endpoint("open", {});
    let tag;
    const first = await observe(endpoint, async (base) => {
      assert.equal((await fetch(product, {}, "POST")).status, 410);
      assert.equal(
        (await fetch(product, { Host: "other.invalid" })).status,
        410,
      );
      assert.equal(
        (await fetch(origin + base + "watch/a/product")).status,
        410,
      );
      assert.equal(
        (await fetch(origin + base + "page/plain")).data.toString(),
        html,
      );
      tag = await compare(product, 200, html);
      await compare(notice, 200, json, null, false);
      await compare(home + "watch/a/missing", 404, missing, tag);
    });
    assert.equal((await fetch(product)).status, 410);
    await observe(endpoint, async (base) => {
      assert.notEqual(base, first.base);
      assert.equal(
        (await fetch(origin + first.base + "page/plain")).status,
        410,
      );
      await compare(product, 304, html, tag);
      payload = html.replace("4,000", "2,500");
      const updated = await compare(product, 200, payload, tag);
      assert.notEqual(tag, updated);
    });
    assert.equal(entries.length, 5);
    console.log(
      "HTTP response bytes verified (status, gzip, response)",
      entries.map((e) => [e.status, e.zip, e.wire]),
    );
  } finally {
    agent.destroy();
  }
}
invalid();
gateway(check).catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
