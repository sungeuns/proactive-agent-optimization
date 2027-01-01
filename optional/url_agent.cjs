"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const { createServer } = require("node:http");
const host = "127.0.0.1";
const unwrap = (text) => text.match(/\n---\n([\s\S]*?)\n<<</)?.[1];

async function recover(read, spill, expected) {
  assert.ok(
    spill.path.startsWith("/tmp/") &&
      !spill.truncated &&
      spill.chars === expected.length,
  );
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
  if (text !== expected)
    throw new Error(
      JSON.stringify({
        lengths,
        expected: expected.length,
        found: text?.length,
        first: joined.slice(0, 160),
        last: joined.slice(-160),
      }),
    );
  return lengths;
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
  const fetch = {
    cacheTtlMinutes: 0,
    ssrfPolicy: { allowedHostnames: [host] },
  };
  const reader = createWebFetchTool({
    config: { tools: { web: { fetch } } },
    hostnameAllowlistRef: { value: [host] },
    spillOwner: { agentId: "main", sessionId: "synthetic-catalog" },
  });
  const { pages, calls, routes } = JSON.parse(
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
    for (const [i, [name, start, n, maxChars, kind]] of calls.entries()) {
      const plain = kind === "plain",
        rows = pages[name].slice(start, start + n);
      const body = JSON.stringify(rows)
        .replaceAll("/", "\\/")
        .replaceAll("₩", "\\u20a9");
      const expected = plain ? body : JSON.stringify(rows, null, 2);
      current = {
        path: routes[name] ?? "/group/" + i,
        hits: 0,
        body,
        media: plain ? "text/plain" : "application/json",
      };
      const extractMode = kind === "markdown" ? "markdown" : "text";
      const { details: d, content } = await reader.execute("trial" + i, {
        extractMode,
        maxChars,
        url: base + current.path,
      });
      const m = JSON.parse(content[0].text);
      assert.ok(
        current.hits === 1 &&
          d.status === 200 &&
          !d.cached &&
          d.extractMode === extractMode,
      );
      assert.ok(
        d.extractor === (plain ? "raw" : "json") &&
          d.externalContent?.untrusted &&
          d.externalContent?.wrapped,
      );
      assert.equal(m.text, d.text);
      assert.equal(m.truncated, d.truncated);
      const text = unwrap(d.text);
      assert.ok(
        typeof text === "string" && expected.startsWith(text),
        JSON.stringify({ i, t: text?.slice(-80), e: expected.slice(0, 65) }),
      );
      let pagesRead = [];
      if (d.truncated) {
        assert.ok(d.spill && m.spill?.path === d.spill.path);
        if (rows.length === 100)
          pagesRead = await recover(read, d.spill, expected);
      } else {
        assert.equal(text.length, expected.length);
        assert.deepEqual(JSON.parse(text), rows);
      }
      out.push([text.length, d.length, d.truncated, ...pagesRead]);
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
