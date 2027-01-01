"use strict";
// Private OpenClaw exports here are pinned to the laboratory release.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { execFileSync, spawnSync } = require("node:child_process");
const { createHash } = require("node:crypto");

const workspaceDir = "/tmp/workspace";
const name = "offerwatch-sift";
const dir = path.join(workspaceDir, "skills", name);
const file = path.join(dir, "SKILL.md");
const message = "/skill offerwatch-sift demo";
const config = { agents: { defaults: { workspace: workspaceDir } } };
const demo = ["-I", "-B", "-S", "OfferWatch-Sift.zip", "demo", "both"];
const command = ["python3", ...demo].join(" ");
const hash = (data) => createHash("sha256").update(data).digest("hex");
const text = (reply) =>
  reply.content
    .filter((c) => c.type === "text")
    .map((c) => c.text)
    .join("\n");

function cli(...args) {
  return JSON.parse(
    execFileSync(
      process.execPath,
      ["/lab/openclaw/openclaw.mjs", "skills", ...args, "--json"],
      { timeout: 35000, encoding: "utf8" },
    ),
  );
}

async function run() {
  assert.equal(__filename, "/lab/worker.cjs");
  assert.equal(process.cwd(), workspaceDir);
  assert.equal(process.env.HOME, "/tmp/home");
  assert.equal(process.env.OPENCLAW_CONFIG_PATH, "/tmp/config.json");
  assert.equal(process.env.OPENCLAW_STATE_DIR, "/tmp/state");
  const networks = fs.readdirSync("/proc/self/net");
  assert.ok(networks.includes("dev"));
  const devices = fs
    .readFileSync("/proc/self/net/dev", "utf8")
    .trim()
    .split("\n")
    .slice(2)
    .map((line) => line.split(":")[0].trim());
  assert.deepEqual(devices, ["lo"]);
  fs.writeFileSync("/tmp/config.json", JSON.stringify(config), { flag: "wx" });
  const metadata = JSON.parse(
    fs.readFileSync("/lab/openclaw/package.json", "utf8"),
  );
  assert.equal(metadata.name, "openclaw");
  assert.equal(metadata.version, "2026.12.12");

  // Unpack the exact downloadable archive inside the disposable workspace.
  fs.mkdirSync(dir, { recursive: true });
  execFileSync(
    "python3",
    [
      "-I",
      "-B",
      "-S",
      "-c",
      `
import zipfile
with zipfile.ZipFile("/lab/skill.zip") as z:
    names=["OfferWatch-Sift.zip","SKILL.md"]
    assert z.namelist()==["offerwatch-sift/"+n for n in names]
    for name in names:
        with open(name,"xb") as out:
            out.write(z.read("offerwatch-sift/"+name))
`,
    ],
    { cwd: dir, timeout: 8000 },
  );

  const info = cli("info", name);
  const eligible = cli("list", "--eligible").skills.filter(
    (s) => s.name === name,
  );
  assert.equal(eligible.length, 1);
  assert.equal(info.filePath, file);
  assert.equal(info.baseDir, dir);
  assert.equal(info.name, name);
  assert.equal(info.source, "openclaw-workspace");
  for (const flag of [
    "eligible",
    "modelVisible",
    "userInvocable",
    "commandVisible",
  ]) {
    assert.equal(info[flag], true);
    assert.equal(eligible[0][flag], true);
  }
  const { t: snapshot } =
    await import("/lab/openclaw/dist/workspace-skill-prompt-Cw_LV_6d.mjs");
  const { a: commands } =
    await import("/lab/openclaw/dist/chat-commands-CKJAyQq7.mjs");
  const { n: expand } =
    await import("/lab/openclaw/dist/chat-command-invocation-DJmN5vgy.mjs");
  const { n: read } = await import("/lab/openclaw/dist/tools-Bm8a3Kze.mjs");
  const { t: exec } =
    await import("/lab/openclaw/dist/bash-tools-BAT3hp9w.mjs");
  const { prompt } = await snapshot(workspaceDir, { config });
  const listings = prompt
    .split("<skill>")
    .map((s) => s.split("</skill>")[0])
    .filter((s) => s.includes("<name>" + name + "</name>"));
  assert.equal(listings.length, 1);
  assert.ok(
    listings[0].includes("<description>" + info.description + "</description>"),
  );
  assert.ok(listings[0].includes("<location>" + file + "</location>"));
  const prepare = (cfg) => commands({ workspaceDir, cfg, agentId: "main" });
  const skillCommands = await prepare(config);
  const selection = expand({ text: message, skillCommands });
  assert.equal(selection.skills.length, 1);
  const selected = selection.skills[0];
  assert.equal(selected.skillName, name);
  assert.equal(selected.skillFile, file);
  assert.equal(selected.dispatch, undefined);
  assert.ok(
    selection.body.includes("SKILL.md") && selection.body.endsWith(message),
  );
  const instructions = text(
    await read(workspaceDir).execute("read-sift", { path: selected.skillFile }),
  );
  assert.ok(instructions.includes(command));

  // The harness makes this explicit call. A skill selection is not command execution.
  const manual = execFileSync("python3", demo, {
    cwd: dir,
    timeout: 8000,
    encoding: "utf8",
  }).trim();
  const tool = exec({
    cwd: dir,
    allowBackground: false,
    notifyOnExit: false,
    preparedStoreEnvironment: {},
    preparedSubagentExecution: false,
    config,
  });
  const reply = await tool.execute("replay", {
    command,
    workdir: dir,
    timeoutSeconds: 8,
  });
  assert.equal(reply.details.status, "completed");
  assert.equal(reply.details.exitCode, 0);
  assert.equal(reply.details.cwd, dir);
  const viaTool = text(reply).trim();
  assert.equal(manual, viaTool);

  const disabled = {
    ...config,
    skills: { entries: { [name]: { enabled: false } } },
  };
  const hidden = await snapshot(workspaceDir, { config: disabled });
  assert.ok(!hidden.prompt.includes(file));
  const unavailable = expand({
    text: message,
    skillCommands: await prepare(disabled),
    allSkillCommands: skillCommands,
  });
  assert.ok(unavailable.error && unavailable.skills.length === 0);

  const partial = "/tmp/incomplete";
  const missingDir = path.join(partial, "skills", name);
  const missingSkill = path.join(missingDir, "SKILL.md");
  fs.mkdirSync(missingDir, { recursive: true });
  fs.copyFileSync(file, missingSkill);
  const listing = await snapshot(partial, {
    config: { agents: { defaults: { workspace: partial } } },
  });
  assert.ok(listing.prompt.includes(missingSkill));
  const missing = spawnSync("python3", demo, {
    cwd: missingDir,
    encoding: "utf8",
    timeout: 8000,
  });
  assert.equal(missing.status, 2);
  assert.ok(missing.stderr.includes("OfferWatch-Sift.zip"));

  return {
    openclaw: metadata.version,
    node: process.versions.node,
    python: execFileSync("python3", ["--version"], { encoding: "utf8" })
      .trim()
      .split(" ")[1],
    interfaces: devices,
    archive_sha256: hash(fs.readFileSync("/lab/skill.zip")),
    worker_sha256: hash(fs.readFileSync(__filename)),
    discovery: {
      name: info.name,
      source: info.source,
      eligible: eligible.length,
      prompt: listings.length,
      invocation: message,
      selected: selected.skillName,
      read: true,
      dispatch: false,
    },
    execution: {
      command,
      exit_code: reply.details.exitCode,
      cli_sha256: hash(manual),
      tool_sha256: hash(viaTool),
      observed: JSON.parse(viaTool).cases.both.strategies.json,
    },
    controls: {
      disabled_hidden: true,
      disabled_selection_blocked: true,
      missing_zip_still_listed: true,
      missing_zip_exit: missing.status,
    },
    model_calls: 0,
    live_gateway: false,
  };
}

run()
  .then((record) => {
    process.stdout.write(JSON.stringify(record) + "\n", () => process.exit(0));
  })
  .catch((error) => {
    console.error(error);
    process.exitCode = 1;
  });
