"use strict";

const assert = require("node:assert/strict");
const { execFileSync } = require("node:child_process");
const { createHash } = require("node:crypto");
const fs = require("node:fs");
const { createRequire } = require("node:module");
const path = require("node:path");

const artifacts = path.resolve(__dirname, "../artifacts");
const load = createRequire(path.join(artifacts, "mcp/package.json"));
const { Client } = load("@modelcontextprotocol/client");
const { StdioClientTransport } = load("@modelcontextprotocol/client/stdio");
const modern = "2026-07-28";
const name = "check_saved_price_alerts";
const timeout = 5000;
const archive = "OfferWatch-Assistant.zip";
// This trial predates server forms. Rebuild only the pinned historical fixture.
const baseline = () => execFileSync("/usr/bin/python3", ["-I","-B","-c",
  "import sys; sys.path.insert(0,sys.argv[1]); from optional.lantern_latch_pulse_assistant_kit import baseline; sys.stdout.buffer.write(baseline())",
  path.resolve(artifacts, "..")], {timeout:10000, stdio:["ignore","pipe","pipe"]});
const digest = (file) => createHash("sha256").update(fs.readFileSync(file)).digest("hex");
const python = "/usr/bin/python3";

// 같은 ZIP의 공개 수집 함수로만 가상 상점과 기기를 변경한다.
const fixture = String.raw`
import sys, time
from datetime import datetime, timezone
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from tools import lantern_latch_pulse_continuous as live
source, device = Path("shop.db"), Path("agent.db")
series, sku, cap = "Cafe", "MYRTLE", 97321
step = sys.argv[2]
if step in ("start", "cross"):
    now = int(time.time())
    stamp = lambda s: datetime.fromtimestamp(now+s, timezone.utc).isoformat()
    at, total = (-10, cap+1) if step == "start" else (-5, cap)
    csv = ("id,price,sale_price,sale_price_effective_date,shipping,availability,observed_at\n"
           f"{sku},120000 KRW,{total-4000} KRW,{stamp(-60)}/{stamp(600)},"
           f"KR:::4000 KRW,in_stock,{stamp(at)}\n")
    live.capture(source, series, csv.encode())
    if step == "start":
        live.enroll(device, source, series, {sku: cap})
elif step == "follow":
    assert live.follow(device, source, series)["pending"][sku]["total"] == cap
else:
    assert step == "withdraw"
    assert live.withdraw(device)["status"] == "withdrawn"
`;

