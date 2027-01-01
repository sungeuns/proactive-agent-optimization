"use strict";
// Drop notifications after actual SDK decoding, without changing the seller or the reader.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const os = require("node:os");
const { createRequire } = require("node:module");
const { setTimeout: delay } = require("node:timers/promises");
const root = path.resolve(__dirname, "..");
process.env.OW_MCP_DIR ||= path.join(root, "artifacts/mcp");
const load = createRequire(path.join(process.env.OW_MCP_DIR, "package.json"));
const sdk = load(
  "./node_modules/@modelcontextprotocol/client/package.json",
).version;
assert.equal(sdk, "2.6.0");
const { Client } = load("@modelcontextprotocol/client");
const { StdioClientTransport } = load("@modelcontextprotocol/client/stdio");
const {
  monitor,
  parseHint,
  publicResponse,
} = require("../tools/offerwatch_renew_firstecho_mcp.cjs");
const kit = process.argv[2] ? path.resolve(process.argv[2]) : undefined;
const period = 700;
const epoch = Math.floor(Date.now() / 1000) - 60;
const result = { sdk, period, cases: [] };
let trace = null;
const original = Client.prototype.setNotificationHandler;
Client.prototype.setNotificationHandler = function (method, ...rest) {
  if (method === "notifications/resources/updated") {
    const fn = rest.pop();
    rest.push((...args) => {
      const i = ++trace.updates;
      if (trace.skip.includes(i)) {
        trace.lost.push(i);
        return;
      }
      return fn(...args);
    });
  }
  return original.call(this, method, ...rest);
};
const send = StdioClientTransport.prototype.send;
StdioClientTransport.prototype.send = function (msg, ...rest) {
  if (msg.method === "resources/read") {
    assert.equal(msg.params.uri, "offerwatch://local/board");
    trace.reads++;
    trace.transport = this;
  }
  return send.call(this, msg, ...rest);
};

async function wait(fn, ms = 5000) {
  const end = Date.now() + ms;
  while (!fn() && Date.now() < end) await delay(10);
  assert.ok(fn(), "missed condition");
}

function hint(n, total, until = epoch + 600) {
  return {
    currency: "KRW",
    ends: [],
    now: [n, epoch, 95000, total - 95000, until],
    recent: [[n, total]],
    sku: "INBOX-0",
  };
}

async function trial(
  home,
  version,
  name,
  periodMs,
  skip,
  initial,
  callback,
  body,
) {
  trace = { reads: 0, updates: 0, skip, lost: [], transport: null };
  const calls = [],
    file = path.join(home, "public.json"),
    ctrl = new AbortController();
  const open = Date.now();
  let active = 0,
    maxActive = 0;
  const elapsed = () => Date.now() - open;
  function publish(h) {
    fs.writeFileSync(file + ".new", JSON.stringify(h), {
      flag: "wx",
      mode: 0o600,
    });
    fs.renameSync(file + ".new", file);
    return elapsed();
  }
  publish(initial);
  const sub = await monitor({
    file,
    kit,
    periodMs,
    version,
    signal: ctrl.signal,
    onHint: async (h, ctx) => {
      maxActive = Math.max(maxActive, ++active);
      try {
        const seq = h.now[0];
        calls.push({ seq, reason: ctx.reason, ms: elapsed() });
        return await callback(h, ctx, calls);
      } finally {
        active--;
      }
    },
  });
  let info;
  try {
    info = await body({ calls, publish, sub, ctrl, elapsed });
  } finally {
    await sub.stop();
  }
  const stats = sub.stats();
  assert.equal(active, 0);
  assert.equal(maxActive, 1);
  assert.equal(stats.delivered, calls.length);
  assert.equal(stats.reads, trace.reads);
  assert.equal(stats.notices, trace.updates - trace.lost.length);
  assert.deepEqual(trace.lost, skip);
  assert.equal(calls[0].reason, "start");
  return {
    name,
    periodMs,
    serverReads: trace.reads,
    events: trace.updates,
    lost: trace.lost,
    calls,
    stats,
    maxActive,
    ...info,
  };
}
const seqs = (calls) => calls.map((x) => x.seq);
async function missed(home, v, ms) {
  return trial(
    home,
    v,
    ms ? "periodic" : "events",
    ms,
    [1, 3],
    hint(1, 100000),
    () => "accepted",
    async ({ publish, calls, elapsed }) => {
      publish(hint(2, 100001));
      await wait(() => trace.updates === 1);
      publish(hint(3, 100002));
      await wait(() => trace.updates === 2 && seqs(calls).includes(3));
      const latest = hint(4, 100000);
      latest.recent.unshift([3, 100002]);
      const at = publish(latest);
      await wait(() => trace.updates === 3);
      await delay(2 * period + 60);
      const found = calls.find((x) => x.seq === 4);
      assert.equal(!!found, ms > 0);
      if (found) assert.equal(found.reason, "periodic");
      assert.equal(seqs(calls).filter((i) => i === 4).length, ms ? 1 : 0);
      return {
        publishedMs: at,
        delayMs: found ? found.ms - at : null,
        observedUntilMs: elapsed(),
      };
    },
  );
}

