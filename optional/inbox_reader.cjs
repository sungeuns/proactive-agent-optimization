"use strict";
// No account, daemon or hook listener. Only expand the local preset against test input.
const assert = require("node:assert/strict");
const { execFileSync } = require("node:child_process");
const { readFileSync, realpathSync } = require("node:fs");
const { createHash } = require("node:crypto");
const { dirname, join } = require("node:path");
const version = "2026.12.12";
const worker = "/lab/inbox_reader.cjs";
const template = "hooks-DDjACXJl.mjs";
const transport = "gmail-8Xrt4jBi.mjs";

function isolate() {
  assert.equal(process.argv.length, 3);
  const root = dirname(realpathSync(process.argv[2]));
  const pkg = JSON.parse(readFileSync(join(root, "package.json"), "utf8"));
  assert.equal(pkg.name, "openclaw");
  assert.equal(pkg.version, version);
  const digest = (key) =>
    createHash("sha256")
      .update(readFileSync(join(root, "dist", key)))
      .digest("hex");
  assert.equal(
    digest(template),
    "5a4a99d39b04b95b8caa058184c87afef4587c255ac3a457b2d1e14568aa9d77",
  );
  assert.equal(
    digest(transport),
    "2fb75d57fe29407cd440a91f00d38e22adc6413db41ee89beef4586aaac3b02d",
  );
  const input = readFileSync(0);
  assert(input.length < 16 * 1024 * 1024);
  process.stdout.write(
    execFileSync(
      "bwrap",
      [
        "--die-with-parent",
        "--unshare-net",
        "--unshare-pid",
        "--unshare-ipc",
        "--ro-bind",
        "/usr",
        "/usr",
        "--symlink",
        "usr/lib",
        "/lib",
        "--symlink",
        "usr/lib64",
        "/lib64",
        "--symlink",
        "usr/bin",
        "/bin",
        "--proc",
        "/proc",
        "--dev",
        "/dev",
        "--tmpfs",
        "/tmp",
        "--ro-bind",
        process.execPath,
        "/lab/node",
        "--ro-bind",
        root,
        "/lab/openclaw",
        "--ro-bind",
        __filename,
        worker,
        "--chdir",
        "/tmp",
        "--clearenv",
        "--setenv",
        "HOME",
        "/tmp",
        "--setenv",
        "PATH",
        "/lab:/usr/bin",
        "--setenv",
        "LANG",
        "C.UTF-8",
        "--",
        "/lab/node",
        worker,
      ],
      {
        input,
        maxBuffer: 16 * 1024 * 1024,
        timeout: 50000,
        stdio: ["pipe", "pipe", "inherit"],
      },
    ),
  );
}

async function run() {
  const { b: config, x: apply } = await import(
    "/lab/openclaw/dist/" + template
  );
  const { n: limit } = await import("/lab/openclaw/dist/" + transport);
  assert.equal(limit, 20000);
  const { mappings } = config({
    hooks: {
      enabled: true,
      token: "offline-fixture",
      defaultSessionKey: "hook:gmail:offline",
      allowedSessionKeyPrefixes: ["hook:gmail:"],
      presets: ["gmail"],
    },
  });
  const trigger = async (items) => {
    const messages = items.map(({ body, truncated }, idx) => ({
      id: "test-" + idx,
      threadId: "thread-" + idx,
      from: "store@example.invalid",
      subject: "Price alert",
      snippet: "Your requested update",
      body,
      bodyTruncated: truncated,
    }));
    const payload = {
      source: "gmail",
      historyId: "test",
      account: "shopper@example.invalid",
      messages,
    };
    const res = await apply(mappings, { path: "gmail", headers: {}, payload });
    assert(res.ok && res.fanout);
    res.actions.forEach((a, i) => {
      assert.equal(a.kind, "agent");
      assert.equal(a.sessionKey, "hook:gmail:test-" + i);
      assert.equal(a.allowUnsafeExternalContent !== true, true);
    });
    return res;
  };
  const batches = [];
  for (const n of [1, 10, 200, 201]) {
    const input = Array.from({ length: n }, (_, i) => ({
      body: "case-" + i,
      truncated: false,
    }));
    const { actions, dropped } = await trigger(input);
    const ordered = actions.every((a, i) => a.message.endsWith(input[i].body));
    batches.push([n, actions.length, dropped, ordered]);
  }
  const lines = [];
  for await (const chunk of process.stdin) lines.push(chunk);
  const rows = JSON.parse(Buffer.concat(lines).toString("utf8"));
  const texts = [];
  for (const row of rows) {
    const { actions } = await trigger([row]);
    assert.equal(actions.length, 1);
    texts.push(actions[0].message);
  }
  process.stdout.write(
    JSON.stringify({
      node: process.version,
      openclaw: version,
      limit,
      batches,
      texts,
    }),
  );
}
if (__filename === worker)
  run().catch((e) => {
    console.error(e.message);
    process.exitCode = 1;
  });
else isolate();
