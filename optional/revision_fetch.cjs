"use strict";

// A synthetic seller and the pinned agent tool have only a private loopback.
// The seller advances once per step. The reader sees a signal or a response,
// never the current revision unless an actual request or signal exposes it.
const assert = require("node:assert/strict");
const { execFileSync } = require("node:child_process");
const { readFileSync, realpathSync } = require("node:fs");
const { createHash } = require("node:crypto");
const { createServer } = require("node:http");
const { dirname, join } = require("node:path");

const host = "127.0.0.1";
const version = "2026.12.12";
const worker = "/lab/revision_fetch.cjs";
const accept = "text/markdown, text/html;q=0.9, */*;q=0.1";
const digest = (data) => createHash("sha256").update(data).digest("hex");

function isolate(cli) {
  assert.ok(cli && process.argv.length === 3);
  const root = dirname(realpathSync(cli));
  const pkg = JSON.parse(readFileSync(join(root, "package.json"), "utf8"));
  assert.equal(pkg.name, "openclaw");
  assert.equal(pkg.version, version);
  execFileSync(
    "bwrap",
    [
      "--die-with-parent",
      "--unshare-net",
      "--unshare-pid",
      "--unshare-ipc",
      "--ro-bind",
      "/usr",
      "/usr",
      "--symlink",
      "usr/lib",
      "/lib",
      "--symlink",
      "usr/lib64",
      "/lib64",
      "--symlink",
      "usr/bin",
      "/bin",
      "--proc",
      "/proc",
      "--dev",
      "/dev",
      "--tmpfs",
      "/tmp",
      "--ro-bind",
      process.execPath,
      "/lab/node",
      "--ro-bind",
      root,
      "/lab/openclaw",
      "--ro-bind",
      join(__dirname, "../tools/time_response.cjs"),
      "/lab/time_response.cjs",
      "--ro-bind",
      __filename,
      worker,
      "--chdir",
      "/tmp",
      "--clearenv",
      "--setenv",
      "HOME",
      "/tmp",
      "--setenv",
      "PATH",
      "/lab:/usr/bin",
      "--setenv",
      "LANG",
      "C.UTF-8",
      "--",
      "/lab/node",
      worker,
    ],
    { timeout: 120000, stdio: "inherit" },
  );
}

function panel() {
  const source = readFileSync(0, "utf8");
  assert.ok(source.length < 32000);
  const { pages, steps } = JSON.parse(source);
  assert.equal(pages.length, 8);
  assert.equal(steps.length, 24);
  for (const pair of pages) {
    assert.deepEqual(Object.keys(pair).sort(), ["notice.html", "notice.md"]);
    for (const doc of Object.values(pair)) {
      assert.ok(
        doc.length < 1000 && doc.includes("Q 할인") && !doc.includes("://"),
      );
      assert.doesNotMatch(
        doc,
        /<(?!\/?(?:html|head|title|body|main|article|h1|p|time)>|!doctype html>|html lang="ko">|meta charset="utf-8">|time datetime="[0-9TZ:-]+">)/i,
      );
    }
  }
  for (const [now, signal] of steps) {
    assert.ok(Number.isInteger(now) && now >= 1 && now <= pages.length);
    assert.ok(
      signal === null ||
        (Number.isInteger(signal) && signal >= 1 && signal <= now),
    );
  }
  return { pages, steps };
}

