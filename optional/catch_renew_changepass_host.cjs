"use strict";
// No network or production configuration. Public data is generated from a
// 64-position seller history. Only the device sees the watch subset.
const fs = require("node:fs");
const assert = require("node:assert/strict");
const { isDeepStrictEqual: equal } = require("node:util");
const { spawnSync } = require("node:child_process");
const { setTimeout: sleep } = require("node:timers/promises");
const { createHash } = require("node:crypto");
const q = require("/lab/queueonce.cjs"),
  cp = require("/lab/changepass.cjs");
const root = "/lab/openclaw",
  entry = root + "/dist/agents/agent-bundle-mcp-runtime.js";
const file = "/tmp/device/w.json",
  receipts = "/tmp/device/receipts.json";
const control = "/tmp/private/control.sqlite",
  db = "/tmp/private/queue.sqlite",
  cases = "/tmp/private/cases.sqlite";
const board = "/tmp/price.json",
  trusted = "/tmp/head.json";
const cfg = { mcp: { servers: { prices: q.server(file) } } };
const options = { ttlMs: 2500, timeoutMs: 6000 };
const scope = "shop-pack-v1",
  guard = "guest-3-cap292";
const skus = Array.from(
  { length: 64 },
  (_, i) => "OW-" + String(i + 1).padStart(2, "0"),
);
const watch = [...skus.slice(0, 31), skus[63]];
const read = (path) => JSON.parse(fs.readFileSync(path));
function write(path, data) {
  fs.writeFileSync("/tmp/new-value", JSON.stringify(data));
  fs.renameSync("/tmp/new-value", path);
}
async function open(id) {
  const { createSessionMcpRuntime } = await import(entry);
  const rt = await createSessionMcpRuntime({
    sessionId: "changepass-" + id,
    cfg,
    workspaceDir: "/tmp/workspace",
    manifestRegistry: { plugins: [] },
  });
  const catalog = await rt.getCatalog();
  assert.deepEqual(catalog.tools, []);
  assert.deepEqual(Object.keys(catalog.servers), ["prices"]);
  assert.deepEqual(
    (await rt.listResources("prices", {})).map((x) => x.uri),
    [q.uri],
  );
  return rt;
}
async function stop(rt) {
  await rt.dispose();
  await rt.joinCleanup?.();
}
async function pool(items, perform) {
  const results = [];
  let next = 0;
  await Promise.all(
    Array.from({ length: Math.min(items.length, 6) }, async () => {
      while (next < items.length) {
        const i = next++;
        results[i] = await perform(items[i], i);
      }
    }),
  );
  return results;
}
function monitor(rt, stats, before) {
  return {
    async readResource(name, uri) {
      assert.equal(name, "prices");
      assert.equal(uri, q.uri);
      before?.(stats.reads);
      stats.reads++;
      const response = await rt.readResource(name, uri);
      const body = JSON.parse(response.contents[0].text);
      assert.equal(body.state, "ready");
      assert.ok(body.items.every((r) => equal(Object.keys(r), ["sku"])));
      return response;
    },
  };
}
function initial() {
  return Object.fromEntries(
    skus.map((sku) => [
      sku,
      { unit: 96000, fee: 0, shipping: 4000, stock: 5, held: 2, promo: true },
    ]),
  );
}
function setup(items) {
  const now = Date.now();
  const base = { scope, skus, seq: 11, at: now, until: now + 90000 };
  write(board, initial());
  write(file, {
    format: "OfferWatch-Recheck-1",
    watches: items.map((sku) => ({
      sku,
      state: "active",
      receivedAt: now,
      until: now + 120000,
      cost: 25,
      hint: { reviewAt: now },
    })),
  });
  return base;
}
function publish(history) {
  const head = { scope, seq: 11 + history.length - 1, at: Date.now() };
  let mask = 0n;
  for (let r = 1; r < history.length; r++) {
    skus.forEach((sku, i) => {
      if (!equal(history[r - 1][sku], history[r][sku])) mask |= 1n << BigInt(i);
    });
  }
  write(board, history.at(-1));
  write(trusted, head);
  const signal = {
    scope,
    from: 11,
    to: head.seq,
    through: head.at,
    bits: mask.toString(16).padStart(16, "0"),
    complete: true,
  };
  return { head, signal };
}
function move(sku) {
  const actual = read(board),
    prior = read(trusted);
  // Cancel any temporary unit discount and charge one won above the cap.
  actual[sku].unit = 96000;
  actual[sku].fee = 1;
  write(board, actual);
  write(trusted, {
    scope,
    seq: prior.seq + 1,
    at: Math.max(Date.now(), prior.at + 1),
  });
}
function quote(req, cap = 292000) {
  assert.deepEqual(Object.keys(req).sort(), [
    "event",
    "signal",
    "sku",
    "until",
  ]);
  assert.ok(!req.signal.aborted && Date.now() < req.until);
  const row = read(board)[req.sku];
  return row.promo &&
    row.stock - row.held >= 3 &&
    3 * row.unit + row.shipping + row.fee <= cap
    ? "accept"
    : "reject";
}
async function stage(rt, path, base, sku, event) {
  const item = { sku, event, receivedAt: base.at };
  const answer = await q.stage(rt, file, path, item, quote, options);
  assert.equal(answer.state, "queued");
  assert.equal(answer.checks, 1);
  assert.equal(answer.display, "none");
  return { ...item, guard, base };
}
async function approved(path) {
  const result = await q.pending(file, path);
  assert.equal(result.state, "ready");
  return result.items;
}
async function register() {
  const rt = await open(1);
  const stats = { reads: 0 };
  try {
    const base = setup(watch);
    const monitor1 = monitor(rt, stats);
    const proof = await pool(watch, (sku) =>
      stage(monitor1, db, base, sku, "sale"),
    );
    write(receipts, Object.fromEntries(proof.map((row) => [row.sku, row])));
    await pool(watch, (sku) => stage(monitor1, control, base, sku, "sale"));
    return { base, checks: proof.length * 2, ...stats };
  } finally {
    await stop(rt);
  }
}
function display(req, shown) {
  assert.ok(req.until > Date.now() && !req.signal.aborted);
  shown.push(req.sku);
}
async function compare(rts, start) {
  const staged = await approved(db),
    all = await approved(control);
  assert.deepEqual(staged, all);
  assert.deepEqual(
    staged.map((r) => r.sku),
    watch,
  );
  const h11 = read(board),
    h12 = structuredClone(h11);
  h12[skus[63]].held = 3;
  const h13 = structuredClone(h12);
  h13[skus[63]].held = 2;
  h13[skus[2]].fee = 1;
  const h14 = structuredClone(h13);
  // The history's top position changes twice and is back to its original value.
  const { head, signal } = publish([h11, h12, h13, h14]);
  const decision = await cp.plan(
    { base: start.base, head, signal, watch },
    options,
  );
  assert.deepEqual(decision.verify, ["OW-03", "OW-64"]);
  const privateProof = read(receipts);
  async function run(use) {
    const stats = { reads: 0 },
      live = [],
      shown = [],
      reused = [],
      rejected = [];
    let snapshots = 0;
    const origin = use ? head.at : Date.now();
    const verify = async (req) => {
      live.push(req.sku);
      await sleep(80, undefined, { signal: req.signal });
      return quote(req);
    };
    const onDisplay = (req) => display(req, shown);
    const current = (req) => {
      snapshots++;
      return { head: read(trusted), guard, approved: privateProof[req.sku] };
    };
    await pool(use ? staged : all, async (item, i) => {
      const session = monitor(rts[i % rts.length], stats);
      const result = use
        ? await cp.present(
            session,
            file,
            db,
            item,
            decision,
            { current, verify, onDisplay },
            options,
          )
        : await q.present(
            session,
            file,
            control,
            item,
            verify,
            onDisplay,
            options,
          );
      assert.equal(result.checks, 1);
      assert.equal(result.waits, 0);
      if (result.route === "reuse") reused.push(item.sku);
      if (result.state === "rejected") rejected.push(item.sku);
      else {
        assert.equal(result.state, "won");
        assert.equal(result.display, "returned");
      }
    });
    const elapsed = Date.now() - origin;
    assert.deepEqual(await approved(use ? db : control), []);
    return {
      ...stats,
      live: live.sort(),
      reused: reused.sort(),
      shown: shown.sort(),
      rejected: rejected.sort(),
      snapshots,
      elapsed,
    };
  }
  const filtered = await run(true);
  const direct = await run(false);
  return {
    mask: signal.bits,
    positions: skus.length,
    planned: decision.reuse.length,
    endpoint: watch.filter((s) => !equal(h11[s], h14[s])),
    history: [h11, h12, h13, h14].map((h) => [
      h[skus[2]].fee,
      h[skus[63]].stock - h[skus[63]].held,
    ]),
    filtered,
    direct,
  };
}
async function example(rt, kind) {
  const sku = skus[0],
    item = { sku, event: kind };
  const base = setup([sku]);
  const approvedRow = await stage(rt, cases, base, sku, kind);
  const first = read(board),
    last = structuredClone(first);
  if (["gap", "scope", "missing", "dishonest"].includes(kind))
    last[sku].fee = 1;
  if (["revoke", "during"].includes(kind)) last[sku].unit -= 100;
  const { head, signal } = publish([first, last]);
  const input = { base, head, signal, watch: [sku] };
  const record = {};
  if (kind === "gap") signal.complete = false;
  if (kind === "scope") signal.scope = "different-pack";
  if (kind === "missing") input.signal = null;
  if (kind === "dishonest") {
    const lying = await cp.plan(
      { ...input, signal: { ...signal, bits: "0000000000000000" } },
      options,
    );
    record.untrustedReuse = lying.reuse;
    input.signal = null;
  }
  const decision = await cp.plan(input, options);
  record.plan = [decision.why, decision.reuse.length];
  if (kind === "drift") move(sku);
  if (kind === "delay") {
    await sleep(Math.max(1, head.at + 3020 - Date.now()));
    record.age = Date.now() - head.at;
    // Simulate a seller-price change before the delayed host gets a fresh head.
    last[sku].fee = 1;
    write(board, last);
  }
  let changed = false;
  async function attempt() {
    const stats = { reads: 0 },
      live = [],
      shown = [];
    const runtime = monitor(rt, stats, (n) => {
      if (kind === "late" && n === 1) move(sku);
    });
    const result = await cp.present(
      runtime,
      file,
      cases,
      item,
      decision,
      {
        current: () => ({
          head: read(trusted),
          guard: kind === "private" ? "cap-changed" : guard,
          approved: kind === "noReceipt" ? null : approvedRow,
        }),
        verify: (req) => {
          const verdict = quote(req, kind === "private" ? 291999 : 292000);
          live.push(verdict);
          if (kind === "revoke") {
            const doc = read(file);
            doc.watches[0].state = "revoked";
            write(file, doc);
          }
          if (kind === "during" && !changed) {
            changed = true;
            move(sku);
          }
          return verdict;
        },
        onDisplay: (req) => display(req, shown),
      },
      options,
    );
    assert.equal(result.liveCalls, live.length);
    return [
      result.route,
      live,
      result.state,
      result.display,
      shown.length,
      stats.reads,
      (await approved(cases)).length,
    ];
  }
  record.first = await attempt();
  if (kind === "during" || kind === "late") record.next = await attempt();
  return record;
}
async function trial() {
  process.umask(0o077);
  assert.equal(process.env.HOME, "/tmp/home");
  assert.equal(fs.existsSync("/tmp/config.json"), false);
  const interfaces = fs
    .readFileSync("/proc/net/dev", "utf8")
    .trim()
    .split("\n")
    .slice(2)
    .map((line) => line.split(":")[0].trim());
  assert.deepEqual(interfaces, ["lo"]);
  const trace = {
    interfaces,
    openclaw: JSON.parse(fs.readFileSync(root + "/package.json")).version,
    node: process.versions.node,
    python: spawnSync("/usr/bin/python3", ["-V"], { env: {}, encoding: "utf8" })
      .stdout.trim()
      .split(" ")[1],
    entry: createHash("sha256").update(fs.readFileSync(entry)).digest("hex"),
    tools: 0,
    model_calls: 0,
    sent: 0,
  };
  for (const folder of ["/tmp/private", "/tmp/device"])
    fs.mkdirSync(folder, { mode: 0o700 });
  fs.writeFileSync("/tmp/config.json", JSON.stringify(cfg));
  const start = await register();
  trace.initial = { reads: start.reads, checks: start.checks };
  const sessions = await Promise.all([open(2), open(3)]);
  try {
    trace.sessions = 1 + sessions.length;
    trace.comparison = await compare(sessions, start);
    trace.cases = {};
    for (const mode of [
      "gap",
      "scope",
      "missing",
      "drift",
      "private",
      "noReceipt",
      "revoke",
      "during",
      "late",
      "delay",
      "dishonest",
    ]) {
      trace.cases[mode] = await example(sessions[0], mode);
    }
    return trace;
  } finally {
    await Promise.all(sessions.map(stop));
  }
}
trial()
  .then((result) => {
    console.log(JSON.stringify(result));
    process.exit(0);
  })
  .catch((error) => {
    console.error(error);
    process.exit(1);
  });
