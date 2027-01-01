"use strict";
const assert = require("node:assert/strict"),
  fs = require("node:fs"),
  path = require("node:path");
const { setTimeout: delay } = require("node:timers/promises");
const { serve, feed } = require("../tools/rejoin_serve.cjs"),
  { run } = require("../tools/refill_agent.cjs");
const name = path.resolve(__dirname, "../results/measured/refill-wire.json");
const scope = { store: "shop", country: "KR", currency: "KRW", edition: "winter" };
const digest = (s) => require("node:crypto").createHash("sha256").update(s).digest("hex");
const pin = "4fc082bc23259f1f42d3d32f11cfeae8e2553a7ef97f111e86081907b40778fa";
const plan = path.resolve(__dirname, "../research/refill-wire-plan.ko.md");
function monitor(source) {
  const { attach } = source;
  const sockets = new Set(),
    connections = [];
  source.attach = (res, twice) => {
    const sock = res.socket;
    assert(!sockets.has(sock));
    sockets.add(sock);
    const p = connections.length;
    const link = { get: sock.bytesRead, sse: 0, framing: 0, amounts: [], close: false };
    connections.push(link);
    const write = res.write.bind(res);
    res.write = (text, ...args) => {
      const before = sock.bytesWritten;
      const written = write(text, ...args);
      if (text.startsWith("retry: ")) link.start = sock.bytesWritten - before;
      else {
        assert(text.startsWith("data: "));
        link.amounts.push(Buffer.byteLength(text) - 8);
        link.sse += Buffer.byteLength(text);
        link.framing += sock.bytesWritten - before - Buffer.byteLength(text);
      }
      return written;
    };
    res.once("close", () => {
      link.close = true;
      link.response = sock.bytesWritten;
      link.finish = link.response - link.start - link.sse - link.framing;
      assert.equal(link.get, sock.bytesRead);
    });
    attach(res, twice);
    assert.equal(p + 1, connections.length);
  };
  return connections;
}
const sku = (i) => "S" + String(i).padStart(3, "0");
async function trial(n, problem, arm, sparse = false) {
  const source = feed(),
    conns = monitor(source);
  const server = await serve({ source, port: 0, approved: true });
  const port = Number(new URL(server.url).port);
  const start = Date.now(),
    end = start + 950;
  const grants = Array.from({ length: n }, (_, i) => ({
    scope,
    item: sku(i),
    localId: "grant" + i,
    approved: true,
    price: "110000",
    unitLimit: "97000",
    ceiling: "100000",
    registeredStep: 0,
    registeredAt: start - 2000,
    until: start + 6000,
    maxAge: 2600,
    reserve: 25,
    depth: 2,
    format: "meter-1",
    maxChecks: 2,
  }));
  const rows = grants.slice(0, sparse ? 1 : n).map((s) => [s.item, "97000", "100000"]);
  const failCount = problem === "none" ? 0 : problem === "one" ? 1 : rows.length;
  let calls = 0;
  const hits = new Map(),
    stats = {};
  const tasks = arm === "separate" ? grants.map((x) => [x]) : [grants];
  const stop = new AbortController();
  try {
    source.publish({ scope, rows, step: 1, depth: 2, observedAt: start, validUntil: end });
    const work = tasks.map((set) =>
      run({
        port,
        grants: set,
        signal: stop.signal,
        retries: 0,
        timeoutMs: 5000,
        concurrency: 4,
        recovery: arm === "repeat" ? "repeat" : "reopen",
        async save() {},
        async quote(task) {
          calls++;
          if (task.step === 1 && Number(task.item.slice(1)) < failCount) return null;
          return {
            ...scope,
            forTask: task,
            step: task.step,
            item: task.item,
            quantity: 1,
            available: true,
            price: "97000",
            extra: "3000",
            total: "100000",
            observedAt: Date.now(),
          };
        },
        async report(t) {
          assert(!hits.has(t.item));
          hits.set(t.item, t.step);
        },
      }),
    );
    const done = Promise.all(work);
    done.catch(() => {});
    if (failCount || sparse) {
      await delay(Math.max(0, end + 45 - Date.now()));
      assert.equal(calls, rows.length);
      assert.equal(hits.size, rows.length - failCount);
      const observedAt = Date.now();
      assert.equal(
        source.publish({ scope, rows, step: 2, depth: 2, observedAt, validUntil: observedAt + 2000 }),
        null,
      );
    }
    if (sparse) {
      for (let i = 0; i < 100 && hits.size !== rows.length; i++) await delay(5);
      await delay(25);
      source.stop();
    }
    await done;
    for (let i = 0; i < 100 && !conns.every((c) => c.close); i++) await delay(5);
    assert(conns.every((c) => c.close));
    assert.equal(calls, rows.length + failCount);
    assert.equal(hits.size, rows.length);
    for (let i = 0; i < rows.length; i++) assert.equal(hits.get(sku(i)), i < failCount ? 2 : 1);
    assert.equal(
      conns.length,
      (arm === "separate" ? n : 1) +
        (arm === "repeat" ? 0 : arm === "separate" ? failCount : Number(failCount > 0)),
    );
    const sum = (k) => conns.reduce((s, c) => s + c[k], 0);
    for (const k of ["get", "start", "sse", "framing", "finish", "response"]) stats[k] = sum(k);
    return {
      n,
      problem,
      arm,
      sparse,
      calls,
      first: hits.size - failCount,
      second: failCount,
      links: conns.length,
      payload: conns.flatMap((c) => c.amounts).sort((a, b) => a - b),
      ...stats,
      total: stats.get + stats.response,
    };
  } finally {
    stop.abort();
    await server.close();
  }
}
async function measure() {
  const cases = [];
  for (const n of [1, 5, 10, 25, 100]) {
    const arms = n === 100 ? ["shared", "repeat"] : ["separate", "shared", "repeat"];
    for (const issue of ["none", "one", "all"]) {
      const data = await Promise.all(arms.map((a) => trial(n, issue, a)));
      console.log(
        n,
        issue,
        data.map((x) => x.total),
      );
      cases.push(...data);
    }
    if (n === 25) cases.push(...(await Promise.all(arms.map((a) => trial(n, "one", a, true)))));
  }
  return { plan: digest(fs.readFileSync(plan)), runtime: process.version, cases };
}
async function main() {
  const cmd = process.argv[2];
  if (cmd === "--sample") {
    for (const x of ["shared", "repeat"]) console.log(await trial(5, "one", x));
    return;
  }
  if (cmd === "--measure" || cmd === "--repeat") {
    const d = await measure();
    const buf = JSON.stringify(d, null, 2) + "\n";
    if (cmd === "--measure") fs.writeFileSync(name, buf, { flag: "wx" });
    else assert.equal(buf, fs.readFileSync(name, "utf8"));
  }
  const raw = fs.readFileSync(name),
    stored = JSON.parse(raw);
  if (cmd !== "--measure") assert.equal(digest(raw), pin);
  assert.equal(stored.plan, digest(fs.readFileSync(plan)));
  console.log(digest(raw));
}
if (require.main === module)
  main().catch((e) => {
    console.error(
      String(e).slice(0, 220),
      e.stack
        ?.split("\n")
        .filter((l) => l.includes(" at "))
        .slice(-7),
    );
    process.exitCode = 1;
  });
module.exports = { trial, measure, monitor };
