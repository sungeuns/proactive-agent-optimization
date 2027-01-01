"use strict";
const assert = require("node:assert/strict");
const http = require("node:http");
const { gzipSync, gunzipSync } = require("node:zlib");
const A = require("../tools/aisle.js");
const host = "127.0.0.1",
  parts = 64,
  sizes = [1, 4, 16];
const scope = { store: "market", country: "MY", currency: "MYR", edition: "one" };
const gzip = (s) => gzipSync(s, { level: 6 });
const cost = () => ({
  get: 0,
  head: 0,
  partial: 0,
  body: 0,
  request: 0,
  response: 0,
  headBytes: 0,
});
const rates = (rows) => new Map(rows);
function bucket(s) {
  let hash = 2166136261;
  for (const char of s) hash = Math.imul(hash ^ char.charCodeAt(0), 16777619);
  return hash >>> 26;
}
function inventory(days, day) {
  const rows = days[day],
    today = rates(rows);
  const stamp = { scope, step: day, observedAt: day * 86400, validUntil: (day + 1) * 86400, parts };
  const code = A.create({ ...stamp, prices: rows, approved: true });
  const fixed = Buffer.from(code, "ascii"),
    stride = fixed.length / parts;
  const groups = Array.from({ length: parts }, () => []);
  for (const row of rows) {
    const index = bucket(row[0]);
    assert.equal(A.group(row[0], parts), index);
    groups[index].push(row);
  }
  const prefix = [1, "market", "MY", "MYR", "one", day, day * 86400, (day + 1) * 86400];
  const lines = groups.map((g, i) => JSON.stringify([...prefix, parts, i, g]));
  assert.equal(stride, 64 * Math.ceil((Math.max(...lines.map((s) => s.length)) + 1) / 64));
  assert.equal(code, lines.map((s) => s.padEnd(stride - 1) + "\n").join(""));
  const high = new Map();
  for (const before of days.slice(day - 14, day))
    for (const [id, p] of before) high.set(id, Math.max(+p, high.get(id) || 0));
  const hits = rows.filter(([id, p]) => +p < high.get(id));
  const html =
    "<table><caption>" +
    JSON.stringify(prefix) +
    "</caption>" +
    rows.map(([id, p]) => "<tr><td>" + id + "</td><td>" + p + "</td></tr>").join("") +
    "</table>";
  const payload = (data, meta = prefix) => JSON.stringify([...meta, data]);
  const common = {
    h: gzip(html),
    j: gzip(payload(rows)),
    w: gzip(payload(hits, [...prefix, day - 14])),
    f: fixed,
  };
  const blocks = lines.map(gzip);
  function resource(uri) {
    const [path, query] = uri.split("?");
    const [, d, mode, index] = path.split("/");
    assert.equal(+d, day);
    if (mode === "g") return blocks[Number(index)];
    if (mode === "d" || mode === "b") {
      const selected = query
        .split(",")
        .filter((id) => today.has(id))
        .map((id) => [id, today.get(id)]);
      return mode === "d" ? Buffer.from(payload(selected)) : gzip(payload(selected));
    }
    assert.ok(common[mode]);
    return common[mode];
  }
  return { stamp, groups, blocks, common, resource, today, hits, rows, prefix, stride };
}
async function transfer(server, market, uri, stats, method = "GET", range = null, ignore = false) {
  const headers = { "Accept-Encoding": "identity", ...(range ? { Range: range } : {}) };
  const expected = range && !ignore ? 206 : 200;
  server.once("request", (req, res) => {
    assert.equal(req.method, method);
    const file = market.resource(req.url);
    let payload = file;
    res.statusCode = 200;
    res.sendDate = false;
    res.setHeader("Content-Type", "application/octet-stream");
    if (req.url.endsWith("/f")) res.setHeader("Accept-Ranges", "bytes");
    if (req.headers.range && !ignore) {
      const [, a, b] = req.headers.range.match(/^bytes=(\d+)-(\d+)$/);
      assert.ok(+b < file.length && +a <= +b);
      payload = file.subarray(+a, +b + 1);
      res.statusCode = 206;
      res.setHeader("Content-Range", "bytes " + a + "-" + b + "/" + file.length);
    }
    res.setHeader("Content-Length", payload.length);
    res.end(req.method === "HEAD" ? undefined : payload);
  });
  return new Promise((resolve, reject) => {
    const req = http.request(
      { host, port: server.address().port, method, path: uri, headers, agent: false },
      (res) => {
        const socket = res.socket,
          chunks = [];
        res.on("data", (b) => chunks.push(b));
        res.on("error", reject);
        res.on("end", () => {
          const body = Buffer.concat(chunks),
            status = res.statusCode;
          assert.equal(status, expected);
          assert.equal(body.length, method === "HEAD" ? 0 : +res.headers["content-length"]);
          stats.get += +(method === "GET");
          stats.head += +(method === "HEAD");
          stats.partial += +(status === 206);
          stats.body += body.length;
          stats.request += socket.bytesWritten;
          stats.response += socket.bytesRead - body.length;
          if (method === "HEAD") stats.headBytes += socket.bytesRead + socket.bytesWritten;
          resolve({ status, headers: res.headers, body });
        });
      },
    );
    req.on("error", reject);
    req.end();
  });
}
async function compare(server, market, items, mode, stats) {
  const { stamp, groups, today, rows, hits, prefix, stride } = market;
  const send = (suffix, ...args) =>
    transfer(server, market, "/" + stamp.step + "/" + suffix, stats, ...args);
  const own = (ids) => ids.filter((id) => today.has(id)).map((id) => [id, today.get(id)]);
  const decoded = (buf, expected, meta = prefix) => {
    const data = JSON.parse(buf);
    assert.deepEqual(data.slice(0, -1), meta);
    assert.deepEqual(data.at(-1), expected);
    return data.at(-1);
  };
  if (mode === "html") {
    const raw = gunzipSync((await send("h")).body).toString();
    assert.deepEqual(JSON.parse(raw.match(/<caption>(.*?)<\/caption>/)[1]), prefix);
    const out = Array.from(raw.matchAll(/<tr><td>([\d-]+)<\/td><td>([\d.]+)<\/td><\/tr>/g), (m) =>
      m.slice(1),
    );
    assert.deepEqual(out, rows);
    return out;
  }
  if (mode === "json") return decoded(gunzipSync((await send("j")).body), rows);
  if (mode === "w14")
    return decoded(gunzipSync((await send("w")).body), hits, [...prefix, stamp.step - 14]);
  if (mode === "batch")
    return decoded(gunzipSync((await send("b?" + items.join(","))).body), own(items));
  const result = [];
  if (mode === "single") {
    for (const id of items) result.push(...decoded((await send("d?" + id)).body, own([id])));
    return result;
  }
  const indexes = [...new Set(items.map(bucket))].sort((a, b) => a - b);
  if (mode === "blocks") {
    for (const i of indexes)
      result.push(
        ...decoded(gunzipSync((await send("g/" + i)).body), groups[i], [...prefix, parts, i]),
      );
    return result;
  }
  const head = await send("f", "HEAD");
  const bytes = Number(head.headers["content-length"]);
  assert.equal(bytes, stride * parts);
  const plan = A.plan({ parts, bytes, items, groupApproved: true });
  assert.deepEqual(
    plan.map((x) => x.index),
    indexes,
  );
  for (const { index, range } of plan) {
    assert.equal(range, "bytes=" + index * stride + "-" + ((index + 1) * stride - 1));
    const { body, status, headers } = await send("f", "GET", range, mode === "ignored");
    const reply = A.receive(
      { ...stamp, bytes, index },
      { status, headers, text: body.toString("utf8") },
    );
    assert.equal(reply.all, status === 200);
    if (reply.all) {
      assert.deepEqual(rates(reply.prices), today);
      return reply.prices;
    }
    assert.deepEqual(reply.prices, groups[index]);
    result.push(...reply.prices);
  }
  return result;
}
function followup() {
  return Object.fromEntries(
    ["single", "batch", "16", "64", "256"].map((k) => [
      k,
      {
        body: Array(16).fill(0),
        request: Array(16).fill(0),
        response: Array(16).fill(0),
        get: Array(16).fill(0),
        totals: Array.from({ length: 8 }, () => Array(16).fill(0)),
        ...(Number(k) ? { occupancy: {}, published: 0 } : {}),
      },
    ]),
  );
}
async function vary(server, market, sets, study) {
  const { stamp, rows, prefix, today } = market;
  function record(mode, c, i, s) {
    for (const key of ["body", "request", "response", "get"]) study[mode][key][i] += s[key];
    study[mode].totals[c][i] += s.body + s.request + s.response;
  }
  for (const [c, items] of sets.entries()) {
    const single = cost();
    for (const [i, id] of items.entries()) {
      const batch = cost();
      await compare(server, market, [id], "single", single);
      await compare(server, market, items.slice(0, i + 1), "batch", batch);
      record("single", c, i, single);
      record("batch", c, i, batch);
    }
  }
  for (const size of [16, 64, 256]) {
    const row = study[size],
      setsById = Array.from({ length: size }, () => []);
    for (const line of rows) setsById[A.group(line[0], size)].push(line);
    const files = new Map();
    for (const [index, prices] of setsById.entries()) {
      row.occupancy[prices.length] = (row.occupancy[prices.length] || 0) + 1;
      const path =
        "/" + stamp.step + "/part-" + String(index).padStart(size === 256 ? 3 : 2, "0") + ".json.gz";
      const data = gzip(JSON.stringify([...prefix, size, index, prices]));
      row.published += data.length;
      files.set(path, data);
    }
    for (const [c, items] of sets.entries()) {
      const seen = new Set(),
        lengths = cost(),
        received = new Map();
      for (const [i, id] of items.entries()) {
        const index = A.group(id, size);
        if (!seen.has(index)) {
          const path =
            "/" +
            stamp.step +
            "/part-" +
            String(index).padStart(size === 256 ? 3 : 2, "0") +
            ".json.gz";
          const response = await transfer(
            server,
            { resource: (path) => files.get(path) },
            path,
            lengths,
          );
          const decoded = JSON.parse(gunzipSync(response.body));
          assert.deepEqual(decoded, [...prefix, size, index, setsById[index]]);
          for (const [sku, p] of decoded.at(-1)) received.set(sku, p);
          seen.add(index);
        }
        assert.equal(received.get(id), today.get(id));
        record(size, c, i, lengths);
      }
    }
  }
}
// Same shoppers, more realistic timestamps and daily URL paths. Count
// catalog discovery separately, since not all installations can skip it.
async function refresh(server, market, sets, costs) {
  const agent = require("../tools/aisle_agent.cjs");
  const { rows, today, hits } = market;
  const step = Date.UTC(2026, 10, market.stamp.step) / 1000;
  const spec = { scope, step, observedAt: step, validUntil: step + 86400, parts: 256 };
  const single = { ...spec, parts: 1 };
  const text = A.create({ ...spec, approved: true, prices: rows });
  const files = agent.pack(text);
  const all = agent.pack(A.create({ ...single, approved: true, prices: rows }));
  const prefix = "/" + new Date(step * 1000).toISOString().slice(0, 10) + "/";
  const fields = [
    1,
    scope.store,
    scope.country,
    scope.currency,
    scope.edition,
    step,
    step,
    step + 86400,
  ];
  const published = new Map(files);
  published.set("catalog.json", Buffer.from(JSON.stringify({ v: 1, ...spec })));
  published.set("current.json.gz", all.get("part-00.json.gz"));
  published.set("w14.json.gz", gzip(JSON.stringify([...fields, step - 14 * 86400, hits])));
  const mirror = {
    resource(path) {
      assert.ok(path.startsWith(prefix));
      const name = path.slice(prefix.length);
      if (name.startsWith("price.json?")) {
        const sku = name.split("?")[1];
        return Buffer.from(
          JSON.stringify([...fields, today.has(sku) ? [[sku, today.get(sku)]] : []]),
        );
      }
      assert.ok(published.has(name));
      return published.get(name);
    },
  };
  const get = async (name, mode) => (await transfer(server, mirror, prefix + name, costs[mode])).body;
  for (const [id] of sets) {
    const { v, ...received } = JSON.parse(await get("catalog.json", "metadata"));
    assert.equal(v, 1);
    assert.deepEqual(received, spec);
    const [name] = agent.files(received, [id], true);
    const block = await get(name, "block");
    const replies = new Map([[name, block]]);
    const selected = agent.unpack(received, [id], true, replies);
    // Expected schedule and scope set at registration, no local fallback
    // to yesterday's prices if the named publication fails validation.
    const schedule = agent.daily(
      { scope, parts: 256, approved: true, utcDaily: true, groupApproved: true },
      [id],
      step + 60,
    );
    assert.equal("/" + schedule.folder + "/", prefix);
    assert.deepEqual(schedule.names, [name]);
    assert.deepEqual(schedule.read(replies, step + 61), selected);
    const actual = new Map(JSON.parse(gunzipSync(block)).at(-1));
    assert.equal(selected.matched, Number(today.has(id)));
    assert.equal(actual.get(id), today.get(id));
    const table = await get("current.json.gz", "all");
    assert.equal(
      agent.unpack(single, [id], false, new Map([["part-00.json.gz", table]])).matched,
      selected.matched,
    );
    assert.equal(new Map(JSON.parse(gunzipSync(table)).at(-1)).get(id), today.get(id));
    assert.deepEqual(JSON.parse(gunzipSync(await get("w14.json.gz", "w14"))), [
      ...fields,
      step - 14 * 86400,
      hits,
    ]);
    assert.deepEqual(JSON.parse(await get("price.json?" + id, "direct")), [
      ...fields,
      today.has(id) ? [[id, today.get(id)]] : [],
    ]);
  }
}
async function run(server, { days, sets }) {
  const modes = ["html", "json", "w14", "single", "batch", "range", "ignored", "blocks"];
  const registered = rates(days[15]);
  const traces = sets.map(() =>
    Object.fromEntries(
      sizes.map((n) => [
        n,
        {
          costs: Object.fromEntries(modes.map((m) => [m, cost()])),
          groups: 0,
          lower: 0,
          first: 0,
          missing: 0,
        },
      ]),
    ),
  );
  const seen = sets.map(() => sizes.map(() => new Set()));
  const daily = [];
  const study = followup();
  const discovery = Object.fromEntries(
    ["metadata", "block", "all", "w14", "direct"].map((k) => [k, cost()]),
  );
  for (let day = 16; day <= 29; day++) {
    const market = inventory(days, day);
    await vary(server, market, sets, study);
    await refresh(server, market, sets, discovery);
    daily.push({
      day,
      observed: market.rows.length,
      candidates: market.hits.length,
      stride: market.stride,
      blocks: market.blocks.reduce((t, b) => t + b.length, 0),
    });
    for (const [c, cohort] of sets.entries())
      for (const [j, n] of sizes.entries()) {
        const items = cohort.slice(0, n),
          trace = traces[c][n];
        trace.groups = new Set(items.map(bucket)).size;
        const lower = (map) =>
          items.filter((id) => map.has(id) && +map.get(id) < +registered.get(id));
        const truth = lower(market.today);
        for (const mode of modes) {
          const observed = rates(await compare(server, market, items, mode, trace.costs[mode]));
          assert.deepEqual(lower(observed), truth);
          for (const id of truth) assert.equal(observed.get(id), market.today.get(id));
        }
        trace.missing += items.filter((id) => !market.today.has(id)).length;
        trace.lower += truth.length;
        for (const id of truth) seen[c][j].add(id);
        trace.first = seen[c][j].size;
      }
  }
  return { daily, traces, study, discovery };
}
const server = http.createServer();
server.listen(0, host, async () => {
  try {
    const data = JSON.parse(require("node:fs").readFileSync(0, "utf8"));
    const out = await run(server, data);
    process.stdout.write(JSON.stringify(out));
  } finally {
    server.close();
  }
});
