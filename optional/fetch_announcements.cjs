"use strict";

// Synthetic time announcements only. As in fetch_pages.cjs, the real reader and
// temporary HTTP fixture share a Linux loopback-only namespace with no profile.
const { execFileSync } = require("node:child_process");
const { readFileSync, readSync, realpathSync } = require("node:fs");
const { createHash } = require("node:crypto");
const { createServer } = require("node:http");
const { dirname, join } = require("node:path");

const version = "2026.12.12";
const host = "127.0.0.1";
const worker = "/lab/fetch_announcements.cjs";
const cap = process.argv.at(-1) === "--wide" ? 20000 : 4096;

function command(cli) {
  if (!cli) throw new Error("Expected installed OpenClaw CLI");
  const root = dirname(realpathSync(cli));
  const pkg = JSON.parse(readFileSync(join(root, "package.json"), "utf8"));
  if (pkg.name !== "openclaw" || pkg.version !== version)
    throw new Error("Unexpected reader");
  return [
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
  ];
}

function isolate(cli, pages) {
  const args = command(cli);
  if (cap === 20000) args.push("--wide");
  return JSON.parse(
    execFileSync("bwrap", args, {
      encoding: "utf8",
      timeout: 180000,
      input: JSON.stringify(pages),
      maxBuffer: 4 * 1024 * 1024,
      stdio: ["pipe", "pipe", "inherit"],
    }),
  );
}

function fixture() {
  const raw = Buffer.alloc(1024 * 1024);
  let n = 0;
  while (n < raw.length) {
    const count = readSync(0, raw, n, raw.length - n);
    if (!count) break;
    n += count;
  }
  if (n === raw.length) throw new Error("Oversized fixture");
  return validate(JSON.parse(raw.toString("utf8", 0, n)));
}

function validate(pages) {
  if (!Array.isArray(pages) || !pages.length || pages.length > 600) {
    throw new Error("Unexpected batch size");
  }
  const bodies = [];
  for (const pair of pages) {
    if (typeof pair === "string") {
      bodies.push(pair);
      continue;
    }
    if (!pair || Object.keys(pair).sort().join(",") !== "notice.html,notice.md")
      throw new Error("Invalid notice pair");
    bodies.push(...Object.values(pair));
  }
  for (const page of bodies) {
    if (
      typeof page !== "string" ||
      page.length > 16000 ||
      !page.includes("할인") ||
      page.replaceAll("https://schema.org", "").includes("://") ||
      /<(?!\/?(?:h1|p|title|head|body|main|article|aside|time|html|script)>|!doctype html>|html lang="ko">|meta charset="utf-8">|time datetime="[0-9TZ:+-]+">|script type="application\/ld\+json">)/i.test(
        page,
      )
    ) {
      throw new Error("Unexpected announcement");
    }
  }
  return pages;
}

// Local, non-executed, single-product research documents only. Keep the
// narrower announcement grammar for every pre-existing invocation.
function storePages(pages) {
  if (!Array.isArray(pages) || pages.length !== 4) {
    throw new Error("Expected one synthetic quartet");
  }
  for (const page of pages) {
    if (
      typeof page !== "string" ||
      page.length > 24000 ||
      !/^<!doctype html>/i.test(page) ||
      !page.includes("OW-42") ||
      page.replaceAll("https://schema.org", "").includes("://") ||
      /<(?:iframe|object|embed|base|link|img|svg|video|audio|source)\b|\s(?:src|srcset|href|on\w+)\s*=|<script(?! type="application\/ld\+json">)/i.test(page)
    ) throw new Error("Unexpected local product document");
  }
  return pages;
}

