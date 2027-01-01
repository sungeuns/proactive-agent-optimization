"use strict";
// Disposable isolated worker. No external URI is accepted or followed.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const { createServer } = require("node:http");
const host = "127.0.0.1";
async function run() {
  assert.equal(__filename, "/lab/worker.cjs");
  assert.equal(process.cwd(), "/tmp/workspace");
  assert.equal(process.env.HOME, "/tmp/home");
  assert.equal(process.env.OPENCLAW_CONFIG_PATH, "/tmp/config.json");
  const { pages, limits, modes } = JSON.parse(
    fs.readFileSync("/tmp/workspace/skills/offerwatch/pages.json", "utf8"),
  );
  const { createWebFetchTool } =
    await import("/lab/openclaw/dist/web-fetch-DC0cy78N.mjs");
  const tool = createWebFetchTool({
    config: {
      tools: {
        web: {
          fetch: {
            cacheTtlMinutes: 0,
            ssrfPolicy: { allowedHostnames: [host] },
          },
        },
      },
    },
    hostnameAllowlistRef: { value: [host] },
  });
  let current;
  const server = createServer((req, res) => {
    if (req.method !== "GET" || req.url !== current?.path)
      return res.writeHead(404).end();
    current.count++;
    res
      .writeHead(200, {
        "Content-Type": "text/html; charset=utf-8",
        "Cache-Control": "no-store",
      })
      .end(current.body);
  });
  await new Promise((ok, fail) =>
    server.once("error", fail).listen(0, host, ok),
  );
  const reads = [];
  try {
    const base = "http://" + host + ":" + server.address().port;
    for (const [i, body] of pages.entries())
      for (const mode of modes)
        for (const limit of limits) {
          current = { path: "/product/" + i, count: 0, body };
          const { details: d } = await tool.execute("product" + i, {
            url: base + current.path,
            extractMode: mode,
            maxChars: limit,
          });
          assert.equal(d.status, 200);
          assert.equal(current.count, 1);
          assert.equal(d.extractMode, mode);
          assert.equal(typeof d.truncated, "boolean");
          assert.notEqual(d.cached, true);
          assert.ok(d.externalContent?.untrusted && d.externalContent?.wrapped);
          assert.ok(d.length > 0 && d.length <= limit);
          const match = d.text.match(/\n---\n([\s\S]*)\n<<</);
          assert.ok(match);
          reads.push({
            i,
            mode,
            limit,
            extractor: d.extractor,
            length: d.length,
            truncated: d.truncated,
            count: current.count,
            text: match[1],
          });
          current = undefined;
        }
  } finally {
    server.close();
  }
  return { node: process.versions.node, reads };
}
run()
  .then((v) => process.stdout.write(JSON.stringify(v)))
  .catch((e) => {
    console.error(e);
    process.exitCode = 1;
  });
