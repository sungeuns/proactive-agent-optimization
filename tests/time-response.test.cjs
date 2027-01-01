"use strict";
const { test } = require("node:test"),
  assert = require("node:assert/strict");
const { choose, representation } = require("../tools/time_response.cjs");
const pages = { "notice.html": "html", "notice.md": "markdown" };
test("Explicit request with strictly greater Markdown preference", () => {
  for (const header of [
    "text/markdown, text/html;q=0.9, */*;q=0.1",
    "TEXT/MARKDOWN",
    "text/markdown; q=0.1,text/html;q=0,*/*;q=1",
  ]) {
    const res = choose(pages, header);
    assert.equal(res.status, 200);
    assert.equal(res.body, "markdown");
    assert.equal(res.headers["Content-Type"], "text/markdown; charset=utf-8");
  }
});
test("Ties, browser requests, and a missing header", () => {
  for (const header of [
    undefined,
    "text/*",
    "*/*",
    "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "text/markdown, text/html",
    "text/markdown;q=0, text/*;q=0.1",
  ]) {
    assert.equal(representation(header), "html");
    assert.equal(choose(pages, header).body, "html");
  }
});
test("Do not serve unaccepted or malformed representations", () => {
  for (const header of [
    "",
    0,
    false,
    null,
    'application/json;hint="a,text/markdown,b",text/html;q=0.5',
    "text/markdown;q=0",
    "text/html;q=0,*/*",
    "application/json",
    "text/html;q=2",
    "text/html;q=0.1234",
    "text/markdown;q=1.001",
    "text/html,text/html;q=0",
    "text/html;charset=x",
    "text/html".repeat(500),
  ]) {
    const res = choose(pages, header);
    assert.equal(res.status, 406);
    assert.equal(res.body, "");
  }
  for (const header of ["text/html", "text/markdown", "text/html;q=0"]) {
    const h = choose(pages, header).headers;
    assert.equal(h.Vary, "Accept");
    assert.equal(h["Cache-Control"], "no-store");
    assert.equal(h["X-Content-Type-Options"], "nosniff");
  }
});

test("Never serve an incomplete pair", () => {
  for (const pair of [
    null,
    {},
    { "notice.html": "html" },
    { ...pages, "notice.md": "  " },
    { ...pages, "notice.html": 0 },
  ])
    assert.throws(() => choose(pair, "text/html"), TypeError);
});
