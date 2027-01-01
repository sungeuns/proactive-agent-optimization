"use strict";

// Default checks run without sockets. --live also repeats the measurement.
const assert = require("node:assert/strict");
const { createHash } = require("node:crypto");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const { gunzipSync } = require("node:zlib");
const { measure, transfer } = require("../optional/markup-origin-h2.cjs");
const read = (path) => readFileSync(join(__dirname, "..", path));
const sha = (bytes) => createHash("sha256").update(bytes).digest("hex");

function representations() {
  let tag;
  for (let i = 1; i <= 24; i++) {
    const raw = JSON.stringify({
      sku: "LEAD-B",
      unit: i < 24 ? 97500 : 96000,
      shipping: 4000,
    });
    const current = 'W/"' + sha(raw) + '"';
    for (const conditional of [false, true]) {
      const request = conditional && tag ? { "if-none-match": tag } : {};
      const { headers, payload } = transfer(i, conditional, request);
      const match = conditional && i > 1 && i < 24;
      assert.equal(headers[":status"], match ? 304 : 200);
      assert.equal(headers.etag, conditional ? current : undefined);
      assert.equal(Date.parse(headers.date), Date.UTC(2027, 0, 1) + i * 60000);
      assert.equal(headers["cache-control"], "no-cache");
      assert.equal(headers.vary, "Accept-Encoding");
      if (match) {
        assert.equal(payload, null);
        assert(!("content-length" in headers || "content-encoding" in headers));
      } else {
        assert.equal(headers["content-encoding"], "gzip");
        assert.equal(headers["content-length"], String(payload.length));
        assert.equal(gunzipSync(payload).toString("utf8"), raw);
      }
    }
    tag = current;
  }
}

function audit(data) {
  assert.equal(
    data.plan_sha256,
    sha(read("research/markup-origin-h2-plan.ko.md")),
  );
  assert.equal(data.runs, 2);
  for (const name of ["node", "nghttp2", "zlib"])
    assert.match(data[name], /^\d+\.\d+\./);
  for (const table of ["default", "zero"]) {
    const series = data.profiles[table];
    const settings = table === "default" ? [42, 18] : [48, 24];
    for (const connection of ["continuous", "restart"]) {
      const pair = series[connection];
      for (const method of ["direct", "source"]) {
        const row = pair[method];
        assert.deepEqual(
          row.setup,
          connection === "restart" ? [settings, settings] : [settings],
        );
        assert.equal(row.visits.length, 24);
        assert.equal(row.notModified, method === "source" ? 22 : 0);
        for (const entry of row.visits) {
          assert.equal(entry.length, 2);
          assert(entry.every((n) => Number.isSafeInteger(n) && n > 0));
        }
        const sum = (which) => row.visits.reduce((s, r) => s + r[which], 0);
        assert.equal(row.request, sum(0));
        assert.equal(row.response, sum(1));
        assert.equal(row.total, sum(0) + sum(1));
        assert.equal(
          row.connected,
          row.total + row.setup.flat().reduce((a, b) => a + b, 0),
        );
        assert.deepEqual(
          row.visits.slice(0, 23),
          series.continuous[method].visits.slice(0, 23),
        );
      }
      assert.equal(pair.source.visits[0][0], pair.direct.visits[0][0]);
      assert.equal(pair.source.gzip * 12, pair.direct.gzip);
      assert(pair.source.gzip > 0 && pair.direct.gzip < pair.direct.response);
    }
  }
}

async function main() {
  assert(
    process.argv.length === 2 ||
      (process.argv.length === 3 && process.argv[2] === "--live"),
  );
  representations();
  const saved = JSON.parse(read("results/measured/markup-origin-h2.json"));
  audit(saved);
  // Recheck the published result on other CI builds without assuming that
  // their HPACK encoder or gzip library emits this same number of bytes.
  for (const table of ["default", "zero"]) {
    for (const scenario of ["continuous", "restart"]) {
      const { direct, source } = saved.profiles[table][scenario];
      assert.equal(direct.gzip, 1560);
      assert.equal(source.gzip, 130);
      for (let i = 1; i <= 23; i++)
        assert.equal(source.visits[i][0] - direct.visits[i][0], 52);
      assert.equal(
        direct.response - source.response,
        table === "default" ? 534 : 1172,
      );
      assert.equal(source.total - direct.total, table === "default" ? 662 : 24);
    }
  }
  if (process.argv[2] === "--live") {
    const fresh = await measure();
    audit(fresh);
    if (["node", "nghttp2", "zlib"].every((k) => saved[k] === fresh[k])) {
      assert.deepEqual(fresh, saved);
      console.log("Fresh HTTP/2 counters match every archived visit.");
    } else
      console.log(
        "Different runtime. Fresh HTTP/2 measurement checked separately.",
      );
  }
  console.log(
    "Verified 192 HTTP/2 exchanges, setup costs, conditional payloads and response vs two-way rankings.",
  );
}
main().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