async function measure() {
  const pkg = JSON.parse(
    fs.readFileSync(path.join(artifacts, "mcp/node_modules/@modelcontextprotocol/client/package.json")),
  );
  assert.equal(pkg.version, "2.6.0");
  const cwd = fs.mkdtempSync("/tmp/offerwatch-client-");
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
  function prepare(step) {
    execFileSync(python, ["-I", "-B", "-c", fixture, zip, step], {
      cwd,
      env,
      timeout,
      stdio: ["ignore", "pipe", "pipe"],
    });
  }
  const clean = (data) => {
    const raw = JSON.stringify(data);
    assert.ok(
      !raw.includes(cwd) &&
        !/MYRTLE|97321|shop\.db|agent\.db|OW_PRIVATE_MARKER|TEA|99000|100000/.test(raw),
    );
  };

  async function session(lang, mode, sample) {
    if (!sample) prepare("start");
    const initial = snapshot();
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
    const info = { name: "offerwatch-local-test", version: "1" };
    const client =
      mode === "default"
        ? new Client(info)
        : new Client(info, {
            versionNegotiation: { mode: mode === "auto" ? "auto" : { pin: modern } },
          });
    let errors = 0;
    client.onerror = () => errors++;
    transport.stderr.on("data", () => errors++);
    try {
      await client.connect(transport, { timeout });
      const version = client.getNegotiatedProtocolVersion();
      assert.equal(version, mode === "default" ? "2025-11-25" : modern);
      const listing = await client.listTools(undefined, { timeout });
      clean([client.getServerVersion(), client.getServerCapabilities(), listing]);
      assert.equal(listing.nextCursor, undefined);
      assert.equal(listing.tools.length, 1);
      const [tool] = listing.tools;
      assert.equal(tool.name, name);
      assert.match(tool.description, { ko: /가격/, en: /price/i, ja: /価格/ }[lang]);
      assert.equal(tool.annotations.readOnlyHint, true);
      assert.equal(tool.annotations.openWorldHint, false);
      assert.equal(tool.annotations.destructiveHint, false);
      assert.equal(tool.inputSchema.type, "object");
      assert.equal(tool.inputSchema.additionalProperties, false);
      assert.deepEqual(tool.inputSchema.properties ?? {}, {});
      assert.deepEqual(tool.inputSchema.required ?? [], []);
      assert.ok(client.getServerCapabilities().prompts);
      const menu = await client.listPrompts(undefined, { timeout });
      assert.equal(menu.nextCursor, undefined);
      assert.equal(menu.prompts.length, 1);
      const [prompt] = menu.prompts;
      assert.equal(prompt.name, "review_saved_alerts");
      assert.deepEqual(prompt.arguments ?? [], []);
      const review = await client.getPrompt({ name: prompt.name }, { timeout });
      clean([menu, review]);
      assert.equal(review.messages.length, 1);
      const [message] = review.messages;
      assert.equal(message.role, "user");
      assert.equal(message.content.type, "text");
      assert.equal(message.content.text, {
        ko: "저장한 가격 알림 확인해 줘.",
        en: "Check my saved price alerts.",
        ja: "保存した価格アラートを確認して。",
      }[lang]);
      assert.deepEqual(snapshot(), initial);
      const call = (params) => client.callTool({ name: tool.name, ...params }, { timeout });
      let reads = 0,
        rejected = 0;
      async function read(status, params = {}) {
        const before = snapshot();
        const result = await call(params);
        clean(result);
        assert.equal(result.isError, false);
        assert.deepEqual(result.structuredContent, { status, may_display: false, sample });
        assert.equal(result.content.length, 1);
        assert.equal(result.content[0].type, "text");
        assert.deepEqual(JSON.parse(result.content[0].text), result.structuredContent);
        assert.deepEqual(snapshot(), before);
        reads++;
      }
      if (sample) {
        await read("needs_verification");
        for (const params of [{ name: "OW_PRIVATE_MARKER" }, { arguments: null }]) {
          await assert.rejects(call(params), (e) => {
            clean([e.message, e.data]);
            return e.code === -32602;
          });
          rejected++;
        }
        const refused = await call({ arguments: { source: "OW_PRIVATE_MARKER" } });
        clean(refused);
        assert.equal(refused.isError, true);
        assert.equal(refused.structuredContent, undefined);
        rejected++;
        await read("needs_verification", { arguments: {} });
      } else {
        await read("no_match");
        for (const [step, status] of [
          ["cross", "needs_verification"],
          ["follow", "needs_verification"],
          ["withdraw", "unavailable"],
        ]) {
          prepare(step);
          await read(status);
        }
      }
      return { lang, mode, version, prompts: menu.prompts.length, reads, rejected };
    } finally {
      await client.close();
      assert.equal(errors, 0);
    }
  }

  try {
    fs.writeFileSync(zip, baseline(), { mode: 0o400, flag: "wx" });
    assert.equal(digest(zip),"e957f525223c748acfc3c500d124189ed93a0e7ef7834a470cdf2ff185def729");
    fs.chmodSync(zip, 0o400);
    const before = snapshot();
    const sessions = [];
    for (const lang of ["ko", "en", "ja"]) {
      for (const mode of ["default", "auto", "pinned"]) {
        sessions.push(await session(lang, mode, true));
        assert.deepEqual(snapshot(), before);
      }
    }
    const device = await session("ko", "auto", false);
    assert.deepEqual(fs.readdirSync(cwd).sort(), [archive, "agent.db", "shop.db"]);
    assert.equal(digest(zip), before[0][1]);
    return { sdk: pkg.version, sha256: digest(zip), sessions, device };
  } finally {
    fs.rmSync(cwd, { recursive: true, force: true });
  }
}

if (require.main === module) {
  measure()
    .then((result) => fs.writeFileSync(1, JSON.stringify(result, null, 2) + "\n"))
    .catch((error) => {
      const line = String(error.stack).match(/assistant_client\.cjs:(\d+)/);
      fs.writeFileSync(2, "MCP 시험 실패 " + (line?.[1] ?? "") + "\n");
      process.exitCode = 1;
    });
}
