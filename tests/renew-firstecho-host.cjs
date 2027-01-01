"use strict";
// Real Node MCP client, seller subprocess, private Python agent and SQLite.
// Only the cart response and local display system are fixtures.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { createRequire } = require("node:module");
const { setTimeout: delay } = require("node:timers/promises");
const { promisify } = require("node:util");
const exec = promisify(require("node:child_process").execFile);

const root = path.resolve(__dirname, "..");
process.env.OW_MCP_DIR ||= path.join(root, "artifacts/mcp");
const load = createRequire(path.join(process.env.OW_MCP_DIR, "package.json"));
const sdk = load(
  "./node_modules/@modelcontextprotocol/client/package.json",
).version;
assert.equal(sdk, "2.6.0");
const { Client } = load("@modelcontextprotocol/client");
const { StdioClientTransport } = load("@modelcontextprotocol/client/stdio");
const kit = process.argv[2] ? path.resolve(process.argv[2]) : undefined;
const home = fs.realpathSync(
  fs.mkdtempSync(path.join(os.tmpdir(), "ow-echo-host-")),
);
const key = "offerwatch-firstwindow";
const sku = "INBOX-0";
const shop = "private-test-only";
let suppress = false,
  lost = 0,
  publicRequests = 0,
  privateFields = 0;
const send = StdioClientTransport.prototype.send;
StdioClientTransport.prototype.send = function (msg, ...rest) {
  publicRequests++;
  if (
    /private-test-only|"(watch|cart|ticket|limit|receipt|checked_ms|total|shown_ms|quantity|headers)"\s*:/.test(
      JSON.stringify(msg),
    )
  )
    privateFields++;
  return send.call(this, msg, ...rest);
};
const original = Client.prototype.setNotificationHandler;
Client.prototype.setNotificationHandler = function (name, ...args) {
  if (name === "notifications/resources/updated") {
    const fn = args.pop();
    args.push((...input) => {
      if (suppress) {
        lost++;
        return;
      }
      return fn(...input);
    });
  }
  return original.call(this, name, ...args);
};

async function loadHost() {
  if (!kit) return require("../tools/offerwatch_renew_firstecho_host.cjs");
  for (const part of ["host", "mcp"]) {
    const name = "offerwatch_renew_firstecho_" + part + ".cjs";
    const { stdout: data } = await exec(
      "python3",
      [
        "-I",
        "-B",
        "-S",
        "-c",
        "import sys,zipfile;sys.stdout.buffer.write(zipfile.ZipFile(sys.argv[1]).read('tools/'+sys.argv[2]))",
        kit,
        name,
      ],
      { encoding: "buffer", timeout: 5000 },
    );
    assert.ok(data.equals(fs.readFileSync(path.join(root, "tools", name))));
    fs.writeFileSync(path.join(home, name), data, { flag: "wx", mode: 0o600 });
  }
  return require(path.join(home, "offerwatch_renew_firstecho_host.cjs"));
}

function setup(name) {
  const db = path.join(home, name + ".db"),
    file = path.join(home, name + ".json");
  const now = Math.floor(Date.now() / 1000) - 2;
  const watch = { shop, sku, enabled: true, limit: 100000, until: now + 90 };
  const start = [1, now, 95000, 5000, now + 60];
  const final = [3, now + 1, 95000, 5000, now + 60];
  const results = { calls: [], receipts: new Map() };
  function quote(row = final) {
    return {
      shop,
      sku,
      stock: true,
      price: row[2],
      fee: row[3],
      total: row[2] + row[3],
      currency: "KRW",
      quantity: 1,
      errors: [],
      checked_ms: Date.now(),
      extensions: {
        [key]: { sku, currency: "KRW", now: row, after: 0, peak: [] },
      },
    };
  }
  function publish(row = final) {
    const recent = [[row[0], 100000]];
    if (row[0] === 3) recent.unshift([2, 100001]);
    fs.writeFileSync(
      file + ".next",
      JSON.stringify({ sku, currency: "KRW", now: row, recent, ends: [] }),
      { flag: "wx", mode: 0o600 },
    );
    fs.renameSync(file + ".next", file);
  }
  function cart(data, { signal }) {
    assert.ok(!signal.aborted);
    assert.deepEqual(data, { headers: {} });
    results.calls.push("cart");
    return quote();
  }
  function show(data, { signal }) {
    assert.ok(!signal.aborted);
    assert.equal(data.total, 100000);
    assert.equal(data.seq, 3);
    assert.equal(data.sku, sku);
    const shown_ms = Date.now();
    assert.ok(data.start <= shown_ms && shown_ms < data.before_ms);
    assert.ok(!results.receipts.has(data.ticket));
    const receipt = {
      ticket: data.ticket,
      seq: data.seq,
      total: data.total,
      shown_ms,
    };
    results.calls.push("show");
    results.receipts.set(data.ticket, receipt);
    return receipt;
  }
  function lookup({ ticket }) {
    results.calls.push("lookup");
    return results.receipts.get(ticket) ?? null;
  }
  publish(start);
  return {
    registration: { db, kit, watch, cart: quote(start) },
    config: { db, kit, file, cart, show, lookup, periodMs: 200 },
    publish,
    results,
    start,
    quote,
  };
}
async function waitUntil(fn, timeout = 5000) {
  const end = Date.now() + timeout;
  while (!fn() && Date.now() < end) await delay(10);
  assert.ok(fn(), "missing event");
}

