"use strict";

// Synthetic dates, isolated database and an in-memory callback, with no live Gateway.
const { execFileSync } = require("node:child_process");
const { readFileSync, realpathSync } = require("node:fs");
const { dirname, join } = require("node:path");
const { createHash } = require("node:crypto");
const { setTimeout: sleep } = require("node:timers/promises");
const assert = require("node:assert/strict");

const version = "2026.12.12";
const files = {
  "service-BOs9W1Lz.mjs":
    "e1406ea1b87284633c16104a018d2b9d8cbe4d70d79de409b6ecd265a8d54d95",
  "gateway-scheduler-BlHe-vxP.mjs":
    "f24723a3c30eff07d4e75f14e698ac6dbf8181f4c37c7628b1817b20657aa7b4",
};
const worker = "/lab/clock_jobs.cjs";
function isolate(cli) {
  assert.ok(cli);
  const root = dirname(realpathSync(cli));
  const pkg = JSON.parse(readFileSync(join(root, "package.json"), "utf8"));
  assert.equal(pkg.name, "openclaw");
  assert.equal(pkg.version, version);
  for (const [path, hash] of Object.entries(files)) {
    assert.equal(
      createHash("sha256")
        .update(readFileSync(join(root, "dist", path)))
        .digest("hex"),
      hash,
    );
  }
  return execFileSync(
    "bwrap",
    [
      "--die-with-parent",
      "--unshare-net",
      "--unshare-pid",
      "--unshare-ipc",
      "--ro-bind",
      "/usr",
      "/usr",
      "--symlink",
      "usr/lib",
      "/lib",
      "--symlink",
      "usr/lib64",
      "/lib64",
      "--symlink",
      "usr/bin",
      "/bin",
      "--proc",
      "/proc",
      "--dev",
      "/dev",
      "--tmpfs",
      "/tmp",
      "--ro-bind",
      process.execPath,
      "/lab/node",
      "--ro-bind",
      root,
      "/lab/openclaw",
      "--ro-bind",
      __filename,
      worker,
      "--chdir",
      "/tmp",
      "--clearenv",
      "--setenv",
      "HOME",
      "/tmp",
      "--setenv",
      "PATH",
      "/lab:/usr/bin",
      "--setenv",
      "LANG",
      "C.UTF-8",
      "--setenv",
      "OPENCLAW_STATE_DIR",
      "/tmp/state",
      "--",
      "/lab/node",
      worker,
      "main",
    ],
    { encoding: "utf8", timeout: 225000, stdio: ["ignore", "pipe", "inherit"] },
  );
}

const child = (role, origin = 0) =>
  JSON.parse(
    execFileSync("/lab/node", [worker, role, String(origin)], {
      timeout: 185000,
      stdio: ["ignore", "pipe", "inherit"],
      encoding: "utf8",
    }),
  );
