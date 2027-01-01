"use strict";
const { createInterface } = require("node:readline");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const { createHash } = require("node:crypto");
const { spawnSync } = require("node:child_process");
const { setTimeout: sleep } = require("node:timers/promises");
const root = "/lab/openclaw/dist/";
const zip = "/lab/reconnect.zip";
const csv = "/tmp/public.csv",
  state = "/tmp/seller/state";
const data = "offerwatch://local/regular-prices";
const common = ["-I", "-B", "-S", zip];
const sku = ["Store", csv, state];
const [stage, raw] = process.argv.slice(2);
const due = Number(raw);
const refs = [
  [
    "service-BOs9W1Lz.mjs",
    "e1406ea1b87284633c16104a018d2b9d8cbe4d70d79de409b6ecd265a8d54d95",
  ],
  [
    "gateway-scheduler-BlHe-vxP.mjs",
    "f24723a3c30eff07d4e75f14e698ac6dbf8181f4c37c7628b1817b20657aa7b4",
  ],
  [
    "agents/agent-bundle-mcp-runtime.js",
    "0d2bff2ec0e414d52df18854afed746f90259bf6b53c48292b773d2711cba41a",
  ],
];
const send = (kind, body = {}) =>
  process.stdout.write(
    JSON.stringify({ kind, at: Date.now(), ...body }) + "\n",
  );
const { recoveryTime } = require("./reschedule.cjs");
const ids = ["ow-late", "ow-recover"];
const scheduled = due - 7500;
const approval = {
  id: ids[1],
  approved: true,
  grantedAt: due - 12000,
  until: due + 10000,
};
const expiry = approval.until;

