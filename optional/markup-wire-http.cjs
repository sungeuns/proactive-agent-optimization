"use strict";

const assert = require("node:assert/strict");
const { gzipSync } = require("node:zlib");
const { digest } = require("./markup-live-browser.cjs");

// Fixed lab protocol. Every successful representation is gzipped. A returning
// watch may supply exactly one previously issued weak entity tag.
function send({ req, res }, status, kind, body, tagged) {
  assert(status === 200 || status === 404);
  assert(kind === "product" || kind === "notice");
  assert.equal(typeof body, "string");
  assert.equal(typeof tagged, "boolean");
  assert.equal(req.method, "GET");
  const gzip = (req.headers["accept-encoding"] ?? "")
    .split(",")
    .map((s) => s.trim())
    .filter((s) => /^gzip\b/i.test(s));
  assert.equal(gzip.length, 1);
  const match = /^gzip(?:\s*;\s*q=(0(?:\.\d{0,3})?|1(?:\.0{0,3})?))?$/i.exec(
    gzip[0],
  );
  assert(match && Number(match[1] ?? 1) > 0);
  const condition = req.headers["if-none-match"] ?? null;
  if (condition !== null) {
    assert(tagged);
    assert.match(condition, /^W\/"[a-f0-9]{64}"$/);
  }
  const sha = digest(body);
  const etag = tagged && status === 200 ? 'W/"' + sha + '"' : null;
  const socket = res.socket;
  const before = socket.bytesWritten;
  res.setHeader("Cache-Control", "no-cache");
  res.setHeader("Vary", "Accept-Encoding");
  if (etag) res.setHeader("ETag", etag);
  let raw = 0,
    zip = 0;
  if (etag && etag === condition) {
    status = 304;
    res.writeHead(status).end();
  } else {
    const data = gzipSync(body);
    raw = Buffer.byteLength(body);
    zip = data.length;
    const type = kind === "product" ? "text/html" : "application/json";
    res.setHeader("Content-Type", type + "; charset=utf-8");
    res.setHeader("Content-Encoding", "gzip");
    res.setHeader("Content-Length", zip);
    res.writeHead(status).end(data);
  }
  // This synchronous interval includes the response line and HTTP headers.
  // No other request writes to this socket until end() returns.
  const wire = socket.bytesWritten - before;
  assert(Number.isSafeInteger(wire) && wire > zip);
  return { status, raw, zip, wire, sha, condition, etag };
}

module.exports = { send };
