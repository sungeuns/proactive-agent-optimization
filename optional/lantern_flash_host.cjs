"use strict";
// Only run as the worker in lantern_flash_host.py's disposable namespace.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const readline = require("node:readline");
const { execFileSync } = require("node:child_process");

const cwd = "/tmp/workspace";
const cli = cwd + "/tools/lantern_flash.py";
const input = "/tmp/agent/input.json";
const commands = new Map(
  ["init", "accept", "pending", "ack", "withdraw"].map((op) => [
    op,
    "/usr/bin/python3 -I -B " +
      cli +
      " " +
      op +
      " /tmp/agent/a.db demo < " +
      input,
  ]),
);

async function run() {
  assert.equal(__filename, "/lab/worker.cjs");
  assert.equal(process.cwd(), cwd);
  assert.equal(process.env.HOME, "/tmp/home");
  assert.equal(process.env.OPENCLAW_CONFIG_PATH, "/tmp/config.json");
  assert.equal(process.env.OPENCLAW_STATE_DIR, "/tmp/state");
  for (const p of ["/home", "/tmp/config.json", "/tmp/state", "/tmp/agent"]) {
    assert.equal(fs.existsSync(p), false);
  }
  const interfaces = fs
    .readFileSync("/proc/net/dev", "utf8")
    .trim()
    .split("\n")
    .slice(2)
    .map((s) => s.split(":")[0].trim());
  assert.deepEqual(interfaces, ["lo"]);
  assert.deepEqual(fs.readdirSync(cwd + "/tools"), ["lantern_flash.py"]);
  for (const entry of [cwd, cli]) {
    assert.throws(() => fs.accessSync(entry, fs.constants.W_OK), {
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
  const python = execFileSync("/usr/bin/python3", ["-I", "-B", "--version"], {
    encoding: "utf8",
    timeout: 4000,
  })
    .trim()
    .split(" ")[1];
  process.stdout.write(
    JSON.stringify({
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
    }) + "\n",
  );
  const requests = readline.createInterface({
    input: process.stdin,
    terminal: false,
  });
  let seq = 0;
  for await (const line of requests) {
    assert.ok(Buffer.byteLength(line) < 1048576);
    const request = JSON.parse(line);
    const command = commands.get(request.op);
    assert.ok(command);
    // Forward the Python-encoded body verbatim to avoid rounding JSON integers.
    const prefix = '{"op":"' + request.op + '","body":';
    assert.ok(line.startsWith(prefix) && line.endsWith("}"));
    fs.writeFileSync(input, line.slice(prefix.length, -1) + "\n", {
      flag: "wx",
      mode: 0o600,
    });
    let reply;
    try {
      reply = await tool.execute("flash-" + ++seq, {
        command,
        workdir: cwd,
        timeoutSeconds: 8,
      });
    } finally {
      fs.unlinkSync(input);
    }
    assert.equal(reply.details.cwd, cwd);
    assert.equal(reply.details.status, "completed");
    assert.equal(reply.details.exitCode, 0);
    const output = reply.content
      .filter((v) => v.type === "text")
      .map((v) => v.text)
      .join("\n")
      .trim();
    assert.ok(!/[\r\n]/.test(output));
    const parsed = JSON.parse(output);
    assert.ok(
      parsed !== null && typeof parsed === "object" && !Array.isArray(parsed),
    );
    process.stdout.write(output + "\n");
  }
}

run()
  .then(() => process.exit(0))
  .catch((err) => {
    // Omit command output and packet contents from diagnostics.
    const at = String(err.stack)
      .split("\n")
      .find((s) => s.includes("/lab/worker.cjs:"));
    process.stderr.write(
      "Isolated OpenClaw request failed" + (at ? " " + at.trim() : "") + "\n",
    );
    process.exit(1);
  });
