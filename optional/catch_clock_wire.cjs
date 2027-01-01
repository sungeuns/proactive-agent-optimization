"use strict";
// Local research replay. Loopback TLS measurement adapted from catch_share_wire.cjs.
// The public clock travels in the response header so unchanged bodies can use 304.
const assert = require("node:assert/strict");
const fs = require("node:fs"),
  os = require("node:os"),
  path = require("node:path");
const { execFileSync, fork } = require("node:child_process"),
  { createHash } = require("node:crypto");
const { gzipSync, gunzipSync } = require("node:zlib"),
  net = require("node:net"),
  https = require("node:https");
const { once } = require("node:events");
const board = require("../tools/catch-share.js");
const root = path.resolve(__dirname, ".."),
  file = path.join(root, "results/measured/catch-clock-wire.json");

const timed = require("../tools/catch-share-repeat.js");
const pin = "35e628cbf66bc544e3150f46004c4ab216a1449b6046c168a4a5c24c584ae2e8",
  host = "127.0.0.1",
  scope = "QLD:ULP:tenths";
const methods = ["patch", "entries", "journal", "cursor", "mixed"];
const visits = [0, 15, 16, 59, 60],
  lags = [1, 5, 15, 60],
  reasons = ["expired", "unknown", "ended", "changed", "same"];
const groups = ["shared", "reopen"],
  cuts = [0, 1, 2, 5, 10, 20, 30, 50];
const sha = (body) => createHash("sha256").update(body).digest("hex");
const countCPU = (base) => {
  const d = process.cpuUsage(base);
  return d.user + d.system;
};
const elapsed = (start) => Number((process.hrtime.bigint() - start) / 1000n);
const same = (a, b) => assert.deepEqual(a, b);
function sources() {
  const entries = [
    "tools/catch-share.js",
    "tools/catch-share-index.js",
    "optional/catch_share_days.py",
    "optional/catch_cross.py",
    "optional/catch_cross_qld.py",
    "optional/catch_clock_days.py",
    "tools/catch-share-repeat.js",
    "optional/catch_clock_wire.cjs",
    "research/catch-clock-wire-plan.ko.md",
  ];
  const sources = {};
  for (const name of entries) {
    const content = fs.readFileSync(path.join(root, name), "utf8");
    sources[name] = sha(
      name.endsWith(".cjs") ? content.replace(pin, "") : content,
    );
  }
  same(
    sources["research/catch-clock-wire-plan.ko.md"],
    "e844c9795268f14e8f34e9dfbb77e455cc9a3d1808584fef3e0456c7826487da",
  );
  return sources;
}

