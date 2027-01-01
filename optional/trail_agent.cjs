"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const { createServer } = require("node:http");
const host = "127.0.0.1";
const unwrap = (text) => text.match(/\n---\n([\s\S]*?)\n<<</)?.[1];

async function recover(read, spill) {
  assert.ok(spill.path.startsWith("/tmp/") && !spill.truncated);
  const chunks = [],
    lengths = [];
  let cursor = {};
  for (let i = 0; i < 8; i++) {
    const result = await read.execute("recover-" + i, {
      path: spill.path,
      ...cursor,
    });
    const d = result.details;
    assert.ok(["truncated", "text"].includes(d.kind));
    chunks.push(d.content);
    lengths.push(d.content.length);
    if (d.kind === "text") break;
    const c = d.continuation;
    cursor = {
      offset: c.offset,
      ...(c.kind === "cursor" ? { cursor: c.cursor } : {}),
    };
    if (c.kind !== "cursor") chunks.push("\n");
  }
  const joined = chunks.join("");
  const text = unwrap(joined);
  assert.equal(text?.length, spill.chars);
  return { text, lengths };
}

async function run() {
  assert.equal(__filename, "/lab/worker.cjs");
  assert.equal(process.env.HOME, "/tmp/home");
  assert.equal(process.env.OPENCLAW_STATE_DIR, "/tmp/state");
  assert.equal(process.env.OPENCLAW_CONFIG_PATH, "/tmp/config.json");
  assert.equal(process.cwd(), "/tmp/workspace");
  const { createWebFetchTool } =
    await import("/lab/openclaw/dist/web-fetch-DC0cy78N.mjs");
  const { n: createReadTool } =
    await import("/lab/openclaw/dist/tools-Bm8a3Kze.mjs");
  const read = createReadTool("/tmp/workspace");
  function tool(cold) {
    const fetch = {
      ...(cold ? { cacheTtlMinutes: 0 } : {}),
      ssrfPolicy: { allowedHostnames: [host] },
    };
    return createWebFetchTool({
      config: { tools: { web: { fetch } } },
      hostnameAllowlistRef: { value: [host] },
      spillOwner: { agentId: "main", sessionId: "synthetic-trail" },
    });
  }
  const fresh = tool(true),
    cached = tool(false);
  const { pages, modes, limits } = JSON.parse(
    fs.readFileSync("/tmp/workspace/skills/offerwatch/inputs.json"),
  );
  let current;
  const server = createServer((req, res) => {
    assert.equal(req.method, "GET");
    assert.equal(req.url, current.path);
    current.hits++;
    res
      .writeHead(200, {
        "Content-Type": current.media + "; charset=utf-8",
        "Cache-Control": "no-store",
      })
      .end(current.body);
  });
  await new Promise((r) => server.listen(0, host, r));
  const base = "http://" + host + ":" + server.address().port;
  const out = [];
  try {
    for (const [i, { path, media, body, warm }] of pages.entries())
      for (const mode of modes)
        for (const limit of limits) {
          const reader = warm ? cached : fresh;
          if (warm) {
            current = { path, hits: 0, body: warm, media };
            const prep = await cached.execute("prime" + out.length, {
              url: base + path,
              extractMode: mode,
              maxChars: limit,
            });
            assert.ok(current.hits === 1 && !prep.details.cached);
          }
          current = { path, hits: 0, body, media };
          const { details: d, content } = await reader.execute(
            "board" + out.length,
            {
              url: base + path,
              extractMode: mode,
              ...(limit ? { maxChars: limit } : {}),
            },
          );
          const m = JSON.parse(content[0].text);
          assert.ok(
            current.hits === (warm ? 0 : 1) &&
              d.status === 200 &&
              Boolean(d.cached) === Boolean(warm) &&
              d.url === base + path &&
              d.finalUrl === base + path &&
              d.extractMode === mode &&
              d.externalContent?.untrusted &&
              d.externalContent?.wrapped,
          );
          assert.equal(m.text, d.text);
          assert.equal(m.truncated, d.truncated);
          const text = unwrap(d.text);
          assert.ok(text);
          let saved = null,
            reads = [];
          if (d.truncated) {
            assert.ok(d.spill && m.spill?.path === d.spill.path);
            const recovered = await recover(read, d.spill);
            assert.ok(recovered.text.startsWith(text));
            saved = recovered.text;
            reads = recovered.lengths;
          }
          out.push({
            i,
            mode,
            limit,
            gets: current.hits,
            bytes: current.hits * Buffer.byteLength(body),
            length: d.length,
            extractor: d.extractor,
            truncated: d.truncated,
            text,
            saved,
            reads,
          });
          current = undefined;
        }
    return { node: process.versions.node, out };
  } finally {
    server.close();
  }
}
run()
  .then((x) => process.stdout.write(JSON.stringify(x)))
  .catch((e) => {
    console.error(e);
    process.exitCode = 1;
  });
