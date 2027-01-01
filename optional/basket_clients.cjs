"use strict";
// Only the generated pages enter this profile-free, local worker.
const assert = require("node:assert/strict");
const { execFileSync } = require("node:child_process");
const { readFileSync, realpathSync } = require("node:fs");
const { createServer } = require("node:http");
const { dirname, join } = require("node:path");

const version = "2026.12.12";
const worker = "/lab/basket_clients.cjs";
const host = "127.0.0.1";

function isolate(cli) {
  assert(cli && process.argv.length === 3);
  const root = dirname(realpathSync(cli));
  const pkg = JSON.parse(readFileSync(join(root, "package.json"), "utf8"));
  assert.equal(pkg.name, "openclaw");
  assert.equal(pkg.version, version);
  const input = readFileSync(0);
  assert(input.length < 800000);
  process.stdout.write(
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
      { input, stdio: ["pipe", "pipe", "inherit"], timeout: 90000 },
    ),
  );
}

async function measure() {
  const pages = JSON.parse(readFileSync(0, "utf8"));
  assert(Array.isArray(pages) && pages.length === 144);
  const requested = new Set();
  const server = createServer((req, res) => {
    const match = /^\/item-(\d+)$/.exec(req.url);
    if (!match || req.method !== "GET") return res.writeHead(404).end();
    const index = Number(match[1]);
    assert(pages[index] && !requested.has(index));
    requested.add(index);
    res.writeHead(200, {
      "Content-Type": "text/html; charset=utf-8",
      "Cache-Control": "no-store",
    });
    res.end(pages[index]);
  });
  await new Promise((resolve, reject) =>
    server.once("error", reject).listen(0, host, resolve),
  );
  const base = "http://" + host + ":" + server.address().port + "/item-";
  try {
    const { createWebFetchTool } =
      await import("/lab/openclaw/dist/web-fetch-DC0cy78N.mjs");
    const tool = createWebFetchTool({
      config: {
        tools: {
          web: {
            fetch: {
              ssrfPolicy: { allowedHostnames: [host] },
              cacheTtlMinutes: 0,
            },
          },
        },
      },
      hostnameAllowlistRef: { value: [host] },
    });
    const results = [];
    for (let i = 0; i < pages.length; i++) {
      const { details, content } = await tool.execute("coupon", {
        url: base + i,
        extractMode: "text",
        maxChars: 4096,
      });
      assert.equal(details.status, 200);
      assert.equal(details.truncated, false);
      assert(!details.cached);
      assert.equal(content.length, 1);
      const model = JSON.parse(content[0].text);
      // Retain the entire isolated article, dropping generated wrapper IDs at both ends.
      const lines = model.text.split("\n");
      const begin = lines.findIndex((l) => l.startsWith("SKU UTC"));
      const end = lines.findIndex((l) => l.startsWith("실습 상품입니다"));
      if (begin < 0 || end < begin)
        throw Error(JSON.stringify(lines.map((l) => l.slice(0, 50))));
      const text = lines.slice(begin, end + 1).join("\n");
      assert(details.text.includes(text));
      assert(!model.text.includes("shippingConditions"));
      results.push({ text, extractor: details.extractor });
    }
    assert.equal(requested.size, pages.length);
    process.stdout.write(
      JSON.stringify({
        openclaw: version,
        node: process.version,
        requests: requested.size,
        results,
      }),
    );
  } finally {
    server.closeAllConnections();
    server.close();
  }
}

if (__filename === worker && process.execPath === "/lab/node") {
  measure().catch((error) => {
    console.error(error);
    process.exitCode = 1;
  });
} else {
  isolate(process.argv[2]);
}
