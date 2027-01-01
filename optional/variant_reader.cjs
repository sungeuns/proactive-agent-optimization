"use strict";

// Synthetic product families only. As in fetch_pages.cjs, the real reader and
// temporary HTTP fixture share a Linux loopback-only namespace with no profile.
const { execFileSync } = require("node:child_process");
const { readFileSync, readSync, realpathSync } = require("node:fs");
const { createHash } = require("node:crypto");
const { createServer } = require("node:http");
const { dirname, join } = require("node:path");

const version = "2026.12.12";
const host = "127.0.0.1";
const worker = "/lab/variant_reader.cjs";
const caps = [4096, 20000];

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
  return JSON.parse(
    execFileSync("bwrap", command(cli), {
      encoding: "utf8",
      timeout: 180000,
      input: JSON.stringify(pages),
      maxBuffer: 12 * 1024 * 1024,
      stdio: ["pipe", "pipe", "inherit"],
    }),
  );
}

function fixture() {
  const raw = Buffer.alloc(8 * 1024 * 1024);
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
  if (!Array.isArray(pages) || !pages.length || pages.length > 120)
    throw Error("Invalid count");
  for (const page of pages) {
    if (
      typeof page !== "string" ||
      !page.startsWith("<!doctype html>") ||
      page.length > 256000 ||
      !page.includes("BED-001") ||
      !page.includes("KRW") ||
      page.replaceAll("https://schema.org", "").includes("://") ||
      /<(?!\/?(?:table|thead|tbody|tr|th|td|h1|p|title|head|body|html|article|pre|option|select|script|details|summary)>|option selected>|option disabled>|details open>|!doctype html>|html lang="en">|meta charset="utf-8">|script type="application\/ld\+json">)/i.test(
        page,
      )
    ) {
      throw Error("Invalid fixture");
    }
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
      const media = body.startsWith("<!doctype html>")
        ? "text/html"
        : "text/plain";
      const results = {};
      for (const cap of caps)
        for (const mode of modes) {
          active = {
            path: "/page/" + id + "/" + cap + "/" + mode,
            body,
            media,
            requests: 0,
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
          if (!match) throw new Error("Unexpected wrapper");
          results[cap + "-" + mode] = {
            text: match[1],
            extractor: d.extractor,
            truncated: d.truncated,
            length: d.length,
            requests: active.requests,
          };
          active = undefined;
        }
      samples.push({
        sha256: createHash("sha256").update(body).digest("hex"),
        media,
        results,
      });
    }
    return {
      openclaw: version,
      node: process.version,
      max_chars: caps,
      samples,
    };
  } finally {
    server.closeAllConnections();
    server.close();
  }
}

async function main() {
  const inside = __filename === worker && process.execPath === "/lab/node";
  const pages = fixture();
  const data = inside ? await run(pages) : isolate(process.argv[2], pages);
  process.stdout.write(JSON.stringify(data) + "\n");
}
exports.fixture = fixture;
if (require.main === module)
  main().catch((error) => {
    console.error("Variant reader failed.", error.message.split("\n")[0]);
    process.exitCode = 1;
  });
