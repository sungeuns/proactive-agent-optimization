"use strict";
const assert = require("node:assert/strict");
const http = require("node:http");
const { gzipSync, gunzipSync } = require("node:zlib");
const api = require("../tools/pricewindow_agent.cjs");
const gzip = (s) => gzipSync(s, { level: 6 });
const scope = { store: "panel", country: "MY", currency: "MYR", edition: "nov" };
const host = "127.0.0.1";

async function transfer(server, day, sample, manifest, mode) {
  const isRange = ["part", "ignored"].includes(mode);
  const headers = api.requestHeaders(manifest, isRange);
  const port = server.address().port;
  const status = mode === "part" ? 206 : 200;
  server.once("request", (req, res) => {
    assert.equal(req.method, "GET");
    assert.equal(req.headers.range, isRange ? "bytes=0-" + (manifest.head - 1) : undefined);
    const payload =
      status === 206 ? sample.subarray(0, Number(req.headers.range.split("-")[1]) + 1) : sample;
    res.sendDate = false;
    res.statusCode = status;
    res.setHeader("Content-Type", "application/octet-stream");
    res.setHeader("Content-Length", payload.length);
    res.setHeader("Accept-Ranges", "bytes");
    if (status === 206)
      res.setHeader("Content-Range", req.headers.range.replace("=", " ") + "/" + manifest.bytes);
    res.end(payload);
  });
  return new Promise((resolve, reject) => {
    const req = http.get({ host, port, path: "/p/" + day, agent: false, headers }, (res) => {
      const socket = res.socket,
        chunks = [];
      res.on("data", (buf) => chunks.push(buf));
      res.on("error", reject);
      res.on("end", () => {
        const body = Buffer.concat(chunks);
        assert.equal(res.statusCode, status);
        assert.equal(+res.headers["content-length"], body.length);
        assert.deepEqual(body, status === 206 ? sample.subarray(0, manifest.head) : sample);
        const stats = {
          status,
          body: body.length,
          request: socket.bytesWritten,
          response: socket.bytesRead - body.length,
        };
        resolve({ body, stats, headers: res.headers, status });
      });
    });
    req.on("error", reject);
  });
}

const visits = [1, 3, 7];
async function run(server, days) {
  const market = days.map((prices, step) => ({
    step,
    observedAt: step * 100,
    validUntil: step * 100 + 100,
    prices,
  }));
  const rows = days.map((x) => new Map(x));
  const active = Object.fromEntries(visits.map((g) => [g, new Set(rows[15].keys())]));
  const counters = [];
  const watches = new Map();
  for (let day = 16; day <= 29; day++) {
    const snapshots = market.slice(day - 14, day + 1);
    const bundle = api.bundle(scope, snapshots, true);
    const { body, manifest: m } = bundle;
    const common = api.build(scope, snapshots, true);
    const commonBody = gzip(common.below);
    assert.equal(commonBody.length, bundle.commonBytes);
    assert.equal(body.length, m.bytes);
    const head = body.subarray(0, m.head);
    const front = JSON.parse(gunzipSync(head));
    const rest = JSON.parse(gunzipSync(body.subarray(m.head)));
    const high = new Map();
    for (const s of snapshots.slice(0, -1))
      for (const [id, p] of s.prices) high.set(id, Math.max(high.get(id) || 0, +p));
    const expected = days[day].filter(([id, p]) => +p < high.get(id));
    const previous = rows[day - 1];
    const eligible = ([id, p]) => !previous.has(id) || +p < +previous.get(id);
    assert.deepEqual(front.prices, expected.filter(eligible));
    assert.deepEqual(
      rest,
      expected.filter((x) => !eligible(x)),
    );
    const { prices, ...meta } = JSON.parse(common.below);
    assert.deepEqual(prices, expected);
    const html = gzip(
      "<table><caption>" +
        JSON.stringify(meta) +
        "</caption>" +
        expected.map(([id, p]) => "<tr><td>" + id + "</td><td>" + p + "</td></tr>").join("") +
        "</table>",
    );
    const stats = {},
      tables = {};
    for (const [name, sample] of Object.entries({
      common: commonBody,
      html,
      whole: body,
      part: body,
      ignored: body,
    })) {
      const reply = await transfer(server, day, sample, m, name);
      stats[name] = reply.stats;
      if (name === "html") {
        const text = gunzipSync(reply.body).toString();
        assert.deepEqual(JSON.parse(text.match(/<caption>(.*?)<\/caption>/)[1]), meta);
        assert.deepEqual(
          Array.from(text.matchAll(/<tr><td>([^<]+)<\/td><td>([\d.]+)<\/td><\/tr>/g), (r) =>
            r.slice(1),
          ),
          expected,
        );
      } else if (name === "common") assert.equal(gunzipSync(reply.body).toString(), common.below);
      else {
        tables[name] = api.receive(m, reply, name !== "whole");
        assert.equal(tables[name].kind, name === "part" ? "since" : "below");
      }
    }
    const pin = require("node:crypto").createHash("sha256").update(common.below).digest("hex");
    tables.common = api.read(common.below, { scope, step: day, pin });
    const first = {};
    for (const g of visits) {
      if ((day - 16) % g) continue;
      const partial = g === 1 || day === 16;
      const start = active[g].size;
      for (const item of active[g]) {
        const price = rows[15].get(item);
        const today = rows[day].get(item);
        const valid = !!today && +today < +price;
        const cap = Math.round(+price * 100) - 1;
        if (cap > 0) {
          for (const mode of ["common", "whole", "part", "ignored"]) {
            const key = g + "-" + mode + "-" + item;
            if (!watches.has(key))
              watches.set(
                key,
                api.watch({
                  scope,
                  item,
                  localId: "local",
                  registeredStep: 15,
                  registeredAt: 1500,
                  until: 3000,
                  price,
                  ceiling: (cap / 100).toFixed(2),
                  reserve: 1,
                  maxAge: 100,
                  approved: true,
                  priceOnly: true,
                  sinceApproved: true,
                }),
              );
            const watch = watches.get(key);
            if (partial) assert.equal(watch.anchor(), day - 1);
            const selected = !partial && (mode === "part" || mode === "ignored") ? "whole" : mode;
            const receipt = watch.observe(tables[selected], day * 100 + 1);
            assert.equal(receipt.state, valid ? "check" : "quiet");
            if (valid) {
              assert.equal(receipt.task.price, today);
              watch.stop();
              watches.delete(key);
            }
          }
        } else assert.equal(valid, false);
        if (valid) active[g].delete(item);
      }
      first[g] = start - active[g].size;
    }

    counters.push({
      day,
      stats,
      first,
      manifest: Buffer.byteLength(JSON.stringify(m)),
      rows: expected.length,
      front: front.prices.length,
      rest: rest.length,
    });
  }
  return counters;
}
const server = http.createServer();
server.listen(0, host, async () => {
  try {
    const days = JSON.parse(require("node:fs").readFileSync(0, "utf8"));
    process.stdout.write(JSON.stringify(await run(server, days)));
  } finally {
    server.close();
  }
});
