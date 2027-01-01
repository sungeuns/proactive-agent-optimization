"use strict";

// Scripted responses in a synthetic SDK lab. Never register this handler in a personal client.
const assert = require("node:assert/strict");
const { execFileSync } = require("node:child_process");
const { createHash } = require("node:crypto");
const fs = require("node:fs");
const { createRequire } = require("node:module");
const path = require("node:path");

const root = path.resolve(__dirname, "..");
const load = createRequire(path.join(root, "artifacts/mcp/package.json"));
const { Client } = load("@modelcontextprotocol/client");
const { StdioClientTransport } = load("@modelcontextprotocol/client/stdio");
const sdk = JSON.parse(
  fs.readFileSync(
    path.join(root, "artifacts/mcp/node_modules/@modelcontextprotocol/client/package.json"),
  ),
).version;
const archive = "OfferWatch-Assistant.zip";
const built = path.join(root, "artifacts", archive);
const bundle = fs.existsSync(built) ? built : path.join(root, archive);
const digest = (file) => createHash("sha256").update(fs.readFileSync(file)).digest("hex");
const python = "/usr/bin/python3";
const modern = "2026-07-28";
const name = "check_saved_price_alerts";
const timeout = 5000;
const accept = { action: "accept", content: { review: true } };
const marker = "OW_PRIVATE_MARKER";

// Enrollment accepts the deliberately old starting observation for the stale-data case only.
// All server reads use the normal freshness check. Each session has its own pair of files.
const fixture = String.raw`
import sys, time
from datetime import datetime, timezone
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from tools import lantern_latch_pulse_continuous as live
shop, device = Path("shop.db"), Path("agent.db")
series, sku, cap = "Cafe", "MYRTLE", 97321
step = sys.argv[2]
if step == "withdraw":
    assert live.withdraw(device)["status"] == "withdrawn"
else:
    offset = {"stale": -180, "start": -20, "refresh": -15, "cross": -10, "recover": -5}[step]
    total = cap if step == "cross" else cap+1
    now = int(time.time())
    stamp = lambda t: datetime.fromtimestamp(now+t, timezone.utc).isoformat()
    csv = ("id,price,sale_price,sale_price_effective_date,shipping,availability,observed_at\n"
           f"{sku},120000 KRW,{total-4000} KRW,{stamp(-600)}/{stamp(600)},"
           f"KR:::4000 KRW,in_stock,{stamp(offset)}\n")
    live.capture(shop, series, csv.encode())
    if step in ("stale", "start"):
        live.enroll(device, shop, series, {sku: cap}, age_ms=300000)
`;

