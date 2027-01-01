"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const { createHash } = require("node:crypto");
const { createServer } = require("node:http");
const HOST = "127.0.0.1";
const sha = (data) => createHash("sha256").update(data).digest("hex");
const unwrap = (text) => text.match(/\n---\n([\s\S]*?)\n<<</)?.[1];

async function run() {
  assert.equal(__filename, "/lab/worker.cjs");
  assert.equal(process.execPath, "/lab/node");
  assert.equal(process.env.HOME, "/tmp/home");
  assert.equal(process.env.OPENCLAW_STATE_DIR, "/tmp/state");
  assert.equal(process.env.OPENCLAW_CONFIG_PATH, "/tmp/config.json");
  assert.equal(process.cwd(), "/tmp/workspace");
  const { createWebFetchTool } =
    await import("/lab/openclaw/dist/web-fetch-DC0cy78N.mjs");
  const { n: createReadTool } =
    await import("/lab/openclaw/dist/tools-Bm8a3Kze.mjs");
  const read = createReadTool("/tmp/workspace");
  const client = (live) =>
    createWebFetchTool({
      config: {
        tools: {
          web: {
            fetch: {
              ssrfPolicy: { allowedHostnames: [HOST] },
              ...(live ? { cacheTtlMinutes: 0 } : {}),
            },
          },
        },
      },
      hostnameAllowlistRef: { value: [HOST] },
      spillOwner: { agentId: "main", sessionId: "plan-test" },
    });
  const normal = client(false),
    direct = client(true);
  const pages = JSON.parse(
    fs.readFileSync("/tmp/workspace/skills/offerwatch/inputs.json"),
  );
  let current;
  const server = createServer((req, res) => {
    assert.equal(req.method, "GET");
    assert.equal(req.url, current.path);
    assert.equal(req.headers.cookie, undefined);
    current.hits++;
    res
      .writeHead(200, {
        "Content-Type": current.media + "; charset=utf-8",
        "Cache-Control": "no-store",
      })
      .end(current.body);
  });
  await new Promise((resolve, reject) =>
    server.once("error", reject).listen(0, HOST, resolve),
  );
  const base = "http://" + HOST + ":" + server.address().port;
  const texts = {},
    out = [];
  function record(s) {
    assert.ok(s && typeof s === "string");
    const key = sha(s);
    texts[key] = s;
    return key;
  }
  try {
    for (const [i, { path, media, body, mode, cap, live }] of pages.entries()) {
      assert.ok(/^\/[a-z0-9\/_-]+(\?at=\d+)?$/.test(path));
      assert.ok(["application/json", "text/html"].includes(media));
      assert.ok(Buffer.byteLength(body) < 65536);
      current = { path, media, body, hits: 0 };
      const start = Date.now();
      const { details: d, content } = await (live ? direct : normal).execute(
        "case-" + i,
        { url: base + path, extractMode: mode, maxChars: cap },
      );
      const msg = JSON.parse(content[0].text);
      assert.equal(d.status, 200);
      assert.equal(d.url, base + path);
      assert.equal(d.finalUrl, d.url);
      assert.ok(d.externalContent?.untrusted && d.externalContent?.wrapped);
      assert.equal(d.extractMode, mode);
      assert.equal(msg.text, d.text);
      assert.equal(msg.truncated, d.truncated);
      const text = unwrap(d.text);
      const item = {
        i,
        start,
        path,
        served: sha(body),
        gets: current.hits,
        cached: !!d.cached,
        extractor: d.extractor,
        bytes: Buffer.byteLength(body) * current.hits,
        text: record(text),
        length: text.length,
        truncated: !!d.truncated,
        saved: null,
        reads: 0,
      };
      if (d.truncated) {
        const spill = d.spill;
        assert.ok(
          spill &&
            !spill.truncated &&
            spill.path.startsWith("/tmp/") &&
            msg.spill?.path === spill.path,
        );
        const res = await read.execute("read-" + i, { path: spill.path });
        assert.equal(res.details.kind, "text");
        const saved = unwrap(res.details.content);
        assert.ok(saved?.startsWith(text) && saved.length === spill.chars);
        item.reads = 1;
        item.saved = record(saved);
      }
      item.end = Date.now();
      out.push(item);
      current = undefined;
    }
  } finally {
    server.closeAllConnections();
    server.close();
  }
  return {
    module: sha(fs.readFileSync("/lab/openclaw/dist/web-fetch-Be4KeoHy.mjs")),
    node: process.versions.node,
    texts,
    out,
  };
}
run()
  .then((x) => process.stdout.write(JSON.stringify(x)))
  .catch((err) => {
    console.error(err);
    process.exitCode = 1;
  });
