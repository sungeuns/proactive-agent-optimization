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
const worker = "/lab/fresh_reader.cjs";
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

const lanes = [
  "stable",
  "store",
  "revalidate",
  "uncached",
  "last",
  "path",
  "query",
  "checked",
  "repair",
  "unready",
  "release",
  "signal",
  "origin",
  "edge",
];
const dual = ["origin", "edge"];
const byVersion = [
  "last",
  "path",
  "query",
  "checked",
  "repair",
  "unready",
  "release",
];

function fixture() {
  const input = readFileSync(0, "utf8");
  assert(input.length < 40000);
  const data = JSON.parse(input);
  assert.deepEqual(Object.keys(data), ["html", "linked"]);
  for (const pages of Object.values(data)) {
    assert.equal(pages.length, 12);
    for (const [i, body] of pages.entries()) {
      assert(
        body.includes("Group BED | Revision " + (i + 1) + " | Ends ") &&
          body.includes("BED-KING"),
      );
      assert(!body.replaceAll("https://schema.org", "").includes("://"));
      assert.doesNotMatch(
        body,
        /<(?!\/?(?:html|head|title|body|article|h1|p|script)>|!doctype html>|html lang="en">|meta charset="utf-8">|script type="application\/ld\+json">)/i,
      );
    }
  }
  return data;
}

function signalAt(t, lag) {
  const r = 1 + Math.floor(t / 3),
    pos = t % 3;
  const delayed = r === 6 ? 1 : 0;
  if (r === 1) return pos === 0 ? 1 : null;
  if (r !== 9 && pos === Math.max(lag, delayed)) return r;
  if (pos === 1 + delayed) return r - 1;
  return null;
}
async function run() {
  const input = fixture();
  const modulePath = "/lab/openclaw/dist/web-fetch-DC0cy78N.mjs";
  const { createWebFetchTool } = await import(modulePath);
  const make = (off) =>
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
  const cached = make(false),
    direct = make(true);
  let task;
  const server = createServer((req, res) => {
    if (
      req.method !== "GET" ||
      !task ||
      req.url !== task.path ||
      req.headers.accept !== accept
    )
      return res.writeHead(404).end();
    const { lane, target, current, visible, pages } = task;
    const absent = target > visible && lane === "unready";
    const rev = absent
      ? null
      : lane === "origin" || lane === "signal"
        ? current
        : Math.min(target ?? visible, visible);
    const doc = absent ? "Snapshot pending" : pages[rev - 1];
    const prior = req.headers["if-none-match"] ?? null;
    const tag = absent ? null : '"' + digest(doc) + '"';
    const status = absent ? 503 : prior === tag ? 304 : 200;
    const response = status === 304 ? "" : doc;
    const control =
      lane === "stable"
        ? null
        : absent || lane === "store" || target > visible
          ? "no-store"
          : target
            ? "public, max-age=86400, immutable"
            : "no-cache, max-age=0, must-revalidate";
    const headers = {
      "Content-Type": (absent ? "text/plain" : "text/html") + "; charset=utf-8",
    };
    if (control) headers["Cache-Control"] = control;
    if (tag && lane !== "stable" && lane !== "store") headers.ETag = tag;
    task.requests.push({
      rev,
      status,
      control,
      bytes: Buffer.byteLength(response),
      prior,
    });
    res.writeHead(status, headers).end(response);
  });
  await new Promise((resolve, reject) =>
    server.once("error", reject).listen(0, host, resolve),
  );
  const base = "http://" + host + ":" + server.address().port;
  const texts = [];
  function record(text) {
    const id = texts.indexOf(text);
    if (id !== -1) return id;
    return texts.push(text) - 1;
  }
  async function observe(fmt, lag, lane) {
    const rows = [];
    let head = 0,
      cache,
      etag = null,
      restore = false;
    const home = "/" + fmt + "/" + lag + "/" + lane + "/BED";
    const pages = input[fmt];
    const read = async (signal) => {
      if (signal !== null)
        head = lane === "last" ? signal : Math.max(signal, head);
      const target = byVersion.includes(lane) ? head : null;
      const path =
        home + (target ? (lane === "query" ? "?v=" : "/v") + target : "");
      task.path = path;
      task.target = target;
      if (dual.includes(lane)) {
        const res = await fetch(base + path, {
          headers: {
            Accept: accept,
            ...(etag ? { "If-None-Match": etag } : {}),
          },
          redirect: "error",
        });
        const raw = await res.text();
        if (res.status === 200) {
          etag = res.headers.get("ETag");
          assert.equal(etag, '"' + digest(raw) + '"');
          cache = { source: "http", sha256: digest(raw) };
        } else {
          assert.equal(res.status, 304);
          assert.equal(raw, "");
          assert.equal(etag, res.headers.get("ETag"));
        }
        return cache;
      }
      if (
        (lane === "signal" && signal === null) ||
        (lane === "repair" && cache?.revision === target)
      )
        return { ...cache, source: "held", cached: null };
      const off =
        lane === "uncached" ||
        lane === "signal" ||
        (lane === "repair" && restore);
      const source = off ? "direct" : "default";
      let d;
      try {
        ({ details: d } = await (off ? direct : cached).execute("lab", {
          url: base + path,
          extractMode: "text",
          maxChars: 4096,
        }));
      } catch (error) {
        if (
          lane !== "unready" ||
          task.requests.at(-1)?.status !== 503 ||
          !String(error.message).includes("503")
        )
          throw error;
        return { source: "error", status: 503 };
      }
      assert.equal(d.status, 200);
      assert.equal(d.truncated, false);
      assert.equal(d.externalContent?.untrusted, true);
      assert.equal(d.externalContent?.wrapped, true);
      const text = d.text.match(/\n---\n([\s\S]*)\n<<</)?.[1];
      assert(text && !text.includes("://") && text.includes("BED-QUEEN"));
      const revision = Number(
        text.match(/Group BED \| Revision (\d+) \| Ends/)?.[1],
      );
      assert(Number.isInteger(revision) && revision > 0);
      const result = {
        source,
        cached: d.cached === true,
        revision,
        id: record(text),
      };
      if (lane === "repair") {
        restore = revision !== target;
        if (!restore) cache = result;
      }
      if (lane === "signal") cache = result;
      return result;
    };
    for (let t = 0; t < 36; t++) {
      const current = 1 + Math.floor(t / 3);
      const visible = current - Number(current > 1 && t % 3 < lag);
      task = { current, visible, pages, lane, requests: [] };
      const signal = signalAt(t, lane === "release" ? lag : 0);
      const seen = await read(signal);
      rows.push({
        signal,
        target: task.target,
        path: task.path,
        seen,
        requests: task.requests,
      });
      task = undefined;
    }
    return { fmt, lag, lane, rows };
  }
  const panels = [];
  try {
    for (const fmt of Object.keys(input))
      for (const lag of [0, 1, 2])
        for (const lane of lanes) panels.push(await observe(fmt, lag, lane));
  } finally {
    server.closeAllConnections();
    server.close();
  }
  const data = {
    node: process.version,
    openclaw: version,
    reader: digest(readFileSync(modulePath)),
    texts,
    panels,
  };
  process.stdout.write(JSON.stringify(data) + "\n");
}
if (__filename === worker && process.execPath === "/lab/node")
  run().catch((error) => {
    console.error(error.message.split("\n")[0]);
    process.exitCode = 1;
  });
else isolate(process.argv[2]);
