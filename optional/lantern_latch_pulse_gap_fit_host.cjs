"use strict";
// This worker has no input channel. All seven calls use the same literal command.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const { execFileSync } = require("node:child_process");
const cwd = "/tmp/workspace";
const bundle = cwd + "/OfferWatch-Gap.pyz";
const command =
  "/usr/bin/python3 -I -S -B /tmp/workspace/OfferWatch-Gap.pyz fit 10 /tmp/agent/first.csv /tmp/agent/edits.csv /tmp/agent/last.csv /tmp/agent/watch.json --brief";
const stages = [
  "long",
  "retry",
  "change",
  "short",
  "below",
  "missing",
  "restore",
];
const keys = ["first.csv", "edits.csv", "last.csv", "watch.json"];

function fixture(stage) {
  const header = "id,price,shipping,availability,observed_at\n";
  const sheet = (date) =>
    header +
    "LAB_TEST,112000 KRW,KR:::0 KRW,in_stock,2025-" +
    date +
    "T00:00:00+09:00\n";
  let journal = "row,observed_at,id,before_total,after_total\n";
  for (let i = 0; i < 5; ++i) {
    const short =
      ["short", "below"].includes(stage) || (stage === "change" && i === 4);
    const date = "2025-01-" + String(2 + 7 * i).padStart(2, "0") + "T";
    journal +=
      i * 2 + 1 + "," + date + "08:00:00+09:00,LAB_TEST,112000 KRW,98000 KRW\n";
    if (!(stage === "missing" && i === 4)) {
      journal +=
        i * 2 +
        2 +
        "," +
        date +
        (short ? "09" : "10") +
        ":00:00+09:00,LAB_TEST,98000 KRW,112000 KRW\n";
    }
  }
  const values = [
    sheet("01-01"),
    journal,
    sheet("02-05"),
    JSON.stringify({ LAB_TEST: stage === "below" ? 88000 : 100000 }),
  ];
  keys.forEach((k, i) =>
    fs.writeFileSync("/tmp/agent/" + k, values[i], { mode: 0o600 }),
  );
}

function snapshot() {
  assert.deepEqual(fs.readdirSync("/tmp/agent").sort(), [...keys].sort());
  return keys.map((k) => fs.readFileSync("/tmp/agent/" + k));
}

async function run() {
  assert.equal(__filename, "/lab/worker.cjs");
  assert.equal(process.cwd(), cwd);
  assert.equal(process.env.HOME, "/tmp/home");
  assert.equal(process.env.OPENCLAW_CONFIG_PATH, "/tmp/config.json");
  assert.equal(process.env.OPENCLAW_STATE_DIR, "/tmp/state");
  for (const path of [
    "/home",
    "/tmp/config.json",
    "/tmp/state",
    "/tmp/agent",
  ]) {
    assert.equal(fs.existsSync(path), false);
  }
  const interfaces = fs
    .readFileSync("/proc/net/dev", "utf8")
    .trim()
    .split("\n")
    .slice(2)
    .map((line) => line.split(":")[0].trim());
  assert.deepEqual(interfaces, ["lo"]);
  assert.deepEqual(fs.readdirSync(cwd), ["OfferWatch-Gap.pyz"]);
  for (const path of [cwd, bundle, "/lab/worker.cjs"]) {
    assert.throws(() => fs.accessSync(path, fs.constants.W_OK), {
      code: "EROFS",
    });
  }
  const pkg = JSON.parse(fs.readFileSync("/lab/openclaw/package.json", "utf8"));
  assert.equal(pkg.name, "openclaw");
  assert.equal(pkg.version, "2026.12.12");
  const config = { agents: { defaults: { workspace: cwd } } };
  process.umask(0o077);
  fs.mkdirSync("/tmp/agent", { mode: 0o700 });
  fs.writeFileSync("/tmp/config.json", JSON.stringify(config), { flag: "wx" });
  const { t: createExecTool } =
    await import("/lab/openclaw/dist/bash-tools-BAT3hp9w.mjs");
  const tool = createExecTool({
    cwd,
    allowBackground: false,
    notifyOnExit: false,
    preparedStoreEnvironment: {},
    preparedSubagentExecution: false,
    config,
  });
  const rows = [];
  for (const stage of stages) {
    fixture(stage);
    const before = snapshot();
    const result = await tool.execute("trial-" + rows.length, {
      command,
      workdir: cwd,
      timeoutSeconds: 8,
    });
    assert.deepEqual(snapshot(), before);
    const detail = result.details;
    assert.equal(detail.cwd, cwd);
    assert.equal(detail.exitCode, stage === "missing" ? 2 : 0);
    const summary = detail.aggregated.trim();
    for (const item of [summary, JSON.stringify(result.content)]) {
      assert.doesNotMatch(
        item,
        /LAB_TEST|112000|98000|100000|88000|2025-|within3h|episodes/,
      );
    }
    if (stage === "missing") {
      assert.match(summary, /Hold this input/);
      assert.doesNotMatch(summary, /reason|status/);
      rows.push({ stage, code: 2 });
    } else {
      assert.equal(detail.status, "completed");
      const doc = JSON.parse(summary);
      assert.deepEqual(JSON.parse(result.content[0].text), doc);
      assert.equal(result.content.length, 1);
      const reason = ["short", "below"].includes(stage)
        ? stage === "below"
          ? "empty"
          : "timing"
        : "pilot";
      const observed = stage === "change" ? "timing" : reason;
      assert.deepEqual(doc, {
        status: "fit",
        reason,
        observed_reason: observed,
        scheduled: false,
        may_display: false,
        sent: false,
      });
      rows.push({ stage, code: 0, reason, observed });
    }
  }
  const python = execFileSync("/usr/bin/python3", ["-I", "-B", "--version"], {
    encoding: "utf8",
    timeout: 4000,
  })
    .trim()
    .split(" ")[1];
  const host = {
    openclaw: pkg.version,
    node: process.versions.node,
    python,
    interfaces,
    readonly: true,
    temporary_config: true,
    tool: "exec",
    selection: "explicit",
    model_calls: 0,
    live_gateway: false,
  };
  process.stdout.write(
    JSON.stringify({
      host,
      rows,
      command_count: rows.length,
      source_unchanged: true,
      sent: false,
      may_display: false,
    }) + "\n",
  );
}

run()
  .then(() => process.exit(0))
  .catch((err) => {
    // Never forward command output, environment or device contents.
    const at = String(err.stack)
      .split("\n")
      .find((s) => s.includes("/lab/worker.cjs:"));
    process.stderr.write(
      "Isolated fit trial failed" + (at ? " " + at.trim() : "") + "\n",
    );
    process.exit(1);
  });