async function recover(host) {
  const { registration, config, publish, results } = setup("recover");
  assert.deepEqual(await host.register(registration), {
    action: "registered",
    seq: 1,
  });
  assert.equal(fs.statSync(config.db).mode & 0o777, 0o600);
  let fail = true;
  const sub = await host.subscribe({
    ...config,
    periodMs: 500,
    cart(...args) {
      if (fail) {
        fail = false;
        results.calls.push("miss");
        throw Error("simulated failed cart");
      }
      return config.cart(...args);
    },
  });
  try {
    suppress = true;
    publish();
    await waitUntil(() => lost === 1);
    await waitUntil(() => results.calls.includes("show"));
    const r = await sub.done;
    assert.equal(r.action, "done");
    assert.equal(r.seq, 3);
    assert.deepEqual(results.calls, ["miss", "cart", "show"]);
    assert.deepEqual(await host.status(config), { action: "inactive" });
    const s = sub.stats();
    assert.equal(s.public200, 2);
    assert.equal(s.public304, 1);
    assert.equal(s.carts, 2);
    assert.equal(s.failed, 1);
    assert.equal(s.shows, 1);
    assert.equal(s.mcp.notices, 0);
    assert.equal(s.mcp.accepted, 2);
    return s;
  } finally {
    suppress = false;
    await sub.stop();
  }
}
async function interrupted(host) {
  const { registration, config, publish, results } = setup("resume");
  await host.register(registration);
  const ctrl = new AbortController();
  const sub = await host.subscribe({
    ...config,
    signal: ctrl.signal,
    show(...args) {
      config.show(...args);
      ctrl.abort(); // receipt exists, Python has not received it
      throw Error("lost connection");
    },
  });
  try {
    publish();
    await waitUntil(() => ctrl.signal.aborted);
    assert.equal((await sub.done).action, "stopped");
    assert.deepEqual(await host.status(config), {
      action: "watching",
      pending: true,
    });
  } finally {
    await sub.stop();
  }
  // Lose the seller snapshot too. Recovery must ask for the local ticket first.
  fs.renameSync(config.file, config.file + ".moved");
  const next = await host.subscribe(config);
  try {
    assert.equal((await next.done).action, "done");
    assert.deepEqual(results.calls, ["cart", "show", "lookup"]);
    assert.equal(results.receipts.size, 1);
    assert.equal(next.stats().lookups, 1);
    assert.equal(next.stats().mcp, null);
    assert.deepEqual(await host.status(config), { action: "inactive" });
    return { calls: results.calls, resume: next.stats() };
  } finally {
    await next.stop();
  }
}
async function cancelled(host) {
  const { config, registration, publish, results } = setup("revoke");
  await host.register(registration);
  let entered = false,
    aborted = false;
  const sub = await host.subscribe({
    ...config,
    cart: async (_data, { signal }) => {
      entered = true;
      await new Promise((resolve) =>
        signal.addEventListener("abort", resolve, { once: true }),
      );
      aborted = signal.aborted;
      return null;
    },
  });
  try {
    await assert.rejects(host.subscribe(config));
    publish();
    await waitUntil(() => entered);
    assert.equal((await host.cancel(config)).action, "cancelled");
    assert.equal((await sub.done).action, "cancelled");
    assert.ok(aborted);
    await sub.check();
    assert.equal(sub.stats().shows, 0);
    assert.deepEqual(results.calls, []);
    assert.deepEqual(await host.status(config), { action: "inactive" });
    return { aborted };
  } finally {
    await sub.stop();
  }
}

