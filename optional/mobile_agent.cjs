"use strict";
// Only optional.mobile_agent supplies these fixed test vectors, inside Bubblewrap.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const { execFileSync, spawnSync } = require("node:child_process");
const cases = [];
const workspaceDir = "/tmp/workspace";
const cwd = workspaceDir + "/skills/offerwatch";
const config = { agents: { defaults: { workspace: workspaceDir } } };
const prefix = "python3 -I -B scripts/watch.py plan ";

function text(reply) {
  return reply.content
    .filter((v) => v.type === "text")
    .map((v) => v.text)
    .join("\n");
}
function files() {
  return fs.readdirSync(workspaceDir, { recursive: true }).sort();
}

async function run() {
  assert.equal(__filename, "/lab/worker.cjs");
  assert.equal(process.cwd(), workspaceDir);
  assert.equal(process.env.HOME, "/tmp/home");
  assert.equal(process.env.OPENCLAW_CONFIG_PATH, "/tmp/config.json");
  assert.equal(process.env.OPENCLAW_STATE_DIR, "/tmp/state");
  assert.ok(cases.length > 0);
  const original = files();
  const afterExec = [
    ...original,
    "skills/offerwatch/.openclaw",
    "skills/offerwatch/.openclaw/tmp",
  ].sort();
  fs.writeFileSync("/tmp/config.json", JSON.stringify(config));
  const metadata = JSON.parse(
    fs.readFileSync("/lab/openclaw/package.json", "utf8"),
  );
  assert.equal(metadata.name, "openclaw");
  assert.equal(metadata.version, "2026.12.12");
  const { a: prepareSkillCommandsForWorkspace } =
    await import("/lab/openclaw/dist/chat-commands-CKJAyQq7.mjs");
  const { n: expandExplicitSkillReferences } =
    await import("/lab/openclaw/dist/chat-command-invocation-DJmN5vgy.mjs");
  const { n: createReadTool } =
    await import("/lab/openclaw/dist/tools-Bm8a3Kze.mjs");
  const { t: createExecTool } =
    await import("/lab/openclaw/dist/bash-tools-BAT3hp9w.mjs");
  const skillCommands = await prepareSkillCommandsForWorkspace({
    workspaceDir,
    cfg: config,
    agentId: "main",
  });
  const message = "/skill offerwatch plan " + cases[0];
  const expanded = expandExplicitSkillReferences({
    text: message,
    skillCommands,
  });
  assert.equal(expanded.skills.length, 1);
  const selected = expanded.skills[0];
  assert.equal(selected.skillName, "offerwatch");
  assert.equal(selected.skillFile, cwd + "/SKILL.md");
  assert.equal(selected.dispatch, undefined);
  assert.ok(expanded.body.endsWith(message));
  const reader = createReadTool(workspaceDir);
  const skill = text(
    await reader.execute("skill", { path: selected.skillFile }),
  );
  assert.ok(skill.includes(prefix + cases[0]));
  assert.ok(skill.includes("references/inputs.md"));
  const inputs = text(
    await reader.execute("inputs", { path: cwd + "/references/inputs.md" }),
  );
  assert.ok(inputs.includes("82,785") && inputs.includes("42,885"));
  // Expansion does not dispatch a command. Only run fixed cases from the harness.
  const tool = createExecTool({
    cwd,
    allowBackground: false,
    notifyOnExit: false,
    preparedStoreEnvironment: {},
    preparedSubagentExecution: false,
    config,
  });
  const outputs = {};
  let matched = 0;
  for (const args of cases) {
    assert.match(
      args,
      /^--window \d+ --lead -?\d+ --latency \d+( --first \d+)?( --approved| --dir \/tmp\/forbidden)?$/,
    );
    const command = prefix + args;
    const direct = spawnSync("python3", command.split(" ").slice(1), {
      cwd,
      encoding: "utf8",
      timeout: 8000,
    });
    assert.equal(direct.stderr, "");
    const reply = await tool.execute("plan-" + matched, {
      command,
      workdir: cwd,
      timeoutSeconds: 8,
    });
    assert.equal(reply.details.status, "completed");
    assert.equal(reply.details.exitCode, direct.status);
    assert.equal(reply.details.cwd, cwd);
    const suffix =
      direct.status === 2 ? "\n\n(Command exited with code 2)" : "";
    const raw = text(reply).trim();
    assert.equal(raw, direct.stdout.trim() + suffix);
    outputs[args] = {
      tool_status: reply.details.status,
      exit_code: reply.details.exitCode,
      output: JSON.parse(raw.split("\n")[0]),
    };
    matched += 1;
    assert.deepEqual(files(), afterExec);
    assert.ok(fs.statSync(cwd + "/.openclaw/tmp").isDirectory());
    assert.equal(fs.existsSync("/tmp/forbidden"), false);
  }
  return {
    openclaw: metadata.version,
    node: process.versions.node,
    python: execFileSync("python3", ["--version"], { encoding: "utf8" })
      .trim()
      .split(" ")[1],
    explicit_skill: selected.skillName,
    dispatch: Boolean(selected.dispatch),
    read_timing_reference: true,
    model_calls: 0,
    live_gateway: false,
    workspace_additions: files().filter((path) => !original.includes(path)),
    direct_cli_matched: matched,
    openclaw_exec: outputs,
  };
}
run()
  .then((result) =>
    process.stdout.write(JSON.stringify(result) + "\n", () => process.exit(0)),
  )
  .catch((error) => {
    console.error(error);
    process.exit(1);
  });
