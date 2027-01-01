"use strict";
// No parameters or stdin. Only the verifier reads private CLI output.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const { execFileSync } = require("node:child_process");
const cwd = "/tmp/workspace";
const bundle = cwd + "/OfferWatch-Catch.zip";
const cli = "/usr/bin/python3 -I -B -S " + bundle;
const dir = "/tmp/trial/";
const db = dir + "watch.db";
const out = dir + "out";
const err = dir + "err";
const cfg = "/lab/private.json";
const start = "/lab/start.jsonl";
const full = "/lab/full.jsonl";

function read(path) {
  const stat = fs.lstatSync(path);
  assert.ok(stat.isFile());
  assert.equal(stat.mode & 0o777, 0o600);
  return fs.readFileSync(path);
}

function reply(text, privateView) {
  const { status } = JSON.parse(text);
  assert.ok(
    ["stored", "replay", "review", "empty", "withdrawn"].includes(status),
  );
  const fields = { may_display: false, scheduled: false, sent: false, status };
  if (privateView && status === "review") {
    Object.assign(fields, { observed: 601300, over_at: 597700, total: 98000 });
  }
  assert.equal(text, JSON.stringify(fields, Object.keys(fields).sort()));
  return status;
}

async function sell(invoke) {
  const feeds = [];
  for (const hours of [4, 168]) {
    let csv = "hour,sku,total\n";
    for (let i = 0; i < hours; ++i) {
      csv += i + ",BOOK," + (i === 166 ? 120000 : 98000) + "\n";
      csv += i + ",NOTE," + (i === 0 ? 80000 : 81000) + "\n";
    }
    const path = dir + "catalog.csv";
    fs.writeFileSync(path, csv);
    await invoke("pages export Store 100 < " + path);
    assert.equal(read(path).toString(), csv);
    const feed = read(out).toString();
    assert.equal(feed.split("\n").length, hours + 1);
    feeds.push(feed);
  }
  return { feeds };
}

async function follow(invoke) {
  const original = [read(cfg), fs.readFileSync(start), fs.readFileSync(full)];
  const journal = original[2].toString();
  const lines = journal.split("\n");
  const edited = journal.replace('["NOTE",80000]', '["NOTE",80001]');
  assert.notEqual(journal, edited);
  fs.writeFileSync(dir + "old", lines.slice(0, 3).join("\n") + "\n");
  fs.writeFileSync(dir + "edited", edited);
  lines.splice(70, 1);
  fs.writeFileSync(dir + "gap", lines.join("\n"));

  const rows = [];
  let redacted = 0;
  let unchanged = 0;
  async function call(stage, op, args, reject = false) {
    const before = op === "init" ? null : read(db);
    const visible = op === "status";
    const code = reject ? 2 : 0;
    const result = await invoke(
      "follow " + op + " " + db + args,
      code,
      visible,
    );
    const after = read(db);
    assert.deepEqual(
      [read(cfg), fs.readFileSync(start), fs.readFileSync(full)],
      original,
    );
    let status;
    if (reject) {
      assert.equal(read(out).length, 0);
      assert.deepEqual(after, before);
      unchanged++;
      status = "hold";
    } else if (visible) {
      status = reply(result, false);
      redacted++;
    } else {
      const text = read(out).toString();
      assert.ok(text.endsWith("\n"));
      status = reply(text.slice(0, -1), op === "peek" || op === "take");
    }
    rows.push({ stage, code, status });
  }

  const now = " 601300 601300";
  const sync = now + " < " + full;
  await call("init", "init", " " + cfg + " 10900 10900 < " + start);
  await call("initial_status", "status", " 10900 10900");
  await call("wrong_time", "sync", " 601299 601300 < " + full, true);
  await call("old_prefix", "sync", " 7300 601300 < " + dir + "old", true);
  await call("changed_history", "sync", now + " < " + dir + "edited", true);
  await call("missing_page", "sync", now + " < " + dir + "gap", true);
  await call("sync", "sync", sync);
  await call("status", "status", now);
  await call("retry", "sync", sync);
  await call("rewind", "sync", " 10900 601300 < " + start, true);
  await call("peek", "peek", now);
  await call("take", "take", now);
  await call("retry_after_take", "sync", sync);
  await call("second_take", "take", now);
  await call("after_take", "status", now);
  await call("withdraw", "withdraw", "");
  await call("after_withdraw", "take", now);
  return { rows, redacted, unchanged };
}

async function run() {
  assert.equal(__filename, "/lab/worker.cjs");
  assert.equal(process.cwd(), cwd);
  assert.equal(process.env.HOME, "/tmp/home");
  assert.equal(process.env.OPENCLAW_CONFIG_PATH, "/tmp/config.json");
  assert.equal(process.env.OPENCLAW_STATE_DIR, "/tmp/state");
  assert.deepEqual(process.argv.slice(2), []);
  for (const path of ["/home", "/tmp/config.json", "/tmp/state", dir]) {
    assert.equal(fs.existsSync(path), false);
  }
  const interfaces = fs
    .readFileSync("/proc/net/dev", "utf8")
    .trim()
    .split("\n")
    .slice(2)
    .map((line) => line.split(":")[0].trim());
  assert.deepEqual(interfaces, ["lo"]);
  const device = fs.existsSync(cfg);
  assert.equal(fs.existsSync(start), device);
  assert.equal(fs.existsSync(full), device);
  assert.deepEqual(fs.readdirSync(cwd), ["OfferWatch-Catch.zip"]);
  for (const path of [
    cwd,
    bundle,
    __filename,
    ...(device ? [cfg, start, full] : []),
  ]) {
    assert.throws(() => fs.accessSync(path, fs.constants.W_OK), {
      code: "EROFS",
    });
  }
  const pkg = JSON.parse(fs.readFileSync("/lab/openclaw/package.json", "utf8"));
  assert.equal(pkg.name, "openclaw");
  assert.equal(pkg.version, "2026.12.12");
  const config = { agents: { defaults: { workspace: cwd } } };
  process.umask(0o077);
  fs.mkdirSync(dir, { mode: 0o700 });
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
  let calls = 0;
  async function invoke(args, code = 0, visible = false) {
    const command =
      cli + " " + args + (visible ? "" : " > " + out) + " 2> " + err;
    const result = await tool.execute("trial-" + ++calls, {
      command,
      workdir: cwd,
      timeoutSeconds: 8,
    });
    assert.equal(result.details.cwd, cwd);
    assert.equal(result.details.exitCode, code);
    assert.equal(result.details.status, "completed");
    assert.equal(read(err).toString(), code ? "hold\n" : "");
    const text = result.details.aggregated.trim();
    if (visible) {
      assert.deepEqual(result.content, [{ type: "text", text }]);
      return text;
    }
    const expected = code
      ? "(no output)\n\n(Command exited with code 2)"
      : "(no output)";
    assert.equal(text, code ? expected : "");
    assert.deepEqual(result.content, [{ type: "text", text: expected }]);
  }

  const data = await (device ? follow : sell)(invoke);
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
  process.stdout.write(JSON.stringify({ host, calls, ...data }) + "\n");
}

run()
  .then(() => process.exit(0))
  .catch((err) => {
    // Never forward command output, environment or device contents.
    const at = String(err.stack)
      .split("\n")
      .find((s) => s.includes("/lab/worker.cjs:"));
    process.stderr.write(
      "Isolated follow trial failed" + (at ? " " + at.trim() : "") + "\n",
    );
    process.exit(1);
  });
