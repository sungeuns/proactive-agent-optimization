// Actual OpenClaw extraction of one supplied HTML document at a time.
// No host URLs, model calls or OpenClaw gateway. Output remains untrusted.
"use strict";
const assert = require("node:assert/strict");
const { once } = require("node:events");
const { createServer } = require("node:http");
const { networkInterfaces } = require("node:os");
const host = "127.0.0.1";
const maxBytes = 800 * 1024;
const maxWire = 6 * maxBytes + 256;

async function* commands(stream) {
  const decoder = new TextDecoder("utf-8", { fatal: true });
  let pending = [],
    size = 0;
  for await (const chunk of stream) {
    let start = 0;
    while (start < chunk.length) {
      const lf = chunk.indexOf(10, start);
      const slice = chunk.subarray(start, lf === -1 ? chunk.length : lf);
      size += slice.length;
      assert(size <= maxWire);
      pending.push(slice);
      if (lf === -1) break;
      const data = JSON.parse(decoder.decode(Buffer.concat(pending, size)));
      assert(data && typeof data === "object" && !Array.isArray(data));
      if (data.stop === true) {
        assert.deepEqual(Object.keys(data), ["stop"]);
        yield data;
        return;
      }
      assert.deepEqual(Object.keys(data).sort(), ["html", "mode"]);
      assert(
        ["text", "markdown"].includes(data.mode) &&
          typeof data.html === "string" &&
          data.html.length > 0 &&
          data.html.isWellFormed() &&
          Buffer.byteLength(data.html) <= maxBytes,
      );
      yield data;
      pending = [];
      size = 0;
      start = lf + 1;
    }
  }
  throw Error("Missing stop");
}

function unwrap(value) {
  const match = value.match(
    /<<<EXTERNAL_UNTRUSTED_CONTENT id="([a-f0-9]{16})">>>\nSource: Web Fetch\n---\n([\s\S]*?)\n<<<END_EXTERNAL_UNTRUSTED_CONTENT id="\1">>>/,
  );
  assert(match);
  return match[2];
}

function extract(result, mode, url, gets) {
  const { details: d, content } = result;
  const m = JSON.parse(content[0].text);
  assert(
    gets === 1 &&
      d.status === 200 &&
      !d.cached &&
      d.url === url &&
      d.finalUrl === url &&
      d.extractMode === mode &&
      d.externalContent?.untrusted &&
      d.externalContent?.wrapped,
  );
  assert(typeof d.extractor === "string" && typeof d.truncated === "boolean");
  assert(m.text === d.text && m.truncated === d.truncated);
  return {
    text: unwrap(m.text),
    extractor: d.extractor,
    truncated: d.truncated,
    gets,
  };
}

async function respond(data) {
  if (!process.stdout.write(JSON.stringify(data) + "\n"))
    await once(process.stdout, "drain");
}

async function run() {
  assert.equal(__filename, "/lab/worker.cjs");
  assert.equal(process.cwd(), "/tmp/workspace");
  assert.equal(process.env.HOME, "/tmp/home");
  assert.equal(process.env.OPENCLAW_STATE_DIR, "/tmp/state");
  assert.equal(process.env.OPENCLAW_CONFIG_PATH, "/tmp/config.json");
  assert.deepEqual(Object.keys(networkInterfaces()), ["lo"]);
  const { version } = require("/lab/openclaw/package.json");
  assert.equal(version, "2026.12.12");
  const { createWebFetchTool } =
    await import("/lab/openclaw/dist/web-fetch-DC0cy78N.mjs");
  const reader = createWebFetchTool({
    config: {
      tools: { web: { fetch: { ssrfPolicy: { allowedHostnames: [host] } } } },
    },
    hostnameAllowlistRef: { value: [host] },
    spillOwner: { agentId: "main", sessionId: "channel" },
  });
  let current = null,
    total = 0;
  const server = createServer((req, res) => {
    if (!current || req.method !== "GET" || req.url !== current.route)
      return res.writeHead(404).end();
    current.gets++;
    total++;
    if (current.gets !== 1) return res.writeHead(409).end();
    res
      .writeHead(200, {
        "Content-Type": "text/html; charset=utf-8",
        "Cache-Control": "no-store",
      })
      .end(current.html);
  });
  server.listen(0, host);
  await once(server, "listening");
  const base = "http://" + host + ":" + server.address().port;
  try {
    await respond({ ready: true, version });
    for await (const item of commands(process.stdin)) {
      if (item.stop) {
        await respond({ stopped: true, gets: total });
        return;
      }
      const route = "/product?sample=" + String(total).padStart(6, "0");
      current = { route, html: item.html, gets: 0 };
      const url = base + route;
      const result = await reader.execute("channel" + total, {
        url,
        extractMode: item.mode,
      });
      const response = extract(result, item.mode, url, current.gets);
      current = null;
      await respond(response);
    }
  } finally {
    server.close();
    server.closeAllConnections();
  }
}

if (require.main === module)
  run().catch(() => {
    process.stderr.write("Isolated OpenClaw extraction failed.\n");
    process.exitCode = 1;
  });
module.exports = { commands, extract, maxBytes };