function publish(raw) {
  assert.match(
    raw,
    /^sku,from_ms,to_ms,regular,unit\n(?:WX-10[1-8],\d+,\d+,120000,\d+\n)+$/,
  );
  fs.writeFileSync(csv + ".next", raw, { flag: "wx" });
  fs.renameSync(csv + ".next", csv);
}
async function main() {
  assert(Number.isSafeInteger(due) && Math.abs(Date.now() - due) < 40000);
  assert.equal(process.env.HOME, "/tmp/home");
  assert.equal(process.env.OPENCLAW_STATE_DIR, "/tmp/state");
  for (const [file, digest] of refs) {
    assert.equal(
      createHash("sha256")
        .update(fs.readFileSync(root + file))
        .digest("hex"),
      digest,
    );
  }
  const { t: CronService } = await import(root + refs[0][0]);
  const { t: Scheduler } = await import(root + refs[1][0]);
  const scheduler = new Scheduler();
  const log = Object.fromEntries(
    ["trace", "debug", "info", "warn", "error"].map((k) => [
      k,
      (...args) => {
        if (k === "error" || k === "warn") console.error(k, ...args);
      },
    ]),
  );
  let fired = 0,
    runtime,
    reader,
    signal;
  const done = new Promise((resolve) => {
    signal = resolve;
  });
  const events = [];
  async function receive(phase) {
    const { value, done } = await reader.next();
    assert(!done);
    const input = JSON.parse(value);
    assert.deepEqual(Object.keys(input).sort(), ["csv", "phase"]);
    assert.equal(input.phase, phase);
    publish(input.csv);
  }
  const service = new CronService({
    scheduler,
    log,
    storePath: "/tmp/state/cron/jobs.json",
    cronEnabled: true,
    defaultAgentId: "main",
    isAgentAvailable: () => true,
    enqueueSystemEvent: () => false,
    onEvent: ({ jobId, action, status }) =>
      events.push([jobId, action, status ?? null, Date.now()]),
    runIsolatedAgentJob: async ({ job, message }) => {
      try {
        assert.equal(stage, "run");
        assert.equal(++fired, 1);
        assert.equal(job.id, ids[1]);
        assert.equal(message, "local-list");
        assert.equal(Date.parse(job.schedule.at), due);
        assert(runtime);
        send("wake", { id: job.id, due });
        for (const phase of ["first", "last", "reopen"]) {
          await receive(phase);
          const start = Date.now();
          const result = await runtime.readResource("shop", data);
          const text = result.contents[0].text;
          assert.deepEqual(result, {
            contents: [{ uri: data, mimeType: "application/json", text }],
          });
          send(phase, { start, text });
        }
        signal(true);
        return { status: "ok", executionStarted: true };
      } catch (e) {
        console.error(e);
        signal(false);
        throw e;
      }
    },
  });
  const listed = async () =>
    (await service.list({ includeDisabled: true }))
      .map((job) => {
        assert(
          job.enabled &&
            job.deleteAfterRun &&
            job.payload.message === "local-list",
        );
        return {
          id: job.id,
          scheduled: Date.parse(job.schedule.at),
          next: job.state.nextRunAtMs,
        };
      })
      .sort((a, b) => a.id.localeCompare(b.id));
  await service.start();
  if (stage === "book") {
    assert.deepEqual(await listed(), []);
    for (const id of ids) {
      const result = await service.add({
        id,
        name: id,
        sessionTarget: "isolated",
        schedule: { kind: "at", at: new Date(scheduled).toISOString() },
        payload: { kind: "agentTurn", message: "local-list" },
        delivery: { mode: "none" },
        enabled: true,
        wakeMode: "now",
        deleteAfterRun: true,
      });
      assert.equal(result.id, id);
    }
    assert.deepEqual(
      await listed(),
      ids.map((id) => ({ id, scheduled, next: scheduled })),
    );
  } else if (stage === "run") {
    const before = await listed();
    assert.deepEqual(
      before.map((job) => job.id),
      ids,
    );
    const decisionAt = Date.now();
    const change = recoveryTime(before[1], approval, decisionAt, due);
    assert(change, JSON.stringify(before));
    await service.update(ids[1], change);

    const { createSessionMcpRuntime } = await import(root + refs[2][0]);
    const cfg = {
      mcp: {
        servers: {
          shop: {
            enabled: true,
            command: "/usr/bin/python3",
            args: [...common, "mcp", ...sku],
          },
        },
      },
    };
    fs.writeFileSync("/tmp/config.json", JSON.stringify(cfg));
    const lines = createInterface({ input: process.stdin, terminal: false });
    reader = lines[Symbol.asyncIterator]();
    send("resumed", { before, approval, decisionAt, pending: await listed() });
    await receive("early");
    fs.mkdirSync("/tmp/seller", { mode: 0o700 });
    const init = spawnSync("/usr/bin/python3", [...common, "init", ...sku], {
      timeout: 3000,
    });
    assert.equal(init.status, 0, init.stderr?.toString());
    runtime = await createSessionMcpRuntime({
      sessionId: "test-timer",
      cfg,
      workspaceDir: "/tmp/workspace",
      manifestRegistry: { plugins: [] },
    });
    const catalog = await runtime.getCatalog();
    assert.deepEqual(Object.keys(catalog.servers), ["shop"]);
    assert.deepEqual(catalog.tools, []);
    const list = await runtime.listResources("shop", {});
    assert.deepEqual(
      list.map((item) => item.uri),
      [data],
    );
    send("ready", {
      resources: list.length,
      tools: catalog.tools.length,
    });
    assert(await done);
    lines.close();
    await runtime.dispose();
    await runtime.joinCleanup?.();
    for (
      let i = 0;
      i < 80 && !events.some((x) => x[1] === "removed" && x[0] === ids[1]);
      i++
    )
      await sleep(12);
    await sleep(Math.max(0, expiry + 400 - Date.now()));
    const remaining = await listed();
    send("expired", { remaining, fired });
    assert.equal(fired, 1);
    assert.deepEqual(remaining, before.slice(0, 1));
    assert((await service.remove(ids[0])).removed);
    assert.deepEqual(await listed(), []);
  } else {
    assert.equal(stage, "audit");
    await sleep(100);
    assert.deepEqual(await listed(), []);
  }
  service.stop();
  await service.waitForIdle();
  await scheduler.stop();
  send(stage, { fired, events, pid: process.pid });
}
main()
  .then(() => process.exit(0))
  .catch((e) => {
    console.error(e);
    process.exit(1);
  });
