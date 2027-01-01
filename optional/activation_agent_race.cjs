"use strict";
// Additional trial. Stage the two GETs by server-side barriers, never a guessed delay.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const { createServer } = require("node:http");
const host = "127.0.0.1";
const { pages, races } = JSON.parse(
  fs.readFileSync("/tmp/workspace/skills/offerwatch/inputs.json"),
);

async function run() {
  assert.equal(process.env.HOME, "/tmp/home");
  assert.equal(process.env.OPENCLAW_STATE_DIR, "/tmp/state");
  assert.equal(process.env.OPENCLAW_CONFIG_PATH, "/tmp/config.json");
  assert.equal(process.cwd(), "/tmp/workspace");
  assert.equal(__filename, "/lab/worker.cjs");
  const { t: createTools } =
    await import("/lab/openclaw/dist/openclaw-tools-VKDYbUZJ.mjs");
  function make(off) {
    const fetch = {
      ssrfPolicy: { allowedHostnames: [host] },
      ...(off ? { cacheTtlMinutes: 0 } : {}),
    };
    return createTools({
      config: { tools: { web: { fetch, search: { enabled: false } } } },
      agentSessionKey: "agent:main:main",
      spillOwner: { agentId: "main", sessionId: "lab-0" },
      messageChannel: "webchat",
      webFetchHostnameAllowlistRef: { value: [host] },
      disableMessageTool: true,
      disablePluginTools: true,
      workspaceDir: "/tmp/workspace",
    }).find((x) => x.name === "web_fetch");
  }
  const normal = make(false);
  const off = make(true);
  let current;
  const server = createServer(async (req, res) => {
    const c = current;
    assert.equal(req.method, "GET");
    assert.equal(req.url, c.path);
    const n = c.gets.length;
    const state = n === 0 ? c.first : c.latest;
    c.gets.push(state);
    if (n === 0) {
      c.ready.resolve();
      await c.release.promise;
    }
    res
      .writeHead(200, {
        "Content-Type": "text/html; charset=utf-8",
        "Cache-Control": c.header,
      })
      .end(pages[state].html);
  });
  await new Promise((r) => server.listen(0, host, r));
  const out = [];
  try {
    for (const [i, r] of races.entries()) {
      current = {
        ...r,
        ready: Promise.withResolvers(),
        release: Promise.withResolvers(),
        gets: [],
        path: "/notice/" + i,
      };
      const url = "http://" + host + ":" + server.address().port + current.path;
      async function read(n) {
        const start = Date.now();
        const { details: d, content } = await (
          n === 3 || r.off ? off : normal
        ).execute("overlap-" + i + "-" + n, {
          url,
          extractMode: r.mode,
          maxChars: 4096,
        });
        const model = JSON.parse(content[0].text);
        assert.ok(
          d.status === 200 &&
            d.url === url &&
            d.finalUrl === url &&
            d.extractor === "readability" &&
            d.extractMode === r.mode &&
            !d.truncated,
        );
        assert.equal(d.text, model.text);
        assert.equal(d.cached, model.cached);
        assert.ok(!("fetchedAt" in model));
        const text = d.text.match(/\n---\n([\s\S]*)\n<<</)?.[1];
        const state = Object.keys(pages).find((k) => pages[k].text === text);
        assert.ok(state);
        return [
          state,
          d.cached ?? false,
          Date.parse(d.fetchedAt),
          start,
          Date.now(),
        ];
      }
      const earlier = read(0);
      await Promise.race([current.ready.promise, earlier]);
      const newer = await read(1);
      // Keep host timestamps distinct; ordering itself is set by the barrier.
      await new Promise((r) => setTimeout(r, 8));
      current.release.resolve();
      const older = await earlier;
      const again = await read(2);
      const fresh = await read(3);
      out.push({ gets: current.gets, issued: [older, newer, again, fresh] });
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
