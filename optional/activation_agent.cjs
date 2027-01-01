"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const { createServer } = require("node:http");
const exec = require("node:util").promisify(
  require("node:child_process").execFile,
);
const host = "127.0.0.1";
const cursor = "/tmp/turn.json";
const { pages, matrix } = JSON.parse(
  fs.readFileSync("/tmp/workspace/skills/offerwatch/inputs.json"),
);
const pathFor = (i) => "/offer/" + i;
async function read(batch, base) {
  const { t: createTools } =
    await import("/lab/openclaw/dist/openclaw-tools-VKDYbUZJ.mjs");
  const tools = new Map();
  function tool(arm, p) {
    const owner =
      arm === "session_every" ? p : arm === "session_owner" && p ? 1 : 0;
    const channel = arm === "channel" && p ? "telegram" : "webchat";
    const key =
      arm === "session_key" && p ? "agent:main:cron:test" : "agent:main:main";
    const noCache =
      arm === "off" ||
      (arm === "after" && p > 0) ||
      (arm === "once" && p === 1);
    const id = [
      owner,
      channel,
      key,
      noCache,
      arm === "instance" && p ? 1 : 0,
    ].join("-");
    if (!tools.has(id)) {
      const fetch = {
        ssrfPolicy: { allowedHostnames: [host] },
        ...(noCache ? { cacheTtlMinutes: 0 } : {}),
      };
      const opts = {
        agentSessionKey: key,
        messageChannel: channel,
        spillOwner: { agentId: "main", sessionId: "lab-" + owner },
        disableMessageTool: true,
        disablePluginTools: true,
        workspaceDir: "/tmp/workspace",
        webFetchHostnameAllowlistRef: { value: [host] },
        config: {
          tools: { web: { fetch, search: { enabled: false } } },
        },
      };
      const t = createTools(opts).find((x) => x.name === "web_fetch");
      assert.ok(t);
      assert.ok(![...tools.values()].includes(t));
      tools.set(id, t);
    }
    return tools.get(id);
  }
  const out = [];
  for (const [i, { arm, mode }] of matrix.entries()) {
    const url = base + pathFor(i);
    let tag, previous;
    for (const p of [0, 1, 2]) {
      if (
        (arm === "restart"
          ? Math.min(p, 1)
          : arm === "restart_every"
            ? p
            : 0) !== batch
      )
        continue;
      fs.writeFileSync(cursor, JSON.stringify([i, p]));
      const start = Date.now();
      if (arm === "conditional") {
        const r = await fetch(url, {
          headers: tag ? { "If-None-Match": tag } : {},
        });
        assert.ok([200, 304].includes(r.status));
        if (r.status === 200) {
          const html = await r.text();
          previous = Object.keys(pages).find((k) => pages[k].html === html);
          assert.ok(previous);
        }
        tag =
          matrix[i].header === "no-store" ? undefined : r.headers.get("etag");
        out.push([
          i,
          p,
          previous,
          null,
          null,
          null,
          start,
          Date.now(),
          null,
          null,
        ]);
        continue;
      }
      const extractMode =
        arm === "mode" && p ? (mode === "text" ? "markdown" : "text") : mode;
      const maxChars =
        arm === "clamped"
          ? p
            ? 30000
            : 20000
          : arm === "limit" && p
            ? 8192
            : 4096;
      const { details: d, content } = await tool(arm, p).execute(
        "read-" + i + "-" + p,
        { url, extractMode, maxChars },
      );
      const visible = JSON.parse(content[0].text);
      for (const x of [d, visible]) {
        assert.equal(x.status, 200);
        assert.equal(x.url, url);
        assert.equal(x.finalUrl, url);
        assert.equal(x.extractMode, extractMode);
        assert.equal(x.truncated, false);
        assert.ok(x.externalContent?.untrusted && x.externalContent?.wrapped);
        assert.equal(x.text, d.text);
      }
      assert.equal(d.extractor, "readability");
      assert.ok(!("fetchedAt" in visible));
      const text = d.text.match(/\n---\n([\s\S]*)\n<<</)?.[1];
      const label = Object.keys(pages).find((k) => pages[k].text === text);
      assert.ok(label, text);
      out.push([
        i,
        p,
        label,
        d.cached ?? false,
        visible.cached ?? false,
        Date.parse(d.fetchedAt),
        start,
        Date.now(),
        extractMode,
        maxChars,
      ]);
    }
  }
  return { pid: process.pid, out };
}
async function run() {
  assert.equal(process.env.HOME, "/tmp/home");
  assert.equal(process.env.OPENCLAW_STATE_DIR, "/tmp/state");
  assert.equal(process.env.OPENCLAW_CONFIG_PATH, "/tmp/config.json");
  assert.equal(process.cwd(), "/tmp/workspace");
  assert.equal(__filename, "/lab/worker.cjs");
  if (process.argv[2]) return read(+process.argv[2], process.argv[3]);
  const gets = [];
  const server = createServer((req, res) => {
    const [i, p] = JSON.parse(fs.readFileSync(cursor));
    assert.equal(req.method, "GET");
    assert.equal(req.url, pathFor(i));
    const { header, served } = matrix[i];
    const tag = '"' + served[p] + '"';
    const validator = req.headers["if-none-match"] ?? null;
    const status = validator === tag ? 304 : 200;
    const body = status === 200 ? pages[served[p]].html : "";
    gets.push([i, p, served[p], status, validator, Buffer.byteLength(body)]);
    res
      .writeHead(status, {
        "Content-Type": "text/html; charset=utf-8",
        "Cache-Control": header,
        ETag: tag,
      })
      .end(body);
  });
  await new Promise((r) => server.listen(0, host, r));
  const workers = [];
  try {
    const base = "http://" + host + ":" + server.address().port;
    for (const batch of [0, 1, 2]) {
      const { stdout } = await exec(
        "/lab/node",
        [__filename, String(batch), base],
        { timeout: 65000, maxBuffer: 2000000 },
      );
      workers.push(JSON.parse(stdout));
    }
  } finally {
    server.close();
  }
  return { node: process.versions.node, workers, gets };
}
run()
  .then((x) => process.stdout.write(JSON.stringify(x)))
  .catch((e) => {
    console.error(e);
    process.exitCode = 1;
  });
