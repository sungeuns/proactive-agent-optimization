"use strict";
// Offline contract checks for the same reader installed in the Chromium experiment.
const assert = require("node:assert/strict");
const { study, replica } = require("../optional/markup-origin-browser.cjs");
const { installWire } = require("../optional/markup-wire-agent.cjs");
const { digest } = require("../optional/markup-live-browser.cjs");
const sku = "LEAD-B";
const high = { sku, unit: 97500, shipping: 4000 };
const low = { ...high, shipping: 2500 };
const link = "notice-0123456789abcdef.json";
const home = "http://127.0.0.1:19999/lab/";
const marker = (value) => 'W/"' + digest(JSON.stringify(value)) + '"';
let queue = [];
global.location = new URL(home);
global.DOMParser = class {
  parseFromString(body) {
    assert.equal(body, "page");
    return {
      querySelector: () => null,
      querySelectorAll: () => [{ getAttribute: () => link }],
    };
  }
};
global.window = {
  readListing: (body, requested) => {
    assert.equal(body, "page");
    assert.equal(requested, sku);
    return high;
  },
};
global.fetch = async (url, options) => {
  const { path, tag = null, condition, body, status } = queue.shift();
  assert.equal(url.href, home + "watch/" + path);
  assert.deepEqual(
    options.headers,
    condition ? { "If-None-Match": condition } : {},
  );
  assert.equal(options.redirect, "error");
  assert.equal(options.credentials, "omit");
  return new Response(status === 304 ? null : body, {
    status,
    headers: {
      "Content-Type":
        (path.endsWith("product") ? "text/html" : "application/json") +
        "; charset=utf-8",
      ...(tag ? { ETag: tag } : {}),
    },
  });
};
installWire(study.methods);
const { observe, parse, validate } = window.wireReader;
async function run() {
  assert.deepEqual(parse(JSON.stringify(low), false), low);
  assert.equal(parse(JSON.stringify(low), true), null);
  assert.equal(parse(JSON.stringify({ ...low, asOf: 60 }), false), null);
  assert.equal(parse(JSON.stringify({ ...low, sku: "OTHER" }), false), null);
  assert.equal(study.productCode("split", 2, "L"), "H");
  assert.deepEqual(JSON.parse(replica("postage", 24, low, false)), high);
  assert.deepEqual(JSON.parse(replica("just", 2, low, true)), {
    ...high,
    asOf: 61,
  });
  assert.deepEqual(JSON.parse(replica("early", 1, high, false)), low);
  assert.deepEqual(JSON.parse(replica("proxy", 2, low, false)), high);
  for (const id of ["copy", "direct", "source"]) {
    const base = String.fromCharCode(97 + study.methods.indexOf(id)) + "/",
      path = base + link;
    queue = [{ path: base + "product", status: 200, body: "page" }];
    let { saved } = await observe(id, null, 0, 100000);
    assert.deepEqual(saved, {
      link,
      unit: high.unit,
      shipping: high.shipping,
      etag: null,
    });
    const tag = id === "direct" ? null : marker(high);
    queue = [{ path, tag, status: 200, body: JSON.stringify(high) }];
    const first = await observe(id, saved, 60, 100000);
    assert.deepEqual(first.saved, { ...saved, etag: tag });
    if (tag) {
      queue = [{ path, condition: tag, tag, status: 304 }];
      const second = await observe(id, first.saved, 120, 100000);
      assert.equal(second.seen.source, "cached");
      assert.deepEqual(second.saved, first.saved);
      queue = [{ path, condition: tag, tag: marker(low), status: 304 }];
      await assert.rejects(observe(id, first.saved, 120, 100000));
      queue = [
        { path, condition: tag, status: 200, body: JSON.stringify(low) },
      ];
      await assert.rejects(observe(id, first.saved, 120, 100000));
    }
    queue = [
      {
        path,
        condition: tag,
        tag: tag && marker(low),
        status: 200,
        body: JSON.stringify(low),
      },
    ];
    const changed = await observe(id, first.saved, 180, 100000);
    assert.deepEqual(changed.seen, {
      unit: low.unit,
      shipping: low.shipping,
      source: "notice",
    });
    queue = [
      { path, condition: changed.saved.etag, status: 404, body: "missing" },
      { path: base + "product", status: 200, body: "page" },
    ];
    const missing = await observe(id, changed.saved, 240, 100000);
    assert.equal(missing.saved.etag, null);
    assert.equal(missing.seen.source, "missing");
    assert.throws(() =>
      validate(id, { ...saved, link: null, etag: marker(high) }),
    );
    assert.equal(queue.length, 0);
  }
  console.log(
    "Verified compact origin price parsing, validator boundaries and product fallback.",
  );
}
run().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
