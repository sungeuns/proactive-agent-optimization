"use strict";
// Only synthetic board bytes and aggregate evidence cross the sandbox boundary.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const { createHash } = require("node:crypto");
const { createServer } = require("node:http");
const sha = (text) => createHash("sha256").update(text).digest("hex");
const host = "127.0.0.1";
async function run() {
  assert.equal(__filename, "/lab/worker.cjs");
  assert.equal(process.env.HOME, "/tmp/home");
  assert.equal(process.env.OPENCLAW_STATE_DIR, "/tmp/state");
  assert.equal(process.env.OPENCLAW_CONFIG_PATH, "/tmp/config.json");
  assert.equal(process.cwd(), "/tmp/workspace");
  const { steps, arms } = JSON.parse(
    fs.readFileSync("/tmp/workspace/skills/offerwatch/inputs.json"),
  );
  const { createWebFetchTool } =
    await import("/lab/openclaw/dist/web-fetch-DC0cy78N.mjs");
  function reader(off) {
    const fetch = {
      ssrfPolicy: { allowedHostnames: [host] },
      ...(off ? { cacheTtlMinutes: 0 } : {}),
    };
    return createWebFetchTool({
      config: { tools: { web: { fetch } } },
      hostnameAllowlistRef: { value: [host] },
    });
  }
  const readers = { on: reader(false), off: reader(true) };
  let serving;
  const server = createServer((req, res) => {
    assert.equal(req.method, "GET");
    assert.equal(req.url, serving.path);
    serving.gets++;
    res
      .writeHead(200, {
        "Cache-Control": "no-store",
        "Content-Type": serving.type + "; charset=utf-8",
      })
      .end(serving.body);
  });
  await new Promise((r) => server.listen(0, host, r));
  const base = "http://" + host + ":" + server.address().port;
  let call = 0;
  const trace = {};
  try {
    for (const [lane, arm] of Object.entries(arms)) {
      const log = (trace[lane] = []);
      let kept;
      for (const [i, step] of steps.entries()) {
        const turn = [];
        log.push(turn);
        async function read(kind, mode, path, body) {
          const type = kind === "tag" ? "application/json" : "text/html";
          const target = "/" + lane + "/" + path;
          serving = { gets: 0, path: target, body, type };
          const { details: d, content } = await readers[
            mode === "off" ? "off" : "on"
          ].execute("pulse" + ++call, {
            url: base + target,
            extractMode: "text",
            maxChars: 4096,
          });
          const output = JSON.parse(content[0].text);
          assert.ok(
            d.status === 200 &&
              d.url === base + target &&
              d.finalUrl === d.url &&
              !d.truncated &&
              d.externalContent?.untrusted &&
              d.externalContent?.wrapped &&
              d.text === output.text,
          );
          assert.equal(serving.gets, d.cached === true ? 0 : 1);
          const text = d.text.match(/\n---\n([\s\S]*?)\n<<</)?.[1];
          assert.ok(text);
          turn.push([
            kind,
            serving.gets,
            Boolean(d.cached),
            serving.gets * Buffer.byteLength(body),
            text.length,
            d.length,
            sha(text),
          ]);
          return text;
        }
        let signal;
        if (arm.tag) {
          const announced = arm.lag ? steps[Math.max(0, i - 1)] : step;
          const path = "pulse.json" + (arm.tag === "bust" ? "?poll=" + i : "");
          const text = await read(
            "tag",
            arm.tag,
            path,
            announced[arm.partial ? "partial" : "signal"],
          );
          signal = JSON.parse(text);
          assert.match(signal.tag, /^[0-9a-f]{32}$/);
          assert.ok(Number.isSafeInteger(signal.at));
        }
        if (arm.stride && i % arm.stride) continue;
        // Compare reusing unchanged rows with refreshing on the publisher's
        // clock or on the 15-second consumer limit.
        if (
          !signal ||
          signal.tag !== kept?.tag ||
          (arm.timestamp && signal.at !== kept.read) ||
          (arm.refresh && step.now - kept.read > 15)
        ) {
          const suffix =
            arm.body === "version"
              ? "?v=" + signal.tag + (arm.timestamp ? "-" + signal.at : "")
              : arm.body === "bust"
                ? "?poll=" + i
                : "";
          const page = arm.lag ? steps[Math.max(0, i - 1)] : step;
          const text = await read(
            "board",
            arm.body,
            "board.html" + suffix,
            arm.hidden ? page.hidden : page.html,
          );
          const lines = text.split("\n");
          const stamp = lines[0].match(/확인 (\d+)$/);
          assert.ok(stamp);
          const rows = lines.slice(2).map((line) => {
            const [id, sku, unit, ship, end] = line.split("\t");
            return arm.partial
              ? [+id, sku, +unit, +end]
              : [+id, sku, +unit, +ship, +end];
          });
          const tag = sha(JSON.stringify(rows)).slice(0, 32);
          kept = { tag, read: Number(stamp[1]) };
        }
      }
    }
    return { node: process.versions.node, trace };
  } finally {
    server.closeAllConnections();
    server.close();
  }
}
run()
  .then((result) => process.stdout.write(JSON.stringify(result)))
  .catch((e) => {
    console.error(e);
    process.exitCode = 1;
  });
