"use strict";
// One explicitly invoked foreground tool, with a private FIFO pair inside bwrap.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const readline = require("node:readline");
const { once } = require("node:events");
const { execFileSync } = require("node:child_process");

const cwd = "/tmp/workspace";
const input = "/tmp/agent/input";
const output = "/tmp/agent/output";
const ops = new Set(["init", "accept", "pending", "ack", "withdraw"]);
const command =
  "/usr/bin/python3 -I -B /tmp/workspace/tools/lantern_flash_stream.py /tmp/agent/a.db demo < /tmp/agent/input > /tmp/agent/output";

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
  const files = ["lantern_flash.py", "lantern_flash_stream.py"];
  assert.deepEqual(fs.readdirSync(cwd + "/tools").sort(), files);
  for (const entry of [cwd, ...files.map((f) => cwd + "/tools/" + f)]) {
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
  execFileSync("/usr/bin/mkfifo", ["-m", "600", input, output], {
    timeout: 4000,
  });
  for (const p of [input, output]) {
    const st = fs.lstatSync(p);
    assert.ok(st.isFIFO() && (st.mode & 0o777) === 0o600);
  }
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
  let closing = false;
  const execution = tool
    .execute("flash-stream", {
      command,
      workdir: cwd,
      timeoutSeconds: 135,
    })
    .then((reply) => {
      assert.equal(reply.details.cwd, cwd);
      assert.equal(reply.details.status, "completed");
      assert.equal(reply.details.exitCode, 0);
      assert.ok(closing);
    });
  async function relay() {
    const writer = fs.createWriteStream(input, {
      flags: fs.constants.O_WRONLY,
    });
    const reader = fs.createReadStream(output, {
      flags: fs.constants.O_RDONLY,
    });
    await Promise.all([once(writer, "open"), once(reader, "open")]);
    const replies = readline
      .createInterface({ input: reader, terminal: false })
      [Symbol.asyncIterator]();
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
    for await (const line of requests) {
      assert.ok(Buffer.byteLength(line) < 1048576);
      const request = JSON.parse(line);
      assert.ok(ops.has(request.op));
      const prefix = '{"op":"' + request.op + '","body":';
      assert.ok(line.startsWith(prefix) && line.endsWith("}"));
      // Preserve the original JSON body, including integers beyond JS precision.
      const pair =
        '["' + request.op + '",' + line.slice(prefix.length, -1) + "]\n";
      if (!writer.write(pair)) await once(writer, "drain");
      const response = await replies.next();
      assert.equal(response.done, false);
      const parsed = JSON.parse(response.value);
      assert.ok(
        parsed !== null && typeof parsed === "object" && !Array.isArray(parsed),
      );
      if (!process.stdout.write(response.value + "\n"))
        await once(process.stdout, "drain");
    }
    closing = true;
    writer.end();
    assert.equal((await replies.next()).done, true);
  }
  await Promise.all([execution, relay()]);
}

run()
  .then(() => process.exit(0))
  .catch((err) => {
    const at = String(err.stack)
      .split("\n")
      .find((s) => s.includes("/lab/worker.cjs:"));
    process.stderr.write(
      "OpenClaw stream failed" + (at ? " " + at.trim() : "") + "\n",
    );
    process.exit(1);
  });