function kind(mode, j) {
  if (mode === "mixed" || mode === "cursor")
    return j ? "since" : mode === "mixed" ? "entries" : "journal";
  assert.ok(methods.includes(mode));
  return mode;
}
function prepare(d, mode) {
  const start = process.cpuUsage();
  const base = board.enroll(scope, d.start, d.items);
  const ref = sha(JSON.stringify(base));
  const cache = new Map();
  function zip(packet, since = null) {
    if (packet === null) return { since, bytes: null };
    const raw = Buffer.from(JSON.stringify(packet)),
      bytes = gzipSync(raw, { level: 6 });
    return { since, raw: raw.length, bytes, tag: '"' + sha(bytes) + '"' };
  }
  cache.set(d.start, zip(base));
  let seen = 0;
  for (const [j, delay] of visits.entries()) {
    const now = d.wake + delay;
    const from = seen;
    while (seen < d.edits.length && d.edits[seen][0] <= now) seen++;
    const format = kind(mode, j);
    if (format === "since") {
      const since = d.wake + visits[j - 1];
      const pkt =
        seen === from
          ? null
          : [base[0], ref, format, since, d.edits.slice(from, seen)];
      cache.set(now, zip(pkt, since));
    } else {
      const edits = d.edits.slice(0, seen);
      const [v, id, at, f, data] =
        format === "entries"
          ? timed.publish(base, now, edits)
          : board.publish(base, now, edits, format);
      same(at, now);
      cache.set(now, zip([v, id, f, data]));
    }
  }
  same(d.edits.length, seen);
  return { cache, prep: countCPU(start) };
}
// A journal or a timed seed is enough to maintain the current entry per local limit.
// A failed stream check leaves the prior device state unmodified.
function device(base) {
  const [v, name, start, items] = base;
  same(name, scope);
  same(board.enroll(scope, start, items), base);
  const ref = sha(JSON.stringify(base));
  const caps = items.map(([, p]) => cuts.map((c) => p - c));
  let prior = start,
    prices,
    entered,
    pairs = null,
    previousBody = null;
  function read(now, format, body, from = null) {
    assert.ok(Number.isSafeInteger(now) && now >= start + 180 && now > prior);
    let values,
      last,
      high = null;
    const empty = () => items.map(() => cuts.map(() => null));
    if (format === "since") {
      assert.ok(entered && prices && !pairs);
      same(from, prior);
      values = prices.slice();
      last = entered.slice();
      if (body !== null) {
        same(body.length, 5);
        const [version, key, f, since, rows] = body;
        same([version, key, f, since], [v, ref, format, prior]);
        assert.ok(Array.isArray(rows) && rows.length > 0);
        const touched = new Set();
        let clock = prior,
          slot = -1;
        for (const row of rows) {
          assert.ok(
            Array.isArray(row) &&
              row.length === 3 &&
              row.every(Number.isSafeInteger),
          );
          const [at, i, p] = row;
          assert.ok(
            at > prior &&
              at <= now &&
              (at > clock || (at === clock && i > slot)),
          );
          assert.ok(
            i >= 0 &&
              i < items.length &&
              p >= 0 &&
              p <= 1e12 &&
              p !== values[i],
          );
          if (!touched.has(i)) {
            last[i] = last[i].slice();
            touched.add(i);
          }
          caps[i].forEach((cap, c) => {
            if (p > cap) last[i][c] = null;
            else if (values[i] > cap) last[i][c] = at;
          });
          values[i] = p;
          clock = at;
          slot = i;
        }
      }
    } else if (body === null) {
      // 304 still advances the clock. Apply the same strict expiry below.
      assert.ok(previousBody && previousBody[2] === format);
      body = previousBody;
      values = prices;
      last = entered;
      high = pairs;
    } else {
      same(body.length, 4);
      const [version, key, f, rows] = body;
      same([version, key, f], [v, ref, format]);
      const packet = [version, key, now, f, rows];
      if (f === "entries") {
        const view = timed.open(base, packet, scope, now);
        values = [];
        last = [];
        for (const [i, [id]] of items.entries()) {
          const entries = caps[i].map((cap, c) => {
            const answer = view.quote(id, cap);
            if (!c) values.push(answer.total);
            return answer.entered;
          });
          last.push(entries);
        }
      } else if (f === "journal") {
        board.restore(base, packet, scope, now);
        values = items.map(([, p]) => p);
        last = empty();
        for (const [at, i, p] of rows) {
          caps[i].forEach((cap, c) => {
            if (p > cap) last[i][c] = null;
            else if (values[i] > cap) last[i][c] = at;
          });
          values[i] = p;
        }
      } else {
        same(f, "patch");
        high = board.restore(base, packet, scope, now);
        values = high.map(([p]) => p);
      }
    }
    const result = [];
    for (let i = 0; i < values.length; i++) {
      const p = values[i];
      for (let c = 0; c < cuts.length; c++) {
        const cap = caps[i][c];
        if (p > cap) continue;
        if (high) {
          if (cap >= high[i][1]) continue;
          const repeated = Boolean(
            pairs && pairs[i][0] === p && pairs[i][1] === high[i][1],
          );
          result.push([i, c, p, null, repeated]);
        } else {
          const at = last[i][c];
          if (at !== null && at > now - 180)
            result.push([i, c, p, at, at <= prior]);
        }
      }
    }
    prices = values;
    entered = last;
    pairs = high;
    prior = now;
    previousBody = format === "since" ? null : body;
    return { result, values: values.slice() };
  }
  return read;
}

