"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const { createHash } = require("node:crypto");
const { createServer, get } = require("node:http");
const { fork } = require("node:child_process");
const host = "127.0.0.1";
const sha = (s) => createHash("sha256").update(s).digest("hex");
const dir = "/tmp/workspace/skills/offerwatch/";
const hold = {};
function pages(frames) {
  const Lead = require(dir + "lead.js");
  return frames.map(({ input, table }) => {
    const data = Lead.build(input, Lead.stamp(input.at));
    const { html, json } = Lead.output(data, "id");
    return { html, json, table };
  });
}
async function create() {
  const { createWebFetchTool } =
    await import("/lab/openclaw/dist/web-fetch-DC0cy78N.mjs");
  return (ttl) =>
    createWebFetchTool({
      config: {
        tools: {
          web: {
            fetch: {
              ssrfPolicy: { allowedHostnames: [host] },
              ...(ttl === undefined ? {} : { cacheTtlMinutes: ttl }),
            },
          },
        },
      },
      hostnameAllowlistRef: { value: [host] },
    });
}
async function fetchOne(tool, url, now) {
  const saved = Date.now;
  Date.now = () => now * 1000;
  try {
    const { details: d, content } = await tool.execute("sample-" + now, {
      url,
    });
    assert.ok(
      d.status === 200 &&
        d.extractMode === "markdown" &&
        d.url === url &&
        d.finalUrl === url &&
        !d.truncated &&
        d.externalContent?.untrusted &&
        d.externalContent?.wrapped,
    );
    assert.equal(JSON.parse(content[0].text).text, d.text);
    const text = d.text.match(/\n---\n([\s\S]*?)\n<<</)?.[1];
    assert.ok(text);
    return [!!d.cached, d.extractor, d.length, sha(text)];
  } finally {
    Date.now = saved;
  }
}
function fresh(url, at) {
  return new Promise((resolve, reject) => {
    const sub = fork(__filename, [url, String(at)], {
      stdio: ["ignore", "ignore", "inherit", "ipc"],
    });
    let seen;
    sub.on("message", (msg) => (seen = msg));
    sub.on("error", reject);
    sub.on("exit", (code) =>
      code === 0 && seen ? resolve(seen) : reject(Error("Restart failed")),
    );
  });
}
function conditional(url, key) {
  return new Promise((resolve, reject) => {
    const prev = hold[key];
    const req = get(
      url,
      { headers: prev ? { "If-None-Match": prev.tag } : {} },
      (res) => {
        let body = "";
        res
          .setEncoding("utf8")
          .on("data", (s) => (body += s))
          .on("end", () => {
            const tag = res.headers.etag;
            if (res.statusCode === 304) {
              assert.equal(tag, prev.tag);
              assert.equal(body, "");
              body = prev.body;
            } else {
              assert.equal(res.statusCode, 200);
              assert.equal(tag, '"' + sha(body) + '"');
              hold[key] = { tag, body };
            }
            resolve([false, "http", 0, sha(body)]);
          });
      },
    );
    req.on("error", reject);
  });
}
async function run() {
  assert.equal(__filename, "/lab/worker.cjs");
  assert.equal(process.env.HOME, "/tmp/home");
  assert.equal(process.env.OPENCLAW_STATE_DIR, "/tmp/state");
  assert.equal(process.cwd(), "/tmp/workspace");
  const createReader = await create();
  if (process.argv.length === 4) {
    process.send(
      await fetchOne(createReader(), process.argv[2], Number(process.argv[3])),
    );
    process.disconnect();
    return;
  }
  const { frames, arms, start } = JSON.parse(
    fs.readFileSync(dir + "inputs.json"),
  );
  const exports = pages(frames);
  let current;
  const server = createServer((req, res) => {
    assert.equal(req.method, "GET");
    assert.equal(req.url, current.path);
    const tag = '"' + sha(current.body) + '"';
    const check = req.headers["if-none-match"];
    const status = tag === check ? 304 : 200;
    assert.ok(!current.status);
    current.status = status;
    current.conditional = !!check;
    const headers = {
      "Content-Type": current.type + "; charset=utf-8",
      ETag: tag,
    };
    if (current.policy) headers["Cache-Control"] = current.policy;
    res.writeHead(status, headers).end(status === 200 ? current.body : "");
  });
  await new Promise((r) => server.listen(0, host, r));
  const base = "http://" + host + ":" + server.address().port;
  const log = {};
  try {
    for (const [name, arm] of Object.entries(arms)) {
      const trace = (log[name] = []);
      const reader = createReader(arm.ttl);
      for (const step of arm.calls) {
        const { at, path, frame, action } = step;
        const body = exports[frame][arm.kind];
        current = {
          body,
          path,
          type: arm.kind === "json" ? "application/json" : "text/html",
          policy: arm.policy,
        };
        const url = base + path;
        const observed =
          action === "fork"
            ? await fresh(url, start + at)
            : action === "http"
              ? await conditional(url, name)
              : await fetchOne(
                  action === "new"
                    ? createReader()
                    : action === "off"
                      ? createReader(0)
                      : reader,
                  url,
                  start + at,
                );
        assert.equal(!current.status, observed[0]);
        trace.push([
          current.status || 0,
          !!current.conditional,
          current.status === 200 ? Buffer.byteLength(body) : 0,
          ...observed,
        ]);
      }
    }
    return {
      node: process.versions.node,
      log,
      source: exports.map((page) =>
        Object.fromEntries(Object.entries(page).map(([k, s]) => [k, sha(s)])),
      ),
    };
  } finally {
    server.closeAllConnections();
    server.close();
  }
}
run()
  .then((v) => {
    if (v) process.stdout.write(JSON.stringify(v));
  })
  .catch((e) => {
    console.error(e);
    process.exitCode = 1;
  });
