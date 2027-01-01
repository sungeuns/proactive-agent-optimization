"use strict";
// This worker can reach only its own temporary loopback origin.
const assert = require("node:assert/strict");
const { createServer } = require("node:http");
const { createInterface } = require("node:readline");
const host = "127.0.0.1";
const log = (x) => process.stdout.write(JSON.stringify(x) + "\n");
async function main() {
  assert.equal(__filename, "/lab/worker.cjs");
  assert.equal(process.env.HOME, "/tmp/home");
  assert.equal(process.env.OPENCLAW_STATE_DIR, "/tmp/state");
  assert.equal(process.env.OPENCLAW_CONFIG_PATH, "/tmp/config.json");
  assert.equal(process.cwd(), "/tmp/workspace");
  const { createWebFetchTool } =
    await import("/lab/openclaw/dist/web-fetch-DC0cy78N.mjs");
  const fetch = createWebFetchTool({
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
    spillOwner: { agentId: "main", sessionId: "synthetic-lead" },
  });
  const pages = new Map();
  const server = createServer((req, res) => {
    const entry = pages.get(req.url);
    assert(entry && req.method === "GET" && !entry.at);
    entry.at = Date.now();
    const valid = entry.at >= entry.start && entry.at < entry.end;
    const body = valid ? entry.body : "Closed";
    entry.bytes = Buffer.byteLength(body);
    res
      .writeHead(200, {
        "Content-Type": entry.type + "; charset=utf-8",
        "Cache-Control": "no-store",
      })
      .end(body);
  });
  await new Promise((resolve) => server.listen(0, host, resolve));
  const base = "http://" + host + ":" + server.address().port;
  let count = 0;
  async function read(entry) {
    const path = "/test/" + ++count;
    pages.set(path, entry);
    const before = Date.now(),
      url = base + path;
    const { details: d, content } = await fetch.execute("read" + count, {
      url,
      extractMode: "text",
      ...(entry.limit ? { maxChars: entry.limit } : {}),
    });
    const after = Date.now();
    const visible = JSON.parse(content[0].text);
    assert(
      d.url === url &&
        d.finalUrl === url &&
        d.status === 200 &&
        !d.cached &&
        entry.at,
    );
    assert(
      d.externalContent?.untrusted &&
        d.externalContent?.wrapped &&
        visible.text === d.text &&
        d.extractMode === "text",
    );
    const text = d.text.match(/\n---\n([\s\S]*?)\n<<</)?.[1];
    assert(text);
    pages.delete(path);
    return {
      before,
      at: entry.at,
      after,
      bytes: entry.bytes,
      cut: d.truncated,
      chars: d.length,
      text,
    };
  }
  try {
    await read({
      type: "text/plain",
      start: 0,
      end: Date.now() + 30000,
      body: "OpenClaw ready",
    });
    log({ node: process.versions.node });
    for await (const line of createInterface({ input: process.stdin })) {
      const data = JSON.parse(line);
      log(await Promise.all(data.map(read)));
    }
  } finally {
    server.close();
  }
}
main().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