async function seller(folder) {
  let batch, stats;
  const clientSet = new Set();
  const api = https.createServer(
    {
      cert: fs.readFileSync(path.join(folder, "lab.crt")),
      key: fs.readFileSync(path.join(folder, "lab.key")),
      minVersion: "TLSv1.3",
      maxVersion: "TLSv1.3",
    },
    (req, res) => {
      const tick = req.headers["x-tick"];
      const record = batch.cache.get(Number(tick));
      assert.ok(
        record &&
          req.method === "GET" &&
          req.url === "/prices" &&
          req.headers["accept-encoding"] === "gzip",
      );
      same(
        req.headers["x-since"],
        record.since === null ? undefined : String(record.since),
      );
      stats.requests++;
      if (record.bytes === null) {
        stats.empty++;
        res.writeHead(204, {
          "X-Tick": tick,
          "Cache-Control": "no-store",
          "X-Since": String(record.since),
        });
        res.end();
        return;
      }
      const etag = req.headers["if-none-match"];
      const hit = etag === record.tag;
      stats.hits += Number(hit);
      const headers = {
        "X-Tick": tick,
        ETag: record.tag,
        "Cache-Control": "no-cache",
      };
      if (hit) {
        res.writeHead(304, headers);
        res.end();
        return;
      }
      if (stats.requests === 1) stats.registration = record.bytes.length;
      stats.gzip += record.bytes.length;
      stats.plain += record.raw;
      res.writeHead(200, {
        ...headers,
        "Content-Type": "application/json",
        "Content-Encoding": "gzip",
        "Content-Length": record.bytes.length,
      });
      res.end(record.bytes);
    },
  );
  api.keepAliveTimeout = 30000;
  api.listen(0, host);
  await once(api, "listening");
  const counter = net.createServer((front) => {
    assert.equal(front.remoteAddress, host);
    const back = net.connect({ host, port: api.address().port });
    front.setNoDelay(true);
    back.setNoDelay(true);
    const s = stats;
    s.connections++;
    clientSet.add(front);
    front.on("data", (b) => {
      s.tx += b.length;
    });
    back.on("data", (b) => {
      s.rx += b.length;
    });
    front.on("error", (e) => {
      if (e.code !== "ECONNRESET") throw e;
      back.destroy();
    });
    back.on("error", (e) => {
      if (e.code !== "ECONNRESET") throw e;
      front.destroy();
    });
    front.on("close", () => {
      back.destroy();
      clientSet.delete(front);
    });
    front.pipe(back);
    back.pipe(front);
  });
  counter.listen(0, host);
  await once(counter, "listening");
  process.send({ port: counter.address().port });
  let cpu;
  process.on("message", async (msg) => {
    if (msg.kind === "start") {
      same(clientSet.size, 0);
      batch = prepare(msg.day, msg.method);
      stats = {
        connections: 0,
        requests: 0,
        hits: 0,
        plain: 0,
        gzip: 0,
        tx: 0,
        rx: 0,
        empty: 0,
        registration: 0,
        prep: batch.prep,
      };
      cpu = process.cpuUsage();
      process.send("ready");
    } else if (msg.kind === "stop") {
      for (let i = 0; i < 1000 && clientSet.size; i++)
        await new Promise((r) => setTimeout(r, 2));
      same(clientSet.size, 0);
      stats.server = countCPU(cpu);
      process.send(stats);
    } else throw Error("Invalid lab message");
  });
}
function request(agent, port, ca, tick, tag, since) {
  return new Promise((resolve, reject) => {
    const headers = { "X-Tick": String(tick), "Accept-Encoding": "gzip" };
    if (since !== null) headers["X-Since"] = String(since);
    if (tag) headers["If-None-Match"] = tag;
    const req = https.get(
      {
        agent,
        host,
        port,
        path: "/prices",
        ca,
        rejectUnauthorized: true,
        minVersion: "TLSv1.3",
        maxVersion: "TLSv1.3",
        headers,
      },
      (res) => {
        const chunks = [];
        res.on("data", (chunk) => chunks.push(chunk));
        res.on("error", reject);
        res.on("end", () => {
          try {
            const current = res.headers.etag;
            same(res.headers["x-tick"], String(tick));
            if (res.statusCode === 204) {
              assert.notEqual(since, null);
              same(res.headers["x-since"], String(since));
              same(chunks.length, 0);
              resolve({ tag: null, value: null });
              return;
            }
            if (res.statusCode === 304) {
              assert.ok(tag);
              same(tag, current);
              same(chunks.length, 0);
              resolve({ tag: current, value: null });
              return;
            }
            same(res.statusCode, 200);
            const bytes = Buffer.concat(chunks);
            same(current, '"' + sha(bytes) + '"');
            resolve({
              tag: current,
              value: JSON.parse(
                gunzipSync(bytes, { maxOutputLength: 2000000 }),
              ),
            });
          } catch (err) {
            reject(err);
          }
        });
      },
    );
    req.on("error", reject);
    req.setTimeout(10000, () => req.destroy(new Error("Local TLS timeout")));
  });
}