async function run() {
  const { pages, steps } = panel();
  const { choose } = require("/lab/time_response.cjs");
  const { createWebFetchTool } =
    await import("/lab/openclaw/dist/web-fetch-DC0cy78N.mjs");
  function tool(useCache) {
    const fetchConfig = {
      ssrfPolicy: { allowedHostnames: [host] },
      ...(useCache ? {} : { cacheTtlMinutes: 0 }),
    };
    return createWebFetchTool({
      config: { tools: { web: { fetch: fetchConfig } } },
      hostnameAllowlistRef: { value: [host] },
    });
  }
  const defaultTool = tool(true),
    liveTool = tool(false);
  let seller;
  const server = createServer((req, res) => {
    const method = req.method;
    const matched = req.url.match(
      /^\/([a-z_]+)\/([a-z_]+)\/Q(?:(?:\/v|\?v=)([1-8]))?$/,
    );
    if (
      !matched ||
      matched[1] !== seller.format ||
      matched[2] !== seller.lane ||
      !["GET", "HEAD"].includes(method) ||
      req.headers.accept !== accept
    )
      return res.writeHead(404).end();
    const number = matched[3] ? Number(matched[3]) : seller.number;
    if (number > seller.number) return res.writeHead(404).end();
    const reply = choose(
      pages[number - 1],
      seller.format === "html" ? "text/html" : req.headers.accept,
    );
    const candidate = reply.body;
    const etag = '"' + number + "-" + digest(candidate) + '"';
    const prior = req.headers["if-none-match"] ?? null;
    const status = prior === etag ? 304 : 200;
    const body = status === 200 && method === "GET" ? candidate : "";
    const headers = { ...reply.headers };
    delete headers["Cache-Control"];
    if (seller.lane === "no_store") headers["Cache-Control"] = "no-store";
    else if (seller.lane !== "default") {
      headers["Cache-Control"] = matched[3]
        ? "public, max-age=86400, immutable"
        : "no-cache, max-age=0, must-revalidate";
      headers.ETag = etag;
      headers["X-Notice-Revision"] = String(number);
    }
    seller.calls.push({
      method,
      path: req.url,
      status,
      prior,
      number,
      control: headers["Cache-Control"] ?? null,
      tag: headers.ETag ?? null,
      bytes: Buffer.byteLength(body),
      accept: req.headers.accept,
    });
    res.writeHead(status, headers).end(body);
  });
  await new Promise((resolve, reject) =>
    server.once("error", reject).listen(0, host, resolve),
  );
  const base = "http://" + host + ":" + server.address().port;
  function reader(format, lane) {
    let latest = 0,
      tag = null,
      saved;
    const home = "/" + format + "/" + lane + "/Q";
    return async (signal, i) => {
      let path = home;
      const check =
        lane === "conditional" ||
        lane === "head" ||
        (lane === "periodic" && i % 4 === 0);
      if (check) {
        const method = lane === "conditional" ? "GET" : "HEAD";
        const res = await fetch(base + home, {
          method,
          redirect: "error",
          headers: { Accept: accept, ...(tag ? { "If-None-Match": tag } : {}) },
        });
        const body = await res.text();
        if (res.status === 200) {
          tag = res.headers.get("ETag");
          assert.ok(tag);
          const seen = Number(res.headers.get("X-Notice-Revision"));
          assert.ok(Number.isSafeInteger(seen) && seen >= 1 && seen <= 8);
          latest = Math.max(seen, latest);
          if (method === "GET") saved = body;
        } else {
          assert.equal(res.status, 304);
          assert.equal(body, "");
          assert.equal(res.headers.get("ETag"), tag);
        }
        if (method === "GET") {
          assert.ok(saved);
          return { path, source: "conditional", sha256: digest(saved) };
        }
      }
      if (["path", "query", "ordered", "periodic", "head"].includes(lane)) {
        if (signal !== null && lane !== "head") {
          latest = ["path", "query"].includes(lane)
            ? signal
            : Math.max(signal, latest);
        }
        assert.ok(latest);
        path += (lane === "query" ? "?v=" : "/v") + latest;
      }
      const keep = lane.startsWith("keep");
      const phase = ["keep_a", "keep_b", "keep_c", "keep_d"].indexOf(lane);
      if (keep && signal === null && i % 4 !== phase) {
        assert.ok(saved);
        return { ...saved, source: "held" };
      }
      const off =
        lane === "disabled" ||
        (keep && i > 0) ||
        (lane === "on_signal" && i > 0 && signal !== null);
      const client = off ? liveTool : defaultTool;
      const { details: d } = await client.execute("lab", {
        url: base + path,
        extractMode: "text",
        maxChars: 4096,
      });
      assert.equal(d.status, 200);
      assert.equal(d.truncated, false);
      assert.equal(d.externalContent?.untrusted, true);
      assert.equal(d.externalContent?.wrapped, true);
      const match = d.text.match(/\n---\n([\s\S]*)\n<<</);
      assert.ok(
        match && match[1].includes("Q 할인") && !match[1].includes("://"),
      );
      const payload = {
        path,
        source: off ? "disabled" : "default",
        cached: d.cached === true,
        extractor: d.extractor,
        text: match[1],
        truncated: d.truncated,
      };
      if (keep) saved = payload;
      return payload;
    };
  }
  const rows = [];
  try {
    for (const format of ["html", "negotiated"]) {
      for (const lane of [
        "default",
        "no_store",
        "etag",
        "disabled",
        "on_signal",
        "path",
        "query",
        "ordered",
        "periodic",
        "head",
        "conditional",
        "keep",
        "keep_a",
        "keep_b",
        "keep_c",
        "keep_d",
      ]) {
        const next = reader(format, lane);
        const samples = [];
        for (const [i, [number, signal]] of steps.entries()) {
          seller = { format, lane, number, calls: [] };
          const result = await next(signal, i);
          samples.push({ ...result, calls: seller.calls });
        }
        rows.push({ format, lane, samples });
      }
    }
  } finally {
    server.closeAllConnections();
    server.close();
  }
  return {
    openclaw: version,
    node: process.version,
    reader_sha256: digest(
      readFileSync("/lab/openclaw/dist/web-fetch-Be4KeoHy.mjs"),
    ),
    steps,
    rows,
  };
}

if (__filename === worker && process.execPath === "/lab/node")
  run()
    .then((data) => process.stdout.write(JSON.stringify(data) + "\n"))
    .catch((e) => {
      console.error("Revision panel failed", e.message.split("\n")[0]);
      process.exitCode = 1;
    });
else isolate(process.argv[2]);