const plan = {
  missed: 2000,
  scheduled: 9000,
  replace: 10000,
  revoked: 10500,
  duplicateA: 12000,
  duplicateB: 12000,
  ...Object.fromEntries(
    Array.from({ length: 10 }, (_, i) => ["group" + i, 14000]),
  ),
};
const updated = 11000;
const workload = 150;
const onClock = (origin, at) => ({
  kind: "at",
  at: new Date(origin + at).toISOString(),
});
const stableId = (name) => "ow-" + name;
const item = (name) => (name.startsWith("duplicate") ? "repeat" : name);
async function phase(role, origin) {
  const { t: CronService } =
    await import("/lab/openclaw/dist/service-BOs9W1Lz.mjs");
  const { t: Scheduler } =
    await import("/lab/openclaw/dist/gateway-scheduler-BlHe-vxP.mjs");
  const scheduler = new Scheduler();
  const elapsed = () => Date.now() - origin;
  const rows = [];
  const notices = [];
  const log = Object.fromEntries(
    ["trace", "debug", "info", "warn", "error"].map((level) => [
      level,
      (...args) => {
        if (["warn", "error"].includes(level)) console.error(level, ...args);
      },
    ]),
  );
  const cron = new CronService({
    scheduler,
    storePath: "/tmp/state/cron/jobs.json",
    cronEnabled: true,
    log,
    defaultAgentId: "main",
    isAgentAvailable: () => true,
    enqueueSystemEvent: () => false,
    onEvent: ({ jobId, action, status }) =>
      notices.push({ at: elapsed(), job: jobId.slice(3), action, status }),
    runIsolatedAgentJob: async ({ job, message }) => {
      assert.equal(job.id, stableId(job.name));
      assert.equal(message, item(job.name));
      const row = {
        job: job.name,
        begin: elapsed(),
        scheduled: Date.parse(job.schedule.at) - origin,
      };
      rows.push(row);
      if (job.name.startsWith("group")) await sleep(workload);
      row.end = elapsed();
      return { status: "ok", executionStarted: true };
    },
  });
  const list = async () =>
    Object.fromEntries(
      (await cron.list({ includeDisabled: true })).map((j) => [
        j.name,
        {
          at: Date.parse(j.schedule.at) - origin,
          next: j.state.nextRunAtMs - origin,
          enabled: j.enabled,
        },
      ]),
    );
  const boot = elapsed();
  await cron.start();
  if (role === "seed") origin = Date.now();
  const report = {
    origin,
    boot: role === "seed" ? null : boot,
    started: elapsed(),
    before: await list(),
    rows,
    notices,
  };
  if (role === "seed") {
    for (const [name, at] of Object.entries(plan)) {
      const input = {
        id: stableId(name),
        name,
        sessionTarget: "isolated",
        schedule: onClock(origin, at),
        payload: { kind: "agentTurn", message: item(name) },
        delivery: { mode: "none" },
        enabled: true,
        wakeMode: "now",
        deleteAfterRun: true,
      };
      const added = await cron.add(input);
      assert.equal(added.id, input.id);
    }
    await cron.update(stableId("replace"), {
      schedule: onClock(origin, updated),
    });
    const removed = await cron.remove(stableId("revoked"));
    assert.ok(removed.ok && removed.removed);
  } else if (role === "resume") {
    console.error("started at", report.started, "missed", report.before.missed);
    await sleep(Math.max(0, origin + 19000 - Date.now()));
    report.interim = { at: elapsed(), pending: await list() };
    console.error("observed", rows.length, "remaining", report.interim);
    const target = report.interim.pending.missed?.next;
    if (target && target <= 165000 && target > elapsed()) {
      await sleep(Math.max(0, origin + target + 3000 - Date.now()));
    }
  } else {
    assert.equal(role, "audit");
    await sleep(550);
  }
  report.after = await list();
  cron.stop();
  await cron.waitForIdle();
  await scheduler.stop();
  report.stopped = elapsed();
  return report;
}

async function run() {
  const seed = child("seed");
  assert.ok(seed.stopped < plan.missed);
  await sleep(Math.max(0, seed.origin + plan.missed + 500 - Date.now()));
  const resume = child("resume", seed.origin);
  const audit = child("audit", seed.origin);
  for (const r of [seed, resume, audit]) {
    assert.equal(r.origin, seed.origin);
  }
  return {
    version,
    node: process.version,
    files,
    plan,
    updated,
    workload,
    seed,
    resume,
    audit,
  };
}
if (__filename !== worker) {
  process.stdout.write(isolate(process.argv[2]));
} else {
  const role = process.argv[2];
  const value = role === "main" ? run() : phase(role, Number(process.argv[3]));
  value
    .then((r) =>
      process.stdout.write(JSON.stringify(r, null, 2) + "\n", () =>
        process.exit(0),
      ),
    )
    .catch((e) => {
      console.error(e);
      process.exit(1);
    });
}
