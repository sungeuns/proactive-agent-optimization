"use strict";
// Run only in the dedicated bwrap namespace. No operator, model or sample text
// is ever interpolated into a command.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const { spawnSync, execFileSync } = require("node:child_process");

const cwd = "/tmp/workspace";
const config = { agents: { defaults: { workspace: cwd } } };
const read = (path) => fs.readFileSync(path, "utf8");
const fixture = "examples/resend/";
const local = fixture + "local.json";
const first = fixture + "first.html";
const next = fixture + "next.html";
const base = ["-B", "-S", "-m", "tools.resend"];
const now = "02:58:00";
const error = "Check local approval and consistent revisions for this campaign.";

function scenarios(dir) {
  const one = dir + "/one.html";
  const two = dir + "/two.html";
  const third = dir + "/three.html";
  const never = dir + "/forbidden.html";
  const resume = (files, at = now, save, consent = local) => [
    "resume", consent, ...files, "--at", "2030-02-10T" + at + "Z",
    ...(save ? ["--save-current", save] : []),
  ];
  return [
    ["quiet", resume([first], "02:57:59", never)],
    ["initial", resume([first], now, one)],
    ["correction", resume([one, next], "02:58:01", two)],
    ["late", resume([two, first], "02:58:02", third)],
    ["repeat", resume([third, next, first, next], "02:58:03")],
    ["forgotten", resume([first], "02:58:03")],
    ["revoked", resume([two], "02:58:04", never, "/tmp/revoked.json")],
    ["offer_end", resume([two], "03:00:00", never)],
    ["approval_end", resume([two], "04:00:00", never)],
    ["overwrite", resume([first], now, two), 2],
    ["conflict", resume([two, "/tmp/conflict.html"], now, never), 2],
    ["reopen", resume([two, first], "02:59:59")],
  ];
}

async function exercise(dir, tool, statuses) {
  fs.mkdirSync(dir);
  const results = {};
  for (const [key, suffix, expected = 0] of scenarios(dir)) {
    const args = [...base, ...suffix];
    let answer, code;
    if (tool) {
      for (const arg of args) assert.match(arg, /^[a-zA-Z0-9_./:-]+$/);
      const reply = await tool.execute("resend-" + key, {
        command: ["python3", ...args].join(" "),
        workdir: cwd,
        timeoutSeconds: 8,
      });
      assert.equal(reply.details.cwd, cwd);
      statuses[key] = reply.details.status;
      assert.equal(reply.details.status, "completed");
      code = reply.details.exitCode;
      answer = reply.content.filter((e) => e.type === "text").map((e) => e.text).join("\n");
    } else {
      const res = spawnSync("python3", args, { cwd, encoding: "utf8", timeout: 8000 });
      code = res.status;
      answer = expected ? res.stderr : res.stdout;
    }
    assert.equal(code, expected, key);
    if (expected) assert.ok(answer.includes(error), key);
    const kept = fs.readdirSync(dir).sort();
    for (const f of kept) {
      assert.ok(["one.html", "two.html", "three.html"].includes(f));
      assert.equal(read(dir + "/" + f), read(f === "one.html" ? first : next));
    }
    results[key] = { exit: code, result: expected ? "rejected" : JSON.parse(answer), files: kept };
  }
  return results;
}

async function run() {
  assert.equal(__filename, "/lab/worker.cjs");
  assert.equal(process.cwd(), cwd);
  assert.equal(process.env.HOME, "/tmp/home");
  assert.equal(process.env.OPENCLAW_CONFIG_PATH, "/tmp/config.json");
  assert.equal(process.env.OPENCLAW_STATE_DIR, "/tmp/state");
  assert.equal(fs.existsSync("/home"), false);
  assert.equal(fs.existsSync("/tmp/config.json"), false);
  assert.equal(fs.existsSync("/tmp/state"), false);
  const interfaces = read("/proc/net/dev").trim().split("\n").slice(2).map((s) => s.split(":")[0].trim());
  assert.deepEqual(interfaces, ["lo"]);
  for (const entry of [cwd, first, "tools/resend.py"]) {
    assert.throws(() => fs.accessSync(entry, fs.constants.W_OK), { code: "EROFS" });
  }
  const metadata = JSON.parse(read("/lab/openclaw/package.json"));
  assert.equal(metadata.name, "openclaw");
  assert.equal(metadata.version, "2026.12.12");
  fs.writeFileSync("/tmp/config.json", JSON.stringify(config), { flag: "wx" });
  fs.writeFileSync("/tmp/revoked.json", JSON.stringify({ ...JSON.parse(read(local)), revoked: true }));
  fs.writeFileSync("/tmp/conflict.html", read(first).replace("Revision 1", "Revision 2"));
  const { t: createExecTool } = await import("/lab/openclaw/dist/bash-tools-BAT3hp9w.mjs");
  const manual = await exercise("/tmp/manual");
  const tool = createExecTool({
    cwd, allowBackground: false, notifyOnExit: false,
    preparedStoreEnvironment: {}, preparedSubagentExecution: false, config,
  });
  const statuses = {};
  const through = await exercise("/tmp/via", tool, statuses);
  assert.deepEqual(manual, through);
  return {
    openclaw: metadata.version,
    python: execFileSync("python3", ["--version"], { encoding: "utf8" }).trim().split(" ")[1],
    node: process.versions.node, interfaces, readonly: true, temporary_config: true,
    manual, statuses, openclaw_exec: through, model_calls: 0, live_gateway: false,
  };
}

run().then((result) => process.stdout.write(JSON.stringify(result) + "\n", () => process.exit(0)))
.catch((err) => { console.error(err); process.exit(1); });