async function retry(home, v) {
  const statuses = [];
  let match = null;
  return trial(
    home,
    v,
    "retry",
    160,
    [],
    hint(5, 99999),
    (h, _ctx, calls) => {
      const reply = publicResponse(h, match);
      match = reply.etag;
      statuses.push(reply.status);
      if (calls.length === 1) return "retry";
      if (calls.length === 2) throw Error("simulated host failure");
      return "accepted";
    },
    async ({ calls, sub }) => {
      await wait(() => sub.stats().duplicates > 0);
      assert.deepEqual(seqs(calls), [5, 5, 5]);
      assert.equal(sub.stats().retries, 2);
      assert.deepEqual(statuses, [200, 304, 304]);
      return { statuses };
    },
  );
}

async function connection(home, v) {
  return trial(
    home,
    v,
    "reconnect",
    0,
    [],
    hint(9, 100000),
    () => "accepted",
    async ({ sub, calls, publish }) => {
      await trace.transport.close();
      publish(hint(8, 100001));
      await sub.check();
      assert.equal(sub.stats().subscriptions, 2);
      assert.equal(sub.stats().errors, 1);
      publish(hint(9, 100002));
      await sub.check();
      assert.equal(calls.length, 1);
      publish({ ...hint(10, 100001), limit: 99999, cart: {} });
      await sub.check();
      assert.equal(calls.length, 1);
      publish(hint(10, 100000, epoch + 10));
      await sub.check();
      assert.equal(calls.length, 1);
      await trace.transport.close();
      publish(hint(11, 100001));
      await sub.check();
      assert.deepEqual(seqs(calls), [9, 11]);
      assert.equal(calls[1].reason, "reconnect");
      assert.equal(sub.stats().subscriptions, 3);
      assert.ok(sub.stats().errors >= 4);
    },
  );
}

async function overlap(home, v) {
  let release;
  const slow = new Promise((resolve) => {
    release = resolve;
  });
  let interrupted = false;
  return trial(
    home,
    v,
    "slow",
    180,
    [],
    hint(14, 100002),
    async (h, { signal }) => {
      if (h.now[0] === 15) await slow;
      if (h.now[0] === 17) {
        await new Promise((resolve) =>
          signal.addEventListener("abort", resolve, { once: true }),
        );
        interrupted = signal.aborted;
      }
      return "accepted";
    },
    async ({ publish, sub, calls, ctrl }) => {
      publish(hint(15, 100001));
      await wait(() => calls.length === 2);
      const tick = sub.stats().ticks;
      const queued = Array.from({ length: 32 }, () => sub.check());
      publish(hint(16, 100000));
      await wait(() => sub.stats().ticks >= tick + 2 && trace.updates >= 2);
      assert.deepEqual(seqs(calls), [14, 15]);
      assert.ok(sub.stats().coalesced >= 32);
      release();
      await Promise.all(queued);
      assert.deepEqual(seqs(calls), [14, 15, 16]);
      publish(hint(17, 99999));
      await wait(() => calls.length === 4);
      ctrl.abort();
      await sub.stop();
      assert.ok(interrupted);
      const before = sub.stats();
      publish(hint(18, 99998));
      await sub.check();
      await delay(225);
      assert.deepEqual(sub.stats(), before);
      assert.deepEqual(seqs(calls), [14, 15, 16, 17]);
      assert.equal(before.accepted, 3);
      return { interrupted };
    },
  );
}
(async () => {
  const base = hint(1, 100000);
  const canonical = JSON.stringify(base);
  assert.ok(Object.isFrozen(parseHint(canonical).recent[0]));
  for (const bad of [
    { ...base, secret: 42 },
    { ...base, recent: [[1, 99999]] },
    { ...base, ends: [[2, 100001]] },
    { ...base, sku: "OTHER" },
  ])
    assert.throws(() => parseHint(JSON.stringify(bad)));
  assert.throws(() => parseHint(canonical.replace("{", '{"sku":"INBOX-0",')));
  for (const file of [
    "https://offerwatch.invalid",
    "./public.json",
    "file:///foo",
  ])
    await assert.rejects(monitor({ file, kit, onHint: () => "accepted" }));
  for (const version of ["2025-11-25", "2026-07-28"]) {
    const home = fs.realpathSync(
      fs.mkdtempSync(path.join(os.tmpdir(), "ow-echo-")),
    );
    try {
      const events = await missed(home, version, 0);
      const periodic = await missed(home, version, period);
      const repeated = await retry(home, version);
      const resumed = await connection(home, version);
      const slow = await overlap(home, version);
      result.cases.push({
        version,
        trials: [events, periodic, repeated, resumed, slow],
      });
    } finally {
      fs.rmSync(home, { recursive: true, force: true });
    }
  }
  console.log(JSON.stringify(result));
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
