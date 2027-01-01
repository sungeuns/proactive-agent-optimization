"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const { createServer } = require("node:http");
const { createHash } = require("node:crypto");
const sha = (x) => createHash("sha256").update(x).digest("hex");
const host = "127.0.0.1";
async function run() {
  assert.equal(__filename, "/lab/worker.cjs");
  assert.equal(process.env.HOME, "/tmp/home");
  assert.equal(process.env.OPENCLAW_STATE_DIR, "/tmp/state");
  assert.equal(process.cwd(), "/tmp/workspace");
  const { createWebFetchTool } =
    await import("/lab/openclaw/dist/web-fetch-DC0cy78N.mjs");
  const { n: createReadTool } =
    await import("/lab/openclaw/dist/tools-Bm8a3Kze.mjs");
  const read = createReadTool("/tmp/workspace");
  const query = createWebFetchTool({
    config: {
      tools: { web: { fetch: { ssrfPolicy: { allowedHostnames: [host] } } } },
    },
    hostnameAllowlistRef: { value: [host] },
  });
  const pages = JSON.parse(
    fs.readFileSync("/tmp/workspace/skills/offerwatch/inputs.json"),
  );
  let current;
  const server = createServer((req, res) => {
    assert.equal(req.method, "GET");
    assert.equal(req.url, current.path);
    current.gets++;
    res
      .writeHead(200, {
        "Content-Type": "text/html; charset=utf-8",
        "Cache-Control": "no-store",
      })
      .end(current.html);
  });
  await new Promise((r) => server.listen(0, host, r));
  const base = "http://" + host + ":" + server.address().port;
  const rows = [];
  try {
    for (const [i, html] of pages.entries()) {
      const file = "/tmp/workspace/p" + i + ".html";
      fs.writeFileSync(file, html);
      const { details: raw, content: shown } = await read.execute("r" + i, {
        path: file,
      });
      assert.equal(raw.kind, "text");
      assert.equal(raw.content, html);
      assert.ok(shown[0].text.includes(html));
      const row = {
        source: sha(html),
        bytes: Buffer.byteLength(html),
        fileLength: shown[0].text.length,
      };
      for (const mode of ["default", "text"]) {
        current = { html, gets: 0, path: "/" + mode + "/" + i };
        const url = base + current.path;
        const { details: d, content } = await query.execute(
          "f" + mode + i,
          mode === "default" ? { url } : { url, extractMode: mode },
        );
        assert.ok(
          current.gets === 1 &&
            !d.cached &&
            d.status === 200 &&
            d.url === url &&
            d.finalUrl === url &&
            !d.truncated,
        );
        assert.equal(d.extractMode, mode === "default" ? "markdown" : "text");
        assert.equal(JSON.parse(content[0].text).text, d.text);
        assert.ok(d.externalContent?.untrusted && d.externalContent?.wrapped);
        row[mode] = {
          extractor: d.extractor,
          chars: d.length,
          text: d.text.match(/\n---\n([\s\S]*?)\n<<</)[1],
        };
      }
      rows.push(row);
    }
    return { rows, node: process.versions.node };
  } finally {
    server.closeAllConnections();
    server.close();
  }
}
run()
  .then((v) => process.stdout.write(JSON.stringify(v)))
  .catch((e) => {
    console.error(e);
    process.exitCode = 1;
  });
