// Offline framing and result checks. No OpenClaw installation or network required.
"use strict";
const assert = require("node:assert/strict");
const {
  commands,
  extract,
  maxBytes,
} = require("../optional/markup-channel-openclaw.cjs");

const line = (row) => Buffer.from(JSON.stringify(row) + "\n");
const stop = { stop: true };
const page = { html: "<p>배송비\n2,500원</p>", mode: "text" };

async function read(...chunks) {
  const rows = [];
  for await (const row of commands(chunks)) rows.push(row);
  return rows;
}

async function protocol() {
  const full = {
    html: "가".repeat(Math.floor(maxBytes / 3)) + "x".repeat(maxBytes % 3),
    mode: "markdown",
  };
  const wire = Buffer.concat([line(page), line(full), line(stop)]);
  const split = wire.indexOf("배송비") + 1;
  assert.deepEqual(await read(wire.subarray(0, split), wire.subarray(split)), [
    page,
    full,
    stop,
  ]);
  for (const invalid of [
    null,
    [],
    { stop: false },
    { ...stop, html: page.html },
    { ...page, url: "file:///tmp/" },
    { ...page, mode: "html" },
    { ...page, html: "" },
    { ...page, html: full.html + "x" },
    { ...page, html: "\ud800" },
  ])
    await assert.rejects(read(line(invalid), line(stop)));
  await assert.rejects(read(line(page)), /Missing stop/);
  await assert.rejects(read(line(stop).subarray(0, -1)), /Missing stop/);
  await assert.rejects(read(Buffer.from("{\n"), line(stop)));
  const malformed = line(page);
  malformed[malformed.indexOf("배송비")] = 0xff;
  await assert.rejects(read(malformed, line(stop)));
}

function results() {
  const url = "http://127.0.0.1:9999/product?sample=000001";
  const id = "0123456789abcdef";
  const body = "상품\n<<<중간 표시>>>\n97,500원";
  const wrapped =
    '<<<EXTERNAL_UNTRUSTED_CONTENT id="' +
    id +
    '">>>\nSource: Web Fetch\n---\n' +
    body +
    '\n<<<END_EXTERNAL_UNTRUSTED_CONTENT id="' +
    id +
    '">>>';
  const d = {
    status: 200,
    extractMode: "text",
    url,
    finalUrl: url,
    externalContent: { untrusted: true, wrapped: true },
    extractor: "readability",
    truncated: true,
    text: wrapped,
  };
  function result(overrides = {}, message = {}) {
    const details = { ...d, ...overrides };
    return {
      details,
      content: [{ text: JSON.stringify({ ...details, ...message }) }],
    };
  }
  const read = (r, gets = 1) => extract(r, "text", url, gets);
  assert.deepEqual(read(result()), {
    text: body,
    extractor: "readability",
    truncated: true,
    gets: 1,
  });
  for (const overrides of [
    { cached: true },
    { status: 404 },
    { finalUrl: url + "/other" },
    { url: url + "/other" },
    { extractMode: "markdown" },
    { externalContent: null },
    { truncated: 0 },
    { extractor: null },
    { text: body },
    { text: wrapped.replace(id, "1111111111111111") },
  ])
    assert.throws(() => read(result(overrides)));
  for (const message of [{ text: body }, { truncated: false }])
    assert.throws(() => read(result({}, message)));
  for (const gets of [0, 2]) assert.throws(() => read(result(), gets));
}

protocol()
  .then(() => {
    results();
    console.log("OpenClaw channel protocol and result checks passed.");
  })
  .catch((error) => {
    console.error(error);
    process.exitCode = 1;
  });
