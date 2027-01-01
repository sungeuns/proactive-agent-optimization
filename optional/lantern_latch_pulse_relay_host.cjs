"use strict";
// This worker has no input channel. All six calls use the same literal command.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const { execFileSync } = require("node:child_process");
const cwd = "/tmp/workspace";
const bundle = cwd + "/OfferWatch-Changes.zip";
const command = "/usr/bin/python3 -I -B /tmp/workspace/OfferWatch-Changes.zip relay collect /tmp/agent/source.db Cafe /tmp/agent/first.db /tmp/agent/second.db --quiet";
const stages = ["start", "other", "exact", "repeat", "withdraw_first", "withdraw_both"];

function fixture(op, stage) {
  return execFileSync("/usr/bin/python3", ["-I", "-B", "/lab/fixture.py", op, stage], {
    encoding: "utf8",
    timeout: 5000,
    stdio: ["ignore", "pipe", "pipe"],
  });
}

function snapshot() {
  return ["source", "first", "second"].map((name) => {
    const path = "/tmp/agent/" + name + ".db";
    assert.equal(fs.statSync(path).mode & 0o777, 0o600);
    return fs.readFileSync(path);
  });
}

async function run() {
  assert.equal(__filename, "/lab/worker.cjs");
  assert.equal(process.cwd(), cwd);
  assert.equal(process.env.HOME, "/tmp/home");
  assert.equal(process.env.OPENCLAW_CONFIG_PATH, "/tmp/config.json");
  assert.equal(process.env.OPENCLAW_STATE_DIR, "/tmp/state");
  for (const path of ["/home", "/tmp/config.json", "/tmp/state", "/tmp/agent"]) {
    assert.equal(fs.existsSync(path), false);
  }
  const interfaces = fs.readFileSync("/proc/net/dev", "utf8").trim().split("\n")
    .slice(2).map((line) => line.split(":")[0].trim());
  assert.deepEqual(interfaces, ["lo"]);
  assert.deepEqual(fs.readdirSync(cwd), ["OfferWatch-Changes.zip"]);
  for (const path of [cwd, bundle, "/lab/fixture.py"]) {
    assert.throws(() => fs.accessSync(path, fs.constants.W_OK), { code: "EROFS" });
  }
  const pkg = JSON.parse(fs.readFileSync("/lab/openclaw/package.json", "utf8"));
  assert.equal(pkg.name, "openclaw");
  assert.equal(pkg.version, "2026.12.12");
  const config = { agents: { defaults: { workspace: cwd } } };
  process.umask(0o077);
  fs.mkdirSync("/tmp/agent", { mode: 0o700 });
  fs.writeFileSync("/tmp/config.json", JSON.stringify(config), { flag: "wx" });
  const { t: createExecTool } = await import("/lab/openclaw/dist/bash-tools-BAT3hp9w.mjs");
  const tool = createExecTool({
    cwd, allowBackground: false, notifyOnExit: false, preparedStoreEnvironment: {},
    preparedSubagentExecution: false, config,
  });
  const rows = [];
  for (const stage of stages) {
    assert.equal(fixture("prepare", stage), "");
    const before = snapshot();
    const result = await tool.execute("relay-" + rows.length, {
      command, workdir: cwd, timeoutSeconds: 8,
    });
    assert.equal(result.details.cwd, cwd);
    assert.equal(result.details.status, "completed");
    assert.equal(result.details.exitCode, 0);
    assert.equal(result.details.aggregated, "");
    assert.deepEqual(result.content, [{ type: "text", text: "(no output)" }]);
    const changed = snapshot().map((buf, i) => !before[i].equals(buf));
    assert.equal(changed[0], false);
    const status = JSON.parse(fixture("verify", stage));
    rows.push({ stage, changed: changed.slice(1), ...status });
  }
  const python = execFileSync("/usr/bin/python3", ["-I", "-B", "--version"], {
    encoding: "utf8", timeout: 4000,
  }).trim().split(" ")[1];
  const host = {
    openclaw: pkg.version, node: process.versions.node, python, interfaces,
    readonly: true, temporary_config: true, tool: "exec", selection: "explicit",
    model_calls: 0, live_gateway: false,
  };
  process.stdout.write(JSON.stringify({
    host, rows, command_count: rows.length, output_bytes: 0, source_unchanged: true,
    sent: false, may_display: false,
  }) + "\n");
}

run().then(() => process.exit(0)).catch((err) => {
  // Never forward command output, environment or device contents.
  const at = String(err.stack).split("\n").find((s) => s.includes("/lab/worker.cjs:"));
  process.stderr.write("Isolated exec trial failed" + (at ? " " + at.trim() : "") + "\n");
  process.exit(1);
});
