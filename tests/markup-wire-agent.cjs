"use strict";

// Exercise the same functions installed into isolated browser pages. No network.
const assert = require("node:assert/strict");
const { installWire } = require("../optional/markup-wire-agent.cjs");
const { compact, plans } = require("../optional/markup-wire-browser.cjs");
const { presets } = require("../optional/markup-live-browser.cjs");
const link = "notice-0123456789abcdef.json";
const mock = (hrefs, hasBase = false) => ({
  querySelectorAll(selector) {
    assert.equal(
      selector,
      'head link[rel~="describedby"][type="application/json"]',
    );
    return hrefs.map((href) => ({
      getAttribute(name) {
        assert.equal(name, "href");
        return href;
      },
    }));
  },
  querySelector(selector) {
    assert.equal(selector, "base[href]");
    return hasBase;
  },
});
const saved = { unit: 97500, shipping: 4000, link, etag: null };
const price = (code) => ({
  unit: presets[code][0],
  shipping: presets[code][1],
});
const root = "http://127.0.0.1:8745/test/";
global.location = new URL(root);
let full, queue;
global.window = {
  readListing(text, sku) {
    assert.equal(sku, "LEAD-B");
    assert.equal(text, "listing");
    return full;
  },
};
global.fetch = async (address, options) => {
  assert.equal(options.credentials, "omit");
  assert.equal(options.redirect, "error");
  assert.equal(options.cache, "no-store");
  const { path, body, status, header, etag } = queue.shift();
  assert.equal(address.href, root + "watch/" + path);
  assert.deepEqual(options.headers, header ?? {});
  return new Response(status === 304 ? null : body, {
    status,
    headers: {
      "Content-Type":
        (path.endsWith("product") ? "text/html" : "application/json") +
        "; charset=utf-8",
      ...(etag ? { ETag: etag } : {}),
    },
  });
};
installWire();
const { observe, parse, discover, validate } = window.wireReader;
assert.equal(discover(mock([link])), link);
assert.equal(discover(mock([link], true)), null);
for (const links of [
  [],
  [link, link],
  ["../" + link],
  ["/" + link],
  ["//example.invalid/" + link],
  [link + "?"],
  [link + "#x"],
  ["notice-0123.json"],
  [null],
]) {
  assert.equal(discover(mock(links)), null);
  if (links.length === 1 && links[0] !== null)
    assert.throws(() => validate("fresh", { ...saved, link: links[0] }));
}
const canonical = compact("unit", 2, price("P")).body;
assert.deepEqual(parse(canonical), {
  sku: "LEAD-B",
  unit: 96000,
  shipping: 4000,
  asOf: 120,
});
for (const body of [
  "",
  "null",
  canonical.replace("96000", "0"),
  canonical.replace("96000", '"96000"'),
  canonical.replace("120", "-1"),
  canonical.replace("4000", "2.2"),
  canonical.replace("LEAD-B", "LEAD-C"),
  canonical.replace("{", '{"unit":1,'),
  canonical + "x",
]) {
  assert.equal(parse(body), null);
}
async function test() {
  global.DOMParser = class {
    parseFromString() {
      return mock([link]);
    }
  };
  for (const id of ["link", "fresh", "confirm", "full"]) {
    full = price("H");
    queue = [{ path: id + "/product", body: "listing", status: 200 }];
    const enrolled = await observe(id, null, 0, 100000);
    assert.deepEqual(enrolled.saved, {
      ...saved,
      link: id === "full" ? null : link,
    });
    assert.equal(queue.length, 0);
  }
  for (const [name, step, id, reason, seen] of [
    ["old", 2, "link", "notice", "H"],
    ["old", 2, "fresh", "age", "L"],
    ["future", 2, "confirm", "age", "L"],
    ["just", 2, "fresh", "notice", "H"],
    ["restamp", 2, "confirm", "notice", "H"],
    ["missing", 2, "link", "missing", "P"],
    ["wrong", 2, "fresh", "invalid", "L"],
    ["phantom", 1, "fresh", "notice", "L"],
    ["phantom", 1, "confirm", "confirm", "H"],
    ["unit", 2, "confirm", "confirm", "P"],
  ]) {
    full = price(plans[name][step]);
    queue = [{ path: id + "/" + link, ...compact(name, step, full) }];
    if (reason !== "notice")
      queue.push({ path: id + "/product", body: "listing", status: 200 });
    const observed = await observe(id, saved, step * 60, 100000);
    assert.deepEqual(observed.seen, { ...price(seen), source: reason });
    assert.equal(queue.length, 0);
  }
  const etag = 'W/"' + "0".repeat(64) + '"';
  const old = { ...saved, link: null, etag };
  const cached = {
    path: "tag/product",
    status: 304,
    etag,
    header: { "If-None-Match": etag },
  };
  queue = [cached];
  assert.deepEqual((await observe("tag", old, 60, 100000)).seen, {
    ...price("H"),
    source: "cached",
  });
  queue = [{ ...cached, etag: etag.replaceAll("0", "1") }];
  await assert.rejects(observe("tag", old, 60, 100000));
  assert.throws(() => validate("tag", { ...old, etag: "" }));
  assert.throws(() => validate("full", saved));
  assert.throws(() => validate("link", { ...saved, shipping: null }));
  console.log(
    "Discovery, age, re-stamping, missing data, phantom price and conditional requests verified.",
  );
}
test().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
