"use strict";
// This worker has no input channel. Only literal publish and review commands are allowed.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const { execFileSync } = require("node:child_process");
const cwd = "/tmp/workspace";
const bundle = cwd + "/OfferWatch-Band.pyz";
const { createHash } = require("node:crypto");
const cli = "/usr/bin/python3 -I -S -B " + bundle;
const publish =
  cli +
  " publish 14 /tmp/agent/opening.csv /tmp/agent/changes.csv /tmp/agent/closing.csv > /tmp/agent/public.json";
const review =
  cli +
  " review /tmp/agent/opening.csv /tmp/agent/public.json /tmp/agent/watch.json --brief";
const shop = ["opening.csv", "changes.csv", "closing.csv"];
const dir = "/tmp/agent/";
const flags = { may_display: false, scheduled: false, sent: false };

function sample(entry) {
  return execFileSync(
    "/usr/bin/python3",
    [
      "-I",
      "-S",
      "-B",
      "-c",
      "import sys,zipfile; sys.stdout.buffer.write(zipfile.ZipFile(sys.argv[1]).read(sys.argv[2]))",
      bundle,
      entry,
    ],
    { timeout: 4000, stdio: ["ignore", "pipe", "pipe"] },
  );
}

function snapshot(names) {
  assert.deepEqual(fs.readdirSync(dir).sort(), [...names].sort());
  return names.map((name) => {
    assert.equal(fs.statSync(dir + name).mode & 0o777, 0o600);
    return fs.readFileSync(dir + name);
  });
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
  assert.deepEqual(fs.readdirSync(cwd), ["OfferWatch-Band.pyz"]);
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
  async function invoke(command, code) {
    const result = await tool.execute("trial-" + rows.length, {
      command,
      workdir: cwd,
      timeoutSeconds: 8,
    });
    assert.equal(result.details.cwd, cwd);
    assert.equal(result.details.exitCode, code);
    assert.equal(result.details.status, "completed");
    return result;
  }

  for (const name of shop) {
    fs.writeFileSync(dir + name, sample("shop/" + name), { flag: "wx" });
  }
  const original = snapshot(shop);
  const opening = original[0].toString();
  assert.equal(original[1].toString().trim().split("\n").length - 1, 14);
  const sale = await invoke(publish, 0);
  assert.equal(sale.details.aggregated, "");
  assert.deepEqual(sale.content, [{ type: "text", text: "(no output)" }]);
  const posted = snapshot([...shop, "public.json"]);
  assert.deepEqual(posted.slice(0, 3), original);
  const feed = posted[3];
  const envelope = JSON.parse(feed);
  const digest = (b) => createHash("sha256").update(b).digest("hex");
  assert.deepEqual(envelope.doc, {
    deep: 6,
    format: "offerwatch.public-range.1",
    opening: digest(opening),
    rows: [
      [32400, 0, 98000, 95000],
      [201600, 0, 100000, 92000],
      [201900, 1, 100000, 96000],
      [202080, 2, 100000, 93000],
    ],
    shallow: 4,
    weeks: 1,
  });
  assert.deepEqual(Object.keys(envelope).sort(), ["doc", "stamp"]);
  assert.equal(envelope.stamp, digest(JSON.stringify(envelope.doc)));
  rows.push({
    stage: "publish",
    code: 0,
    public_rows: envelope.doc.rows.length,
  });
  const names = [...shop, "public.json", "watch.json"];
  for (const [stage, profile, extra] of [
    ["regular", "regular", 2],
    ["deeper", "deeper", 1],
    ["outside", "outside", null],
    ["retry", "regular", 2],
    ["altered_feed", "regular", null],
    ["altered_anchor", "regular", null],
    ["restore", "regular", 2],
  ]) {
    const code = stage.startsWith("altered_") ? 2 : 0;
    fs.writeFileSync(dir + "watch.json", sample("device/" + profile + ".json"));
    if (stage === "altered_feed") {
      const changed = JSON.parse(feed);
      changed.doc.rows[0][3] += 1;
      fs.writeFileSync(dir + "public.json", JSON.stringify(changed) + "\n");
    }
    if (stage === "altered_anchor") {
      const changed = opening.replace("96000 KRW", "96001 KRW");
      assert.notEqual(changed, opening);
      fs.writeFileSync(dir + "opening.csv", changed);
    }
    const before = snapshot(names);
    const result = await invoke(review, code);
    assert.deepEqual(snapshot(names), before);
    const output = result.details.aggregated.trim();
    const message = output.split("\n")[0];
    const formatted =
      message + (code === 2 ? "\n\n(Command exited with code 2)" : "");
    assert.ok(output === message || output === formatted);
    assert.deepEqual(result.content, [{ type: "text", text: formatted }]);
    const summary = JSON.parse(message);
    const status =
      code === 2 ? "hold" : extra === null ? "needs_full_feed" : "review";
    const counts = extra === null ? {} : { extra_checks: extra, skipped: 0 };
    assert.deepEqual(summary, { status, ...flags, ...counts });
    assert.equal(message, JSON.stringify(summary));
    rows.push({ stage, code, status, ...counts });
    if (stage === "altered_feed") fs.writeFileSync(dir + "public.json", feed);
    if (stage === "altered_anchor")
      fs.writeFileSync(dir + "opening.csv", opening);
    assert.deepEqual(snapshot(names).slice(0, 4), posted);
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
      input_rows: 14,
      scheduled: false,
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
      "Isolated band trial failed" + (at ? " " + at.trim() : "") + "\n",
    );
    process.exit(1);
  });