async function runClient(mode, group, start, wake, port, ca) {
  const agent = new https.Agent({
    keepAlive: group !== "reopen",
    maxSockets: 1,
    maxCachedSessions: 0,
  });
  try {
    const { value: base } = await request(agent, port, ca, start, null, null);
    const read = device(base);
    const checks = [];
    let tag = null;
    for (const [j, delay] of visits.entries()) {
      const format = kind(mode, j);
      const since = format === "since" ? wake + visits[j - 1] : null;
      const now = wake + delay;
      const res = await request(
        agent,
        port,
        ca,
        now,
        since === null ? tag : null,
        since,
      );
      checks.push(read(now, format, res.value, since));
      tag = res.tag;
    }
    return { base, checks };
  } finally {
    agent.destroy();
  }
}
function score(d, client, method) {
  const { wake, start, items, edits, truth } = d;
  same(client.base, board.enroll(scope, start, items));
  const totals = items.map(([, p]) => p);
  let index = 0,
    prev = start;
  const counts = visits.map(() => [0, 0, 0, 0]);
  const costs = lags.map(() => reasons.map(() => 0));
  for (const [j, delay] of visits.entries()) {
    const now = wake + delay;
    while (index < edits.length && edits[index][0] <= now) {
      const [, i, p] = edits[index++];
      totals[i] = p;
    }
    const { result, values } = client.checks[j];
    same(values, totals);
    same(result.length, truth[j].length);
    for (const [n, [i, c, at, price, later]] of truth[j].entries()) {
      const [slot, cut, p, t, repeated] = result[n];
      same([slot, cut, p, t], [i, c, price, method === "patch" ? null : at]);
      const fresh = at > prev;
      counts[j][fresh ? 0 : 1]++;
      if (method !== "patch") same(repeated, !fresh);
      if (fresh && repeated) counts[j][2]++;
      if (!fresh && !repeated) counts[j][3]++;
      if (fresh && !repeated) {
        same(later.length, lags.length);
        for (const [a, reason] of later.entries()) {
          if (t !== null) same(reason === "expired", now + lags[a] >= t + 180);
          const k = reasons.indexOf(reason);
          assert.ok(k >= 0);
          costs[a][k]++;
        }
      }
    }
    prev = now;
  }
  return { counts, costs };
}
async function sample(proc, ca, port, d, method, group) {
  const { wake, items, edits, start } = d;
  const ipc = async (msg) => {
    const next = once(proc, "message");
    proc.send(msg);
    return (await next)[0];
  };
  same(
    await ipc({ kind: "start", day: { wake, items, edits, start }, method }),
    "ready",
  );
  const cpu = process.cpuUsage(),
    time = process.hrtime.bigint();
  const client = await runClient(method, group, start, wake, port, ca);
  const us = elapsed(time),
    agent = countCPU(cpu);
  const metrics = await ipc({ kind: "stop" });
  return {
    wake,
    group,
    method,
    us,
    agent,
    ...metrics,
    ...score(d, client, method),
  };
}
function inputs() {
  const data = JSON.parse(
    execFileSync("python3", ["-B", "-m", "optional.catch_clock_days"], {
      cwd: root,
      maxBuffer: 16000000,
    }),
  );
  same(data.cuts, cuts);
  same(data.visits, visits);
  same(data.lags, lags);
  return data.days;
}
async function measure(days) {
  const folder = fs.mkdtempSync(path.join(os.tmpdir(), "price-clock-"));
  let service;
  try {
    execFileSync(
      "openssl",
      [
        "req",
        "-x509",
        "-newkey",
        "ec",
        "-pkeyopt",
        "ec_paramgen_curve:prime256v1",
        "-noenc",
        "-days",
        "1",
        "-subj",
        "/CN=localhost",
        "-addext",
        "subjectAltName=IP:127.0.0.1",
        "-keyout",
        "lab.key",
        "-out",
        "lab.crt",
      ],
      { cwd: folder, stdio: "pipe" },
    );
    const ca = fs.readFileSync(path.join(folder, "lab.crt"));
    service = fork(__filename, ["--server", folder], { cwd: root });
    const [{ port }] = await once(service, "message");
    const runs = [];
    const rotate = (a, n) =>
      a.slice(n % a.length).concat(a.slice(0, n % a.length));
    for (const [n, d] of days.entries()) {
      for (const group of rotate(groups, n))
        for (const method of rotate(methods, n)) {
          runs.push(await sample(service, ca, port, d, method, group));
        }
      console.log(
        "Validated TLS wave",
        n + 1,
        d.wake,
        d.items.length,
        d.edits.length,
      );
    }
    return {
      sources: sources(),
      profile: { node: process.version, openssl: process.versions.openssl },
      days: days.map((d) => [
        d.wake,
        d.items.length,
        d.edits.length,
        sha(JSON.stringify(d)),
      ]),
      cuts,
      visits,
      lags,
      reasons,
      runs,
    };
  } finally {
    if (service) service.kill();
    for (const f of ["lab.key", "lab.crt"]) {
      const name = path.join(folder, f);
      if (fs.existsSync(name)) fs.unlinkSync(name);
    }
    fs.rmdirSync(folder);
  }
}

