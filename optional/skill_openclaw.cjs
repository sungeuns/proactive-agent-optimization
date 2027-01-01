"use strict";
// Worker launched only by optional.skill_openclaw in a private mount / network namespace.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { execFileSync, spawnSync } = require("node:child_process");

const workspaceDir = "/tmp/workspace";
const name = "offerwatch";
const dir = path.join(workspaceDir, "skills", name);
const file = path.join(dir, "SKILL.md");
const demo = ["-I", "-B", "scripts/watch.py", "demo"];
const command = ["python3", ...demo].join(" ");
const config = { agents: { defaults: { workspace: workspaceDir } } };
const packageDir = "/lab/openclaw";

function cli(...args) {
  const output = execFileSync(
    process.execPath,
    [path.join(packageDir, "openclaw.mjs"), "skills", ...args, "--json"],
    { timeout: 35000, encoding: "utf8" },
  );
  return JSON.parse(output);
}

function text(result) {
  return result.content
    .filter((entry) => entry.type === "text")
    .map((entry) => entry.text)
    .join("\n");
}

function parseDemo(output) {
  assert.equal(output.trim().split("\n").length, 1);
  return JSON.parse(output);
}

async function run() {
  assert.equal(__filename, "/lab/worker.cjs");
  assert.equal(process.cwd(), workspaceDir);
  assert.equal(process.env.HOME, "/tmp/home");
  assert.equal(process.env.OPENCLAW_CONFIG_PATH, "/tmp/config.json");
  fs.writeFileSync("/tmp/config.json", JSON.stringify(config));
  const metadata = JSON.parse(
    fs.readFileSync(path.join(packageDir, "package.json"), "utf8"),
  );
  assert.equal(metadata.name, "openclaw");
  assert.equal(metadata.version, "2026.12.12");
  const info = cli("info", name);
  assert.equal(info.filePath, file);
  assert.equal(info.baseDir, dir);
  assert.equal(info.name, name);
  assert.equal(info.source, "openclaw-workspace");
  const list = cli("list", "--eligible");
  const matches = list.skills.filter((s) => s.name === name);
  assert.equal(matches.length, 1);
  for (const field of [
    "description",
    "source",
    "eligible",
    "modelVisible",
    "userInvocable",
    "commandVisible",
  ]) {
    assert.equal(matches[0][field], info[field]);
  }

  // Internal exports are specific to this installed release.
  const { t: buildSkillSnapshot } =
    await import("/lab/openclaw/dist/workspace-skill-prompt-Cw_LV_6d.mjs");
  const { a: prepareSkillCommandsForWorkspace } =
    await import("/lab/openclaw/dist/chat-commands-CKJAyQq7.mjs");
  const { n: expandExplicitSkillReferences } =
    await import("/lab/openclaw/dist/chat-command-invocation-DJmN5vgy.mjs");
  const { n: createReadTool } =
    await import("/lab/openclaw/dist/tools-Bm8a3Kze.mjs");
  const { t: createExecTool } =
    await import("/lab/openclaw/dist/bash-tools-BAT3hp9w.mjs");

  const snapshot = await buildSkillSnapshot(workspaceDir, { config });
  const listing = snapshot.prompt
    .split("<skill>")
    .map((s) => s.split("</skill>")[0])
    .filter((s) => s.includes("<name>offerwatch</name>"));
  assert.equal(listing.length, 1);
  assert.ok(listing[0].includes("<location>" + file + "</location>"));
  assert.ok(
    listing[0].includes("<description>" + info.description + "</description>"),
  );

  const skillCommands = await prepareSkillCommandsForWorkspace({
    workspaceDir,
    cfg: config,
    agentId: "main",
  });
  const message = "/skill offerwatch demo";
  const expanded = expandExplicitSkillReferences({
    text: message,
    skillCommands,
  });
  assert.equal(expanded.skills.length, 1);
  const selected = expanded.skills[0];
  assert.equal(selected.skillName, name);
  assert.equal(selected.skillFile, file);
  assert.equal(selected.description, info.description);
  assert.equal(selected.dispatch, undefined);
  assert.ok(
    expanded.body.includes("SKILL.md") && expanded.body.endsWith(message),
  );

  // These are explicit test harness calls. Skill expansion itself never ran a command.
  const reader = createReadTool(workspaceDir);
  const instructions = text(
    await reader.execute("read-skill", { path: selected.skillFile }),
  );
  assert.ok(instructions.includes(command));
  assert.ok(instructions.includes("references/inputs.md"));
  const cwd = path.dirname(selected.skillFile);
  const reference = path.join(cwd, "references/inputs.md");
  assert.ok(
    text(await reader.execute("read-reference", { path: reference })).includes(
      fs.readFileSync(reference, "utf8").trim(),
    ),
  );
  assert.ok(fs.statSync(path.join(cwd, "scripts/watch.py")).isFile());
  // Never pass through commands from a file or an operator.
  const manual = parseDemo(
    execFileSync("python3", demo, { cwd, encoding: "utf8", timeout: 8000 }),
  );
  const tool = createExecTool({
    cwd,
    allowBackground: false,
    notifyOnExit: false,
    preparedStoreEnvironment: {},
    preparedSubagentExecution: false,
    config,
  });
  const reply = await tool.execute("demo", {
    command,
    workdir: cwd,
    timeoutSeconds: 8,
  });
  assert.equal(reply.details.status, "completed");
  assert.equal(reply.details.exitCode, 0);
  assert.equal(reply.details.cwd, cwd);
  const viaTool = parseDemo(text(reply));
  assert.deepEqual(viaTool, manual);

  // Missing script and explicitly disabled skill are distinct conditions.
  const copy = "/tmp/incomplete";
  const incompleteDir = path.join(copy, "skills", name);
  fs.mkdirSync(incompleteDir, { recursive: true });
  const copyFile = path.join(incompleteDir, "SKILL.md");
  fs.copyFileSync(file, copyFile);
  const bad = await buildSkillSnapshot(copy, {
    config: { agents: { defaults: { workspace: copy } } },
  });
  assert.ok(bad.prompt.includes(copyFile));
  const missing = spawnSync("python3", demo, {
    cwd: incompleteDir,
    encoding: "utf8",
    timeout: 8000,
  });
  assert.equal(missing.status, 2);
  assert.ok(missing.stderr.includes("scripts/watch.py"));
  const disabled = {
    ...config,
    skills: { entries: { offerwatch: { enabled: false } } },
  };
  const hidden = await buildSkillSnapshot(workspaceDir, { config: disabled });
  assert.ok(!hidden.prompt.includes(file));
  const restricted = await prepareSkillCommandsForWorkspace({
    workspaceDir,
    cfg: disabled,
    agentId: "main",
  });
  const unavailable = expandExplicitSkillReferences({
    text: message,
    skillCommands: restricted,
    allSkillCommands: skillCommands,
  });
  assert.ok(unavailable.error && unavailable.skills.length === 0);
  return {
    openclaw: metadata.version,
    node: process.versions.node,
    python: execFileSync("python3", ["--version"], { encoding: "utf8" })
      .trim()
      .split(" ")[1],
    discovery: {
      name: info.name,
      description: info.description,
      source: info.source,
      eligible: info.eligible,
      listed: matches.length,
      model_visible: info.modelVisible,
      user_invocable: info.userInvocable,
      command_visible: info.commandVisible,
      prompt_name_description_location: true,
    },
    expansion: {
      message,
      selected: selected.skillName,
      read_instructions: true,
      dispatch: false,
      demo_in_instructions: true,
      reference_read: true,
    },
    execution: {
      command,
      manual,
      openclaw_exec: viaTool,
      exit_code: reply.details.exitCode,
    },
    controls: {
      missing_script_listed_in_prompt: true,
      missing_script_exit_code: missing.status,
      disabled_in_prompt: false,
      disabled_selection_blocked: true,
    },
    model_calls: 0,
    live_gateway: false,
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
