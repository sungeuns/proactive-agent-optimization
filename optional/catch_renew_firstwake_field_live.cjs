"use strict";
// Only launched by the isolated Python lab. No live gateway or model.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const os = require("node:os");
const { createHash } = require("node:crypto");
const { execFileSync } = require("node:child_process");
const { setTimeout: sleep } = require("node:timers/promises");
const root = "/lab/openclaw/dist/";
const refs = [
  [
    "service-BOs9W1Lz.mjs",
    "e1406ea1b87284633c16104a018d2b9d8cbe4d70d79de409b6ecd265a8d54d95",
  ],
  [
    "gateway-scheduler-BlHe-vxP.mjs",
    "f24723a3c30eff07d4e75f14e698ac6dbf8181f4c37c7628b1817b20657aa7b4",
  ],
];
const stage = process.argv[2];
function adapter(...args) {
  return JSON.parse(
    execFileSync("/usr/bin/python3", ["-B", "-S", "/lab/run.py", ...args], {
      timeout: 3500,
    }),
  );
}
async function main() {
  assert.equal(process.env.HOME, "/tmp/home");
  assert.equal(process.env.OPENCLAW_STATE_DIR, "/tmp/state");
  assert(Object.keys(os.networkInterfaces()).every((k) => k === "lo"));
  for (const [file, hash] of refs)
    assert.equal(
      createHash("sha256")
        .update(fs.readFileSync(root + file))
        .digest("hex"),
      hash,
    );
  const { t: CronService } = await import(root + refs[0][0]);
  const { t: Scheduler } = await import(root + refs[1][0]);
  const scheduler = new Scheduler();
  const log = Object.fromEntries(
    ["trace", "debug", "info", "warn", "error"].map((k) => [
      k,
      (...args) => {
        if (k === "warn" || k === "error") console.error(k, ...args);
      },
    ]),
  );
  const events = [],
    calls = [];
  const result = {
    stage,
    pid: process.pid,
    node: process.versions.node,
    openclaw: require("/lab/openclaw/package.json").version,
    refs,
    events,
    calls,
  };
  let error;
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
      const fired = Date.now();
      try {
        assert.equal(stage, "run");
        assert.equal(message, "local-cart");
        const row = adapter("callback", job.id, String(fired));
        calls.push({
          id: job.id,
          due: Date.parse(job.schedule.at),
          fired,
          ...row,
          returned: Date.now(),
        });
        return { status: "ok", executionStarted: true };
      } catch (e) {
        error = e;
        throw e;
      }
    },
  });
  const listed = async () => {
    const table = {};
    for (const j of await service.list({ includeDisabled: true })) {
      assert(
        j.enabled && j.deleteAfterRun && j.payload.message === "local-cart",
      );
      assert.equal(j.delivery.mode, "none");
      assert.equal(j.state.nextRunAtMs, Date.parse(j.schedule.at));
      assert(!Object.hasOwn(table, j.id));
      table[j.id] = j.state.nextRunAtMs;
    }
    return table;
  };
  await service.start();
  result.opened = Date.now();
  result.restored = await listed();
  if (stage === "book" || stage === "run") {
    const inputs = adapter("batch");
    result.inputs = inputs;
    for (const [id, { result: decision }] of Object.entries(inputs)) {
      // Only the private adapter can supply a timestamp. Reconcile by
      // opaque watch id, preserving unchanged one-shots across restarts.
      const original = result.restored[id];
      const due = decision.action === "schedule" ? decision.at_ms : null;
      if (original === due) continue;
      if (original !== undefined) assert((await service.remove(id)).removed);
      if (due !== null) {
        const job = await service.add({
          id,
          name: id,
          sessionTarget: "isolated",
          schedule: { kind: "at", at: new Date(due).toISOString() },
          payload: { kind: "agentTurn", message: "local-cart" },
          delivery: { mode: "none" },
          enabled: true,
          wakeMode: "now",
          deleteAfterRun: true,
        });
        assert.equal(job.id, id);
      }
    }
  } else assert.equal(stage, "audit");
  result.armed = await listed();
  result.ready = Date.now();
  if (stage === "run") {
    const deadline = Math.max(...Object.values(result.armed)) + 5000;
    while (Date.now() < deadline && !error) {
      if (
        Object.keys(result.armed).every((id) =>
          events.some(
            ([j, a, , t]) => j === id && a === "finished" && t >= result.ready,
          ),
        )
      )
        break;
      await sleep(20);
    }
    await sleep(200);
  }
  if (stage === "audit") await sleep(200);
  service.stop();
  await service.waitForIdle();
  result.pending = await listed();
  await scheduler.stop();
  if (error) throw error;
  result.stopped = Date.now();
  return result;
}
main()
  .then((result) => fs.writeSync(1, JSON.stringify(result)))
  .catch((e) => {
    console.error(e);
    process.exit(1);
  })
  .then(() => process.exit(0));
