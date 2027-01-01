"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const { createServer } = require("node:http");
const host = "127.0.0.1";
const unwrap = (s) => s.match(/\n---\n([\s\S]*?)\n<<</)?.[1];

async function run() {
  assert.equal(__filename, "/lab/worker.cjs");
  assert.equal(process.env.HOME, "/tmp/home");
  assert.equal(process.env.OPENCLAW_STATE_DIR, "/tmp/state");
  assert.equal(process.env.OPENCLAW_CONFIG_PATH, "/tmp/config.json");
  assert.equal(process.cwd(), "/tmp/workspace");
  const { pages, modes, limits } = JSON.parse(
    fs.readFileSync("/tmp/workspace/skills/offerwatch/inputs.json"),
  );
  const { createWebFetchTool } =
    await import("/lab/openclaw/dist/web-fetch-DC0cy78N.mjs");
  const { n: createReadTool } =
    await import("/lab/openclaw/dist/tools-Bm8a3Kze.mjs");
  const read = createReadTool("/tmp/workspace");
  const fetch = {
    cacheTtlMinutes: 0,
    ssrfPolicy: { allowedHostnames: [host] },
  };
  const tool = createWebFetchTool({
    config: { tools: { web: { fetch } } },
    hostnameAllowlistRef: { value: [host] },
    spillOwner: { agentId: "main", sessionId: "parcel-test" },
  });
  let current;
  const server = createServer((req, res) => {
    assert.equal(req.method, "GET");
    assert.equal(req.url, current.path);
    current.gets++;
    res
      .writeHead(200, {
        "Content-Type": current.media + "; charset=utf-8",
        "Cache-Control": "no-store",
      })
      .end(current.body);
  });
  await new Promise((r) => server.listen(0, host, r));
  const base = "http://" + host + ":" + server.address().port;
  let out = [];
  try {
    for (const [id, [name, layout, view, body]] of pages.entries()) {
      for (const mode of modes)
        for (const limit of limits) {
          current = {
            gets: 0,
            path: view === "check" ? "/verified/desk-71" : "/item/desk-71",
            body,
            media: view === "json" ? "application/json" : "text/html",
          };
          const { details: d, content } = await tool.execute(
            "probe" + out.length,
            { url: base + current.path, extractMode: mode, maxChars: limit },
          );
          assert.equal(current.gets, 1);
          assert.ok(
            d.status === 200 &&
              d.url === base + current.path &&
              d.finalUrl === base + current.path &&
              d.extractMode === mode &&
              !d.cached &&
              d.externalContent?.untrusted &&
              d.externalContent?.wrapped,
          );
          const m = JSON.parse(content[0].text);
          assert.equal(m.text, d.text);
          assert.equal(m.truncated, d.truncated);
          const text = unwrap(m.text);
          assert.ok(text);
          let saved = null;
          if (m.truncated) {
            assert.ok(
              m.spill.path.startsWith("/tmp/") &&
                !m.spill.truncated &&
                d.spill.path === m.spill.path,
            );
            const file = await read.execute("extra" + out.length, {
              path: m.spill.path,
            });
            assert.equal(file.details.kind, "text");
            saved = unwrap(file.details.content);
            assert.ok(
              saved && saved.startsWith(text) && saved.length === m.spill.chars,
            );
          }
          out.push({
            id,
            mode,
            limit,
            gets: current.gets,
            bytes: Buffer.byteLength(body),
            length: d.length,
            extractor: d.extractor,
            truncated: m.truncated,
            text,
            saved,
          });
          current = undefined;
        }
    }
  } finally {
    server.close();
  }
  return { node: process.versions.node, out };
}
run()
  .then((x) => process.stdout.write(JSON.stringify(x)))
  .catch((e) => {
    console.error(e);
    process.exitCode = 1;
  });