async function run(pages, modes = ["text", "markdown"]) {
  const { createWebFetchTool } =
    await import("/lab/openclaw/dist/web-fetch-DC0cy78N.mjs");
  const fetch = {
    cacheTtlMinutes: 0,
    ssrfPolicy: { allowedHostnames: [host] },
  };
  const reader = createWebFetchTool({
    config: { tools: { web: { fetch } } },
    hostnameAllowlistRef: { value: [host] },
  });
  let active;
  const server = createServer((req, res) => {
    if (req.method !== "GET" || req.url !== active?.path)
      return res.writeHead(404).end();
    active.requests++;
    active.accept = req.headers.accept;
    if (active.pair) {
      const reply = require("/lab/time_response.cjs").choose(
        active.pair,
        active.accept,
      );
      active.media = reply.headers["Content-Type"].split(";")[0];
      active.body = reply.body;
      return res.writeHead(reply.status, reply.headers).end(reply.body);
    }
    res.writeHead(200, {
      "Content-Type": active.media + "; charset=utf-8",
      "Cache-Control": "no-store",
      "Content-Length": Buffer.byteLength(active.body),
    });
    res.end(active.body);
  });
  await new Promise((resolve, reject) =>
    server.once("error", reject).listen(0, host, resolve),
  );
  try {
    const base = "http://" + host + ":" + server.address().port;
    const samples = [];
    for (const [id, body] of pages.entries()) {
      const pair = typeof body === "object" ? body : null;
      let media =
        !pair && /^<!doctype html>/i.test(body)
          ? "text/html"
          : "text/plain";
      let digest;
      const results = {};
      for (const mode of modes) {
        active = {
          path: "/page/" + id + "/" + mode,
          body,
          media,
          requests: 0,
          pair,
        };
        const { details: d } = await reader.execute("lab", {
          url: base + active.path,
          maxChars: cap,
          extractMode: mode,
        });
        if (
          d.status !== 200 ||
          active.requests !== 1 ||
          d.cached === true ||
          d.extractMode !== mode ||
          typeof d.truncated !== "boolean" ||
          d.externalContent?.untrusted !== true ||
          d.externalContent?.wrapped !== true ||
          !(d.length > 0 && d.length <= cap) ||
          typeof d.text !== "string"
        ) {
          throw new Error("Unexpected reader response");
        }
        // Drop the warning wrapper with its random ID. Preserve the untrusted
        // article payload verbatim, including all Markdown and line separators.
        const match = d.text.match(/\n---\n([\s\S]*)\n<<</);
        if (!match || match[1].includes("://"))
          throw new Error("Unexpected wrapper");
        results[mode] = {
          text: match[1],
          accept: active.accept,
          extractor: d.extractor,
          truncated: d.truncated,
          length: d.length,
          requests: active.requests,
        };
        media = active.media;
        digest = createHash("sha256").update(active.body).digest("hex");
        active = undefined;
      }
      samples.push({ sha256: digest, media, results });
    }
    return {
      openclaw: version,
      node: process.version,
      max_chars: cap,
      samples,
    };
  } finally {
    server.closeAllConnections();
    server.close();
  }
}

async function main() {
  const inside = __filename === worker && process.execPath === "/lab/node";
  const streamMode = process.argv.at(-1);
  if (streamMode === "--stream" || streamMode === "--store-stream") {
    if (!inside) {
      if (process.argv.length !== 4) throw new Error("Expected local reader");
      execFileSync("bwrap", [...command(process.argv[2]), streamMode], {
        stdio: "inherit",
        timeout: 600000,
      });
      return;
    }
    const stream = require("node:readline").createInterface({
      input: process.stdin,
    });
    for await (const line of stream) {
      if (line.length > 512 * 1024) throw new Error("Excess input");
      const parse = streamMode === "--store-stream" ? storePages : validate;
      const pages = parse(JSON.parse(line));
      if (pages.length > 12) throw new Error("Too many sources");
      const data = await run(pages, ["text"]);
      process.stdout.write(JSON.stringify(data) + "\n");
    }
    return;
  }
  const pages = fixture();
  const data = inside ? await run(pages) : isolate(process.argv[2], pages);
  process.stdout.write(JSON.stringify(data) + "\n");
}
main().catch((error) => {
  console.error(
    "Announcement extraction failed.",
    error.message.split("\n")[0],
  );
  process.exitCode = 1;
});
