"use strict";
// No arguments, account, network or model. Only the literal comparison is sent
// to the installed exec tool. All inputs come from the read-only fixture.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const { createHash } = require("node:crypto");
const cwd = "/tmp/workspace";
const executable = cwd + "/OfferWatch-Display.cjs";
const folder = "/tmp/agent/";
const files = ["watch.csv", "prices.csv", "screen.csv"];
const command =
  "node OfferWatch-Display.cjs compare /tmp/agent/watch.csv /tmp/agent/prices.csv /tmp/agent/screen.csv";
const sha = (text) => createHash("sha256").update(text).digest("hex");
const original =
  "50085363fcb484426d04dd52aa17b30fee51737b028357c6522af1b5b3b70867";
const noCoverage =
  "aa1df32207f165e34678d88b9002ccd4f5e8dfdbb017f0bd8ba7762e53fc150d";
const noVisible =
  "e1bb209fa5ce5af2edb45ed21311b5574401d9654e763bc76e25667808416f78";
const flags = { may_display: false, scheduled: false, sent: false };
const counts = (side) => [side.hits, side.failed, side.unknown];

function snapshot() {
  assert.deepEqual(fs.readdirSync(folder).sort(), [...files].sort());
  return files.map((name) => {
    const f = folder + name;
    assert.ok(fs.lstatSync(f).isFile());
    assert.equal(fs.statSync(f).mode & 0o777, 0o600);
    return fs.readFileSync(f, "utf8");
  });
}

async function run() {
  assert.equal(__filename, "/lab/worker.cjs");
  assert.equal(process.cwd(), cwd);
  assert.equal(process.env.HOME, "/tmp/home");
  assert.equal(process.env.OPENCLAW_CONFIG_PATH, "/tmp/config.json");
  assert.equal(process.env.OPENCLAW_STATE_DIR, "/tmp/state");
  for (const path of ["/home", "/tmp/config.json", "/tmp/state", folder])
    assert.equal(fs.existsSync(path), false);
  const interfaces = fs
    .readFileSync("/proc/net/dev", "utf8")
    .trim()
    .split("\n")
    .slice(2)
    .map((line) => line.split(":")[0].trim());
  assert.deepEqual(interfaces, ["lo"]);
  assert.deepEqual(fs.readdirSync(cwd), ["OfferWatch-Display.cjs"]);
  for (const path of [cwd, executable, __filename])
    assert.throws(() => fs.accessSync(path, fs.constants.W_OK), {
      code: "EROFS",
    });
  const pkg = JSON.parse(fs.readFileSync("/lab/openclaw/package.json", "utf8"));
  assert.equal(pkg.name, "openclaw");
  assert.equal(pkg.version, "2026.12.12");
  const config = { agents: { defaults: { workspace: cwd } } };
  process.umask(0o077);
  fs.mkdirSync(folder, { mode: 0o700 });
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
  const sample = require(executable).sample();
  const [watch, prices, screen] = sample;
  assert.equal(sample.length, 3);
  const changed = watch.replace(",,9\n", ",,8\n");
  assert.notEqual(changed, watch);
  const lines = prices.split("\n");
  [lines[2], lines[3]] = [lines[3], lines[2]];
  const drop = (prefix) =>
    screen
      .split("\n")
      .filter((row) => !row.startsWith(prefix))
      .join("\n");
  const rows = [];
  for (const [stage, values, pin] of [
    ["sample", sample, original],
    ["retry", sample, original],
    ["missing_coverage", [watch, prices, drop("B,covered,")], noCoverage],
    ["missing_visible", [watch, prices, drop("B,visible,")], noVisible],
    ["bad_count", [changed, prices, screen], null],
    ["bad_order", [watch, lines.join("\n"), screen], null],
    ["restore", sample, original],
  ]) {
    if (stage !== "retry")
      files.forEach((f, i) => fs.writeFileSync(folder + f, values[i]));
    assert.deepEqual(snapshot(), values);
    const result = await tool.execute("trial-" + rows.length, {
      command,
      workdir: cwd,
      timeoutSeconds: 8,
    });
    assert.deepEqual(snapshot(), values);
    const code = pin ? 0 : 2;
    assert.equal(result.details.cwd, cwd);
    assert.equal(result.details.status, "completed");
    assert.equal(result.details.exitCode, code);
    const output = result.details.aggregated.trim();
    const message = output.split("\n")[0];
    const formatted =
      message + (code === 2 ? "\n\n(Command exited with code 2)" : "");
    assert.ok(output === message || output === formatted);
    assert.deepEqual(result.content, [{ type: "text", text: formatted }]);
    const data = JSON.parse(message);
    assert.equal(message, JSON.stringify(data));
    if (pin) {
      // Exact full-message match against the three known aggregate responses.
      assert.equal(sha(message), pin);
      assert.equal(data.status, "graded");
      for (const k of Object.keys(flags)) assert.equal(data[k], false);
      rows.push({
        stage,
        code,
        status: data.status,
        episodes: data.episodes,
        A: counts(data.arms.A),
        B: counts(data.arms.B),
        bounds: data.B_minus_A_count_bounds,
      });
    } else {
      assert.deepEqual(data, { status: "hold", ...flags });
      rows.push({ stage, code, status: data.status });
    }
  }
  assert.deepEqual(snapshot(), sample);
  const host = {
    openclaw: pkg.version,
    node: process.versions.node,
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
      fixture: sha(sample.join("\0")),
      ...flags,
    }) + "\n",
  );
}
run()
  .then(() => process.exit(0))
  .catch((err) => {
    const line = String(err.stack).match(/\/lab\/worker\.cjs:(\d+):/);
    process.stderr.write(
      "Isolated display check failed at " + (line?.[1] ?? "setup") + "\n",
    );
    process.exit(1);
  });
