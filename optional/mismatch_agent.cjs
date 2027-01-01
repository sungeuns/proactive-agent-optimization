"use strict";
const assert = require("node:assert/strict");
const { createServer, get } = require("node:http");
const fs = require("node:fs");
const sha = (s) =>
  require("node:crypto").createHash("sha256").update(s).digest("hex");
const host = "127.0.0.1";
function fields(o, prefix = "") {
  return Object.keys(o)
    .sort()
    .flatMap((k) => {
      const key = prefix + k;
      return o[k] && typeof o[k] === "object" ? fields(o[k], key + ".") : [key];
    });
}
function receive(url, etag) {
  return new Promise((resolve, reject) => {
    get(url, { headers: etag ? { "If-None-Match": etag } : {} }, (res) => {
      let body = "";
      res
        .setEncoding("utf8")
        .on("data", (s) => (body += s))
        .on("end", () => {
          resolve({
            status: res.statusCode,
            headers: res.headers,
            sha: sha(body),
          });
        });
    }).on("error", reject);
  });
}
async function run() {
  assert.equal(__filename, "/lab/worker.cjs");
  assert.equal(process.env.HOME, "/tmp/home");
  assert.equal(process.env.OPENCLAW_STATE_DIR, "/tmp/state");
  assert.equal(process.cwd(), "/tmp/workspace");
  const { createWebFetchTool } =
    await import("/lab/openclaw/dist/web-fetch-DC0cy78N.mjs");
  const tool = (off) =>
    createWebFetchTool({
      config: {
        tools: {
          web: {
            fetch: {
              ssrfPolicy: { allowedHostnames: [host] },
              ...(off ? { cacheTtlMinutes: 0 } : {}),
            },
          },
        },
      },
      hostnameAllowlistRef: { value: [host] },
    });
  const normal = tool(false),
    direct = tool(true);
  const cases = JSON.parse(
    fs.readFileSync("/tmp/workspace/skills/offerwatch/inputs.json"),
  );
  let current;
  const server = createServer((req, res) => {
    assert.equal(req.method, "GET");
    current.count++;
    if (req.url === "/truth") {
      res
        .writeHead(200, { "Content-Type": "application/json" })
        .end(JSON.stringify(current.actual));
      return;
    }
    assert.ok(req.url === "/offer" || req.url === current.fresh);
    const headers = current.headers;
    if (req.headers["if-none-match"]) {
      assert.equal(req.headers["if-none-match"], headers.etag);
      res
        .writeHead(304, {
          etag: headers.etag,
          date: headers.date,
          "cache-control": headers["cache-control"],
          expires: headers.expires,
        })
        .end();
      return;
    }
    res.writeHead(200, headers).end(current.body);
  });
  await new Promise((r) => server.listen(0, host, r));
  const base = "http://" + host + ":" + server.address().port;
  const rows = [];
  try {
    for (const [i, c] of cases.entries()) {
      current = { ...c, count: 0, fresh: "/offer?case=" + i };
      const url = base + "/offer";
      const raw = await receive(url);
      assert.equal(raw.status, 200);
      assert.equal(raw.sha, sha(c.body));
      const headers = Object.fromEntries(
        Object.keys(c.headers).map((k) => [k, raw.headers[k]]),
      );
      assert.deepEqual(headers, c.headers);
      assert.equal(raw.headers.age, c.headers.age);
      const row = { headers, sha: raw.sha };
      for (const [kind, reader, path] of [
        ["default", normal, current.fresh],
        ["off", direct, "/offer"],
      ]) {
        const { details: d, content } = await reader.execute(
          "measure" + i + kind,
          { url: base + path },
        );
        const message = JSON.parse(content[0].text);
        assert.ok(
          !d.cached &&
            !d.truncated &&
            d.url === base + path &&
            d.finalUrl === d.url &&
            d.status === 200,
        );
        assert.equal(d.extractMode, "markdown");
        assert.equal(d.text, message.text);
        const text = d.text.match(/\n---\n([\s\S]*?)\n<<</)[1];
        row[kind] = {
          details: fields(d),
          visible: fields(message),
          text,
          extractor: d.extractor,
        };
      }
      const truth = await receive(base + "/truth");
      assert.equal(truth.status, 200);
      row.truth = truth.sha;
      if (!headers.age) {
        const back = await receive(url, raw.headers.etag);
        assert.equal(back.sha, sha(""));
        row.validation = back.status;
      }
      row.gets = current.count;
      rows.push(row);
    }
    return { node: process.versions.node, rows };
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
