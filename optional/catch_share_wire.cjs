"use strict";
// Simulated merchandise clock, real HTTP/1.1 over verified loopback TLS 1.3.
// Seller and agent have separate Node processes. No personal limits cross the wire.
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
  file = path.join(root, "results/measured/catch-share-wire.json");
const pin = "d85bd1f03772e3bbc45f33a439ba49597a4612a70d503e0b9b694969a150d5e9",
  host = "127.0.0.1",
  scope = "QLD:ULP:tenths";
const methods = [
  "last",
  "edge",
  "q15",
  "q2",
  "q1",
  "journal",
  "board",
  "patch",
];
const groups = ["shared", "direct", "reopen"],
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
    "optional/catch_share_wire.cjs",
    "research/catch-share-plan.ko.md",
  ];
  const sources = {};
  for (const name of entries) {
    const content = fs.readFileSync(path.join(root, name), "utf8");
    sources[name] = sha(
      name.endsWith(".cjs") ? content.replace(pin, "") : content,
    );
  }
  same(
    sources["research/catch-share-plan.ko.md"],
    "2d9c9c0866e1628ddc2ff3cfaa2ccbe5674e9103272f4e3e68e47308bbec35ba",
  );
  return sources;
}
function schedule(wake, mode) {
  const n = { edge: 1, q15: 12, q2: 90, q1: 180 }[mode];
  return n
    ? Array.from({ length: n + 1 }, (_, i) => wake - 180 + i * (180 / n))
    : [wake];
}
function prepare(d, mode) {
  const start = process.cpuUsage();
  const base = board.enroll(scope, d.start, d.items);
  const cache = new Map();
  let builds = 0;
  function zip(packet) {
    const raw = Buffer.from(JSON.stringify(packet));
    const bytes = gzipSync(raw, { level: 6 });
    builds++;
    return { raw: raw.length, bytes, tag: '"' + sha(bytes) + '"' };
  }
  cache.set(d.start, zip(base));
  const latest = d.items.map(([, v]) => v);
  const rich = ["journal", "board", "patch"].includes(mode);
  let j = 0,
    last = null;
  for (const now of schedule(d.wake, mode)) {
    if (rich) {
      cache.set(now, zip(board.publish(base, now, d.edits, mode)));
      continue;
    }
    let changed = false;
    while (j < d.edits.length && d.edits[j][0] <= now) {
      const [, i, v] = d.edits[j++];
      latest[i] = v;
      changed = true;
    }
    if (!last || changed) last = zip(latest);
    cache.set(now, last);
  }
  return { cache, builds, prep: countCPU(start) };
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
      const etag = req.headers["if-none-match"];
      const hit = etag === record.tag;
      stats.hits += Number(hit);
      stats.requests++;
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
        builds: batch.builds,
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
function request(agent, port, ca, tick, tag) {
  return new Promise((resolve, reject) => {
    const headers = { "X-Tick": String(tick), "Accept-Encoding": "gzip" };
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
            if (res.statusCode === 304) {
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
async function runClient(mode, group, d, ids, port, ca) {
  const agent = new https.Agent({
    keepAlive: group !== "reopen",
    maxSockets: 1,
    maxCachedSessions: 0,
  });
  try {
    const get = (t, tag) => request(agent, port, ca, t, tag);
    const { value: base } = await get(d.start);
    const values = base[3].map((row) => row[1]);
    const maxCut = Math.min(...ids.map((j) => cuts[j]));
    let tag,
      current,
      high = null,
      reads = 1;
    const rich = ["journal", "board", "patch"].includes(mode);
    for (const tick of schedule(d.wake, mode)) {
      if (
        tick !== d.wake &&
        high &&
        high.every((p, j) => p > values[j] - maxCut)
      )
        continue;
      const r = await get(tick, tag);
      reads++;
      if (rich) {
        const pairs = board.restore(base, r.value, scope, tick);
        current = pairs.map((p) => p[0]);
        high = pairs.map((p) => p[1]);
        continue;
      }
      tag = r.tag;
      if (r.value !== null) {
        current = r.value;
        same(current.length, values.length);
        if (mode !== "last") {
          if (high === null) high = [...current];
          else
            for (let i = 0; i < current.length; i++)
              high[i] = Math.max(high[i], current[i]);
        }
      }
    }
    assert.ok(current);
    const found = ids.map((k) => {
      const hits = [];
      for (let i = 0; i < values.length; i++) {
        const cap = values[i] - cuts[k];
        if (current[i] <= cap && cap < (high === null ? values[i] : high[i]))
          hits.push([i, current[i]]);
      }
      return { k, hits };
    });
    return { base, current, found, reads };
  } finally {
    agent.destroy();
  }
}
function score(d, clients, method) {
  const final = d.items.map((r) => r[1]);
  for (const [, i, v] of d.edits) final[i] = v;
  let total = 0;
  const outcome = [];
  for (const c of clients) {
    total += c.reads;
    same(c.base, board.enroll(scope, d.start, d.items));
    same(c.current, final);
    for (const { k, hits } of c.found) {
      const truth = new Map(d.truth[k]);
      let tp = 0;
      for (const [slot, v] of hits)
        if (truth.has(slot)) {
          same(truth.get(slot), v);
          tp++;
        }
      same(outcome[k], undefined);
      outcome[k] = [truth.size, tp, hits.length - tp];
      if (["journal", "board", "patch", "q1"].includes(method))
        same(hits, d.truth[k]);
    }
  }
  same(outcome.length, cuts.length);
  return { outcome, total };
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
  const ids = cuts.map((_, i) => i);
  const cpu = process.cpuUsage(),
    time = process.hrtime.bigint();
  const clients = await Promise.all(
    (group === "direct" ? ids.map((i) => [i]) : [ids]).map((list) =>
      runClient(method, group, d, list, port, ca),
    ),
  );
  const us = elapsed(time),
    agent = countCPU(cpu);
  const metrics = await ipc({ kind: "stop" });
  const { outcome, total } = score(d, clients, method);
  same(metrics.requests, total);
  same(metrics.connections, group === "reopen" ? total : clients.length);
  return { wake, group, method, us, agent, ...metrics, outcome };
}
function inputs() {
  const data = JSON.parse(
    execFileSync("python3", ["-B", "-m", "optional.catch_share_days"], {
      cwd: root,
      maxBuffer: 16000000,
    }),
  );
  same(data.cuts, cuts);
  return data.days;
}
async function measure(days) {
  const folder = fs.mkdtempSync(path.join(os.tmpdir(), "price-board-"));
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
function audit(doc) {
  same(doc.sources, sources());
  same(doc.cuts, cuts);
  same(doc.days.length, 10);
  same(doc.runs.length, 10 * groups.length * methods.length);
  for (const [wake, n, edits, digest] of doc.days) {
    assert.ok(n > 0 && edits >= 0 && digest.length === 64);
    const rows = doc.runs.filter((r) => r.wake === wake);
    same(
      new Set(rows.map((r) => r.group + "-" + r.method)).size,
      groups.length * methods.length,
    );
    for (const r of rows) {
      assert.ok(groups.includes(r.group) && methods.includes(r.method));
      for (const name of [
        "agent",
        "server",
        "us",
        "prep",
        "plain",
        "gzip",
        "connections",
        "requests",
        "builds",
        "tx",
        "rx",
      ])
        assert.ok(Number.isSafeInteger(r[name]) && r[name] > 0);
      assert.ok(r.rx > r.gzip && r.hits >= 0 && r.hits <= r.requests - 2);
      const clients = r.group === "direct" ? 8 : 1;
      same(r.connections, r.group === "reopen" ? r.requests : clients);
      const max = 1 + schedule(wake, r.method).length;
      assert.ok(r.requests >= 2 * clients && r.requests <= max * clients);
      if (max === 2) same(r.hits, 0);
      const common = rows.find(
        (m) => m.group === "shared" && m.method === r.method,
      );
      same(r.outcome, common.outcome);
      same(r.outcome.length, 8);
      for (const [j, [eligible, correct, fp]] of r.outcome.entries()) {
        same(eligible, rows[0].outcome[j][0]);
        assert.ok(
          correct <= eligible && fp >= 0 && correct >= 0 && fp + eligible <= n,
        );
        if (["q1", "board", "patch", "journal"].includes(r.method))
          same([correct, fp], [eligible, 0]);
      }
    }
  }
}
function summary(doc) {
  for (const g of groups)
    for (const m of methods) {
      const panel = doc.runs.filter((r) => r.group === g && r.method === m);
      const fields = [
        "requests",
        "hits",
        "connections",
        "tx",
        "rx",
        "gzip",
        "prep",
        "agent",
        "server",
        "us",
      ];
      const sum = fields.map((k) => panel.reduce((a, r) => a + r[k], 0));
      const rows = panel.flatMap((r) => r.outcome);
      const scores = [0, 1, 2].map((i) => rows.reduce((a, r) => a + r[i], 0));
      console.log(g, m, ...sum, ...scores);
    }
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
        "outcome",
        "requests",
        "hits",
        "builds",
        "connections",
      ])
        same(r[k], doc.runs[i][k]);
    }
  }
  summary(doc);
}
main().catch((err) => {
  console.error(err);
  process.exitCode = 1;
});