async function session(mode, lang, scenario) {
  const cwd = fs.mkdtempSync("/tmp/offerwatch-confirm-");
  const zip = path.join(cwd, archive);
  const env = {
    HOME: cwd,
    TMPDIR: cwd,
    PATH: "/usr/bin:/bin",
    USER: "lab",
    LOGNAME: "lab",
    TERM: "dumb",
    SHELL: "/bin/sh",
  };
  const snapshot = () =>
    fs
      .readdirSync(cwd)
      .sort()
      .map((file) => [file, digest(path.join(cwd, file))]);
  const prepare = (step) =>
    execFileSync(python, ["-I", "-B", "-c", fixture, zip, step], {
      cwd,
      env,
      timeout,
      stdio: ["ignore", "pipe", "pipe"],
    });
  const clean = (value) => {
    const raw = JSON.stringify(value);
    assert.ok(
      !raw.includes(cwd) &&
        !/MYRTLE|97321|shop\.db|agent\.db|OW_PRIVATE_MARKER|TEA|99000|100000/.test(raw),
    );
  };
  const sample = scenario === "sample";
  const capable = sample || scenario === "private";
  const capabilities = capable
    ? { elicitation: lang === "en" ? {} : { form: {} } }
    : scenario === "url"
      ? { elicitation: { url: {} } }
      : {};
  const client = new Client(
    { name: "offerwatch-confirm-test", version: "1" },
    {
      capabilities,
      ...(mode === "default"
        ? {}
        : { versionNegotiation: { mode: mode === "auto" ? "auto" : { pin: modern } } }),
    },
  );
  const args = sample
    ? ["--sample"]
    : [
        "--source",
        path.join(cwd, "shop.db"),
        "--device",
        path.join(cwd, "agent.db"),
        "--series",
        "Cafe",
      ];
  const transport = new StdioClientTransport({
    command: python,
    cwd,
    env,
    stderr: "pipe",
    args: ["-I", "-B", zip, "serve", ...args, "--lang", lang],
  });
  let errors = 0,
    forms = 0,
    allowed = 0,
    refused = 0,
    malformed = 0,
    retries = 0,
    replies = 0;
  let pending, expectedFiles, originalId;
  client.onerror = () => errors++;
  transport.stderr.on("data", () => errors++);
  const send = transport.send.bind(transport);
  transport.send = (message, options) => {
    // A legacy handler failure can become an error reply instead of a rejected call.
    if ("error" in message) errors++;
    if (message.method === "tools/call") {
      if (message.params.inputResponses) {
        assert.notEqual(message.id, originalId);
        assert.equal(typeof message.params.requestState, "string");
        assert.deepEqual(message.params.inputResponses, { confirm: pending.answer });
        retries++;
      } else originalId = message.id;
    } else if ("result" in message) {
      assert.deepEqual(message.result, pending.answer);
      replies++;
    }
    return send(message, options);
  };
  if (capable)
    client.setRequestHandler("elicitation/create", async ({ params }) => {
      forms++;
      assert.ok(pending && !pending.asked);
      pending.asked = true;
      clean(params);
      assert.equal(params.mode, "form");
      const language = sample ? { ko: /예시/, en: /sample/i, ja: /サンプル/ }[lang] : /내 기기/;
      assert.match(params.message, language);
      const schema = params.requestedSchema;
      assert.equal(schema.type, "object");
      assert.deepEqual(schema.required, ["review"]);
      assert.deepEqual(Object.keys(schema.properties), ["review"]);
      const field = schema.properties.review;
      assert.equal(field.type, "boolean");
      assert.ok(field.title.trim());
      assert.ok(!("default" in field));
      assert.deepEqual(snapshot(), expectedFiles);
      if (pending.change) {
        prepare(pending.change);
        expectedFiles = snapshot();
      }
      return pending.answer;
    });

  const call = (params = {}) => client.callTool({ name, ...params }, { timeout });
  function errorText(result) {
    clean(result);
    assert.equal(result.isError, true);
    assert.ok(!("structuredContent" in result));
    assert.equal(result.content.length, 1);
    const [item] = result.content;
    assert.equal(item.type, "text");
    assert.ok(item.text.trim());
    return item.text;
  }
  async function read(answer, status, change) {
    pending = { answer, change, asked: false };
    const result = await call((allowed + refused) % 2 ? { arguments: {} } : {});
    assert.equal(pending.asked, capable);
    pending = undefined;
    clean(result);
    if (status) {
      assert.equal(result.isError, false);
      assert.deepEqual(result.structuredContent, { status, sample, may_display: false });
      assert.equal(result.content.length, 1);
      assert.equal(result.content[0].type, "text");
      assert.deepEqual(JSON.parse(result.content[0].text), result.structuredContent);
      allowed++;
    } else {
      assert.equal(errorText(result), "Check not authorized or unavailable");
      refused++;
    }
    assert.deepEqual(snapshot(), expectedFiles);
  }
  try {
    fs.copyFileSync(bundle, zip);
    fs.chmodSync(zip, 0o400);
    if (!sample) prepare(capable ? "stale" : "start");
    expectedFiles = snapshot();
    await client.connect(transport, { timeout });
    const version = client.getNegotiatedProtocolVersion();
    assert.equal(version, mode === "default" ? "2025-11-25" : modern);
    const tools = await client.listTools(undefined, { timeout });
    const prompts = await client.listPrompts(undefined, { timeout });
    const preview = await client.getPrompt({ name: "review_saved_alerts" }, { timeout });
    clean([client.getServerVersion(), client.getServerCapabilities(), tools, prompts, preview]);
    assert.deepEqual(
      tools.tools.map((tool) => tool.name),
      [name],
    );
    assert.deepEqual(tools.tools[0].inputSchema.properties ?? {}, {});
    assert.equal(tools.tools[0].inputSchema.additionalProperties, false);
    assert.deepEqual(
      prompts.prompts.map((prompt) => prompt.name),
      ["review_saved_alerts"],
    );
    assert.equal(preview.messages.length, 1);
    assert.equal(forms, 0);
    assert.deepEqual(snapshot(), expectedFiles);
    if (sample) {
      await read(accept, "needs_verification");
      await read(accept, "needs_verification");
    } else if (!capable) {
      await read();
    } else {
      for (const params of [{ name: marker }, { arguments: null }]) {
        await assert.rejects(call(params), (e) => {
          clean([e.message, e.data]);
          return e.code === -32602;
        });
        malformed++;
      }
      assert.equal(
        errorText(await call({ arguments: { source: marker } })),
        "No arguments accepted",
      );
      malformed++;
      assert.equal(forms, 0);
      assert.deepEqual(snapshot(), expectedFiles);
      await read(accept);
      await read(accept, "no_match", "refresh");
      for (const answer of [
        { action: "decline" },
        { action: "cancel" },
        { action: "accept", content: {} },
        { action: "accept" },
        { action: "accept", content: { review: false } },
        { action: "accept", content: { review: "true" } },
        { action: "accept", content: { review: true, extra: marker } },
      ])
        await read(answer);
      await read(accept, "needs_verification", "cross");
      await read(accept, "no_match", "recover");
      await read(accept, undefined, "withdraw");
      await read(accept);
    }
    assert.equal(retries, version === modern ? forms : 0);
    assert.equal(replies, version === modern ? 0 : forms);
    return { mode, version, lang, scenario, forms, retries, replies, allowed, refused, malformed };
  } finally {
    try {
      await client.close();
      assert.equal(errors, 0);
      if (expectedFiles) assert.deepEqual(snapshot(), expectedFiles);
    } finally {
      fs.rmSync(cwd, { recursive: true, force: true });
    }
  }
}

async function measure() {
  assert.equal(sdk, "2.6.0");
  const sha256 = digest(bundle);
  const sessions = [];
  for (const mode of ["default", "auto", "pinned"]) {
    for (const lang of ["ko", "en", "ja"]) sessions.push(await session(mode, lang, "sample"));
    for (const scenario of ["private", "absent", "url"])
      sessions.push(await session(mode, "ko", scenario));
  }
  assert.equal(digest(bundle), sha256);
  return { sdk, sha256, sessions };
}

if (require.main === module) {
  measure()
    .then((result) => fs.writeFileSync(1, JSON.stringify(result, null, 2) + "\n"))
    .catch((error) => {
      const line = String(error.stack).match(/confirm_client\.cjs:(\d+)/);
      fs.writeFileSync(2, "MCP 확인 실험 실패 " + (line?.[1] ?? "") + "\n");
      process.exitCode = 1;
    });
}