async function absentReceipt(host) {
  const { config, registration, publish, quote, start, results } =
    setup("absent");
  await host.register(registration);
  publish();
  const old = await host.subscribe({
    ...config,
    periodMs: 0,
    cart: () => quote(start),
  });
  await old.stop();
  assert.equal(old.stats().failed, 1);
  assert.equal(old.stats().shows, 0);
  await assert.rejects(host.subscribe({ ...config, lookup: undefined }));
  const sub = await host.subscribe({
    ...config,
    periodMs: 0,
    show: () => null,
  });
  try {
    assert.deepEqual(await host.status(config), {
      action: "watching",
      pending: true,
    });
    await sub.check();
    assert.equal(sub.stats().lookups, 1);
    assert.equal(sub.stats().shows, 2);
    assert.equal(results.receipts.size, 0);
    assert.equal((await sub.cancel()).action, "cancelled");
    return { lookups: sub.stats().lookups, recorded: results.receipts.size };
  } finally {
    await sub.stop();
  }
}

async function transient(host) {
  const measured = {};
  for (const name of [
    "recover",
    "stillDown",
    "disabled",
    "thrown",
    "price",
    "stale",
    "expiry",
    "replaced",
    "cancel",
  ]) {
    const { config, registration, publish, quote, start } = setup(
      "temporary-" + name,
    );
    await host.register(registration);
    const last = quote().extensions[key].now;
    if (name === "expiry") last[4] = Math.floor(Date.now() / 1000) + 3;
    publish(last);
    const reasons = [];
    const pending = host.subscribe({
      ...config,
      periodMs: 0,
      retryMs:
        name === "disabled"
          ? 0
          : name === "expiry"
            ? 4000
            : name === "cancel"
              ? 1000
              : 40,
      cart: async (data, ctx) => {
        reasons.push(ctx.reason);
        if (name === "thrown") throw new Error("host refused");
        if (name === "price") return { ...quote(), total: 100001 };
        if (name === "stale") return quote(start);
        if (name === "replaced") publish(last);
        if (name === "recover" && reasons.length === 2)
          return config.cart(data, ctx);
        return null;
      },
    });
    if (name === "cancel") {
      await waitUntil(() => reasons.length === 1);
      await delay(40);
      assert.equal((await host.cancel(config)).action, "cancelled");
    }
    const sub = await pending;
    try {
      const s = sub.stats();
      const expected = ["recover", "stillDown"].includes(name) ? 2 : 1;
      assert.equal(s.carts, expected, name);
      assert.equal(s.fastRetries, expected - 1, name);
      assert.deepEqual(
        reasons,
        expected === 2 ? ["start", "retry"] : ["start"],
      );
      assert.equal(s.shows, name === "recover" ? 1 : 0, name);
      if (name === "recover") {
        assert.equal((await sub.done).action, "done");
        assert.equal(s.public304, 1);
        assert.equal(s.mcp.reads, 1);
      }
      measured[name] = { carts: s.carts, shown: s.shows };
    } finally {
      await sub.stop();
    }
  }
  return measured;
}

(async () => {
  const host = await loadHost();
  const recovered = await recover(host);
  const resumed = await interrupted(host);
  const withdrawn = await cancelled(host);
  const noReceipt = await absentReceipt(host);
  const fast = await transient(host);
  assert.equal(lost, 1);
  assert.ok(publicRequests > 0);
  assert.equal(privateFields, 0);
  console.log(
    JSON.stringify({
      sdk,
      lost,
      publicRequests,
      privateFields,
      recovered,
      resumed,
      withdrawn,
      noReceipt,
      fast,
    }),
  );
})()
  .catch((error) => {
    console.error(error);
    process.exitCode = 1;
  })
  .finally(() => fs.rmSync(home, { recursive: true, force: true }));