function sum(rows, fn = (x) => x) {
  return rows.reduce((n, r) => n + fn(r), 0);
}
function cols(rows) {
  return rows[0].map((_, i) => sum(rows, (r) => r[i]));
}
function audit(doc) {
  same(doc.sources, sources());
  same(
    [doc.cuts, doc.visits, doc.lags, doc.reasons],
    [cuts, visits, lags, reasons],
  );
  same(doc.days.length, 10);
  same(new Set(doc.days.map((d) => d[0])).size, 10);
  same(
    sum(doc.days, (d) => d[1]),
    13271,
  );
  same(doc.runs.length, doc.days.length * methods.length * groups.length);
  const nat = (n) => Number.isSafeInteger(n) && n >= 0;
  for (const [wake, n, edits, digest] of doc.days) {
    assert.ok(n > 0 && edits >= 0 && /^[a-f0-9]{64}$/.test(digest));
    const rows = doc.runs.filter((r) => r.wake === wake);
    same(rows.length, groups.length * methods.length);
    const ref = rows.find((r) => r.method === "journal");
    same(new Set(rows.map((r) => r.group + "-" + r.method)).size, rows.length);
    for (const r of rows) {
      assert.ok(groups.includes(r.group) && methods.includes(r.method));
      same(r.registration, ref.registration);
      for (const k of [
        "registration",
        "plain",
        "gzip",
        "tx",
        "rx",
        "us",
        "agent",
        "prep",
        "server",
      ])
        assert.ok(nat(r[k]) && r[k] > 0);
      assert.ok(r.gzip > r.registration && r.rx > r.gzip);
      same(r.requests, visits.length + 1);
      same(r.connections, r.group === "shared" ? 1 : r.requests);
      assert.ok(
        nat(r.hits) && nat(r.empty) && r.hits + r.empty < visits.length,
      );
      const stream = kind(r.method, 1) === "since";
      same(stream ? r.hits : r.empty, 0);
      if (stream) same(r.empty, ref.hits);
      const mirror = rows.find(
        (q) => q.method === r.method && q.group === "shared",
      );
      for (const k of ["hits", "empty", "plain", "gzip", "counts", "costs"])
        same(r[k], mirror[k]);
      same(r.counts.length, visits.length);
      for (const [j, row] of r.counts.entries()) {
        const [fresh, repeated, miss, duplicate] = row;
        same(row.length, 4);
        assert.ok(
          row.every(nat) &&
            miss <= fresh &&
            duplicate <= repeated &&
            fresh + repeated <= n * cuts.length,
        );
        same(row.slice(0, 2), ref.counts[j].slice(0, 2));
        if (!j) same([repeated, miss, duplicate], [0, 0, 0]);
        if (r.method !== "patch") same([miss, duplicate], [0, 0]);
      }
      same(r.costs.length, lags.length);
      for (const [j, line] of r.costs.entries()) {
        assert.ok(line.every(nat));
        same(line.length, reasons.length);
        same(
          sum(line),
          sum(r.counts, (c) => c[0] - c[2]),
        );
        if (r.method !== "patch") same(line, ref.costs[j]);
      }
    }
  }
  same(
    sum(
      doc.runs.filter((r) => r.method === "entries" && r.group === "shared"),
      (r) => r.counts[0][0],
    ),
    2352,
  );
}
function aggregate(doc, g, m) {
  const rows = doc.runs.filter((r) => r.group === g && r.method === m);
  const z = {};
  for (const k of [
    "requests",
    "hits",
    "empty",
    "registration",
    "gzip",
    "prep",
    "agent",
    "server",
    "us",
  ])
    z[k] = sum(rows, (r) => r[k]);
  z.tls = sum(rows, (r) => r.tx + r.rx);
  z.cpu = z.prep + z.agent + z.server;
  z.body = z.gzip - z.registration;
  z.counts = cols(rows.flatMap((r) => r.counts));
  z.late = lags.map((_, j) => cols(rows.map((r) => r.costs[j])));
  return z;
}
function summary(doc) {
  for (const group of groups)
    for (const method of methods)
      console.log(group, method, JSON.stringify(aggregate(doc, group, method)));
}
async function main() {
  const args = process.argv.slice(2);
  if (args[0] === "--server") {
    assert.ok(process.send);
    return seller(args[1]);
  }
  if (args.length === 1 && args[0] === "--measure") {
    assert.ok(!fs.existsSync(file));
    const doc = await measure(inputs());
    audit(doc);
    const body = JSON.stringify(doc) + "\n";
    fs.writeFileSync(file, body, { flag: "wx" });
    console.log("PIN", sha(body));
    summary(doc);
    return;
  }
  assert.ok(!args.length || (args.length === 1 && args[0] === "--replay"));
  const bytes = fs.readFileSync(file);
  same(sha(bytes), pin);
  const doc = JSON.parse(bytes);
  audit(doc);
  if (args.length) {
    const second = await measure(inputs());
    audit(second);
    same(second.days, doc.days);
    for (const [i, r] of second.runs.entries()) {
      for (const k of [
        "wake",
        "group",
        "method",
        "counts",
        "costs",
        "requests",
        "hits",
        "empty",
        "connections",
      ])
        same(r[k], doc.runs[i][k]);
    }
  }
  summary(doc);
}

module.exports = Object.freeze({
  device,
  prepare,
  score,
  audit,
  aggregate,
  kind,
  scope,
  visits,
  cuts,
  lags,
  methods,
  groups,
});
if (require.main === module)
  main().catch((err) => {
    console.error(err);
    process.exitCode = 1;
  });
