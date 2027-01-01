"use strict";

// node optional/fetch_freshness.cjs "$(command -v openclaw)"
// Linux-only fixture. The installed tool and HTTP seller run in one new
// loopback-only namespace. No Gateway, profile, real URLs or credentials.
const assert = require("node:assert/strict");
const {execFileSync} = require("node:child_process");
const {readFileSync, realpathSync} = require("node:fs");
const {createServer} = require("node:http");
const {dirname, join} = require("node:path");
const {setTimeout: delay} = require("node:timers/promises");

const version = "2026.12.12";
const host = "127.0.0.1";
const workerPath = "/lab/fetch_freshness.cjs";
const manifest = root => JSON.parse(readFileSync(join(root, "package.json"), "utf8"));

function isolate(cli) {
  if (!cli || process.argv.length !== 3) throw new Error("Pass the installed OpenClaw CLI path");
  const root = dirname(realpathSync(cli));
  const pkg = manifest(root);
  assert.equal(pkg.name, "openclaw");
  assert.equal(pkg.version, version);
  const output = execFileSync("bwrap", [
    "--die-with-parent", "--unshare-net", "--unshare-pid", "--unshare-ipc",
    "--ro-bind", "/usr", "/usr", "--symlink", "usr/lib", "/lib",
    "--symlink", "usr/lib64", "/lib64", "--symlink", "usr/bin", "/bin",
    "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp",
    "--ro-bind", process.execPath, "/lab/node", "--ro-bind", root, "/lab/openclaw",
    "--ro-bind", __filename, workerPath, "--chdir", "/tmp", "--clearenv",
    "--setenv", "HOME", "/tmp", "--setenv", "PATH", "/lab:/usr/bin",
    "--setenv", "LANG", "C.UTF-8", "--", "/lab/node", workerPath,
  ], {encoding:"utf8", timeout:60000, stdio:["ignore","pipe","inherit"]});
  process.stdout.write(JSON.stringify(JSON.parse(output), null, 2) + "\n");
}

function html(price) {
  return `<!doctype html><html lang="en"><head><title>Queen mattress</title></head>
    <body><main><article><h1>Queen mattress</h1>
    <p>SKU Q · Delivered price ${price} KRW · In stock</p>
    <p>Check the mattress size before ordering. Delivery to the selected region is
    included in the price. The removable fabric cover can be cleaned separately.
    Please read the care label before washing. The size and delivery terms refer
    to this product only. The price shown includes all mandatory charges.</p>
    </article></main></body></html>`;
}

async function run() {
  // Pinned build's bundled export. A fresh installation may rename this chunk.
  const {createWebFetchTool} = await import("/lab/openclaw/dist/web-fetch-DC0cy78N.mjs");
  const tool = ttl => createWebFetchTool({
    config:{tools:{web:{fetch:{
      ssrfPolicy:{allowedHostnames:[host]},
      ...(ttl === undefined ? {} : {cacheTtlMinutes:ttl}),
    }}}},
    hostnameAllowlistRef:{value:[host]},
  });
  const calls = [];
  let seller;
  const server = createServer((req,res) => {
    if (req.method !== "GET" || req.url !== seller.path) return res.writeHead(404).end();
    const etag = '"v' + seller.revision + '"';
    const ifNoneMatch = req.headers["if-none-match"] ?? null;
    const status = ifNoneMatch === etag ? 304 : 200;
    calls.push({path:req.url, ifNoneMatch, status, revision:seller.revision});
    res.writeHead(status, {
      "Content-Type":"text/html; charset=utf-8",
      ...(seller.control ? {"Cache-Control":seller.control} : {}),
      ...(seller.etag ? {ETag:etag} : {}),
    });
    res.end(status === 200 ? html(seller.price) : "");
  });
  await new Promise((resolve,reject) => server.once("error",reject).listen(0,host,resolve));
  const base = "http://" + host + ":" + server.address().port;
  const rows = [];
  async function observe(reader, state) {
    seller = state;
    const before = calls.length;
    const {details} = await reader.execute("lab", {url:base+state.path});
    const lines = details.text.split("\n").filter(line=>line.includes("SKU Q"));
    assert.equal(lines.length, 1);
    assert.equal(details.status, 200);
    assert.equal(details.truncated, false);
    assert.equal(details.extractor, "readability");
    const received = Number(lines[0].match(/Delivered price (\d+) KRW/)[1]);
    const requests = calls.length-before;
    assert.equal(requests, details.cached===true ? 0 : 1);
    return {received, requests, cached:details.cached ?? null,
      extractor:details.extractor, line:lines[0]};
  }
  try {
    for (const spec of [
      {id:"default"},
      {id:"no_store", control:"no-store"},
      {id:"revalidate", control:"no-cache, max-age=0, must-revalidate", etag:true},
      {id:"new_instance", recreate:true},
      {id:"client_off", ttl:0},
      {id:"revision_url", versioned:true},
      {id:"short_ttl", ttl:0.01, wait:850},
    ]) {
      const reader = tool(spec.ttl);
      const samples = [];
      // Distinct URLs model two enrollment times, before and during the sale.
      for (const first of [1,2]) {
        for (let revision=first; revision<=3; revision++) {
          if (revision > first && spec.wait) await delay(spec.wait);
          const price = revision===2 ? 700000 : 900000;
          const path = "/" + spec.id + "/watch" + first + "/Q" +
            (spec.versioned ? "?rev=" + revision : "");
          const reading = await observe(spec.recreate ? tool(spec.ttl) : reader,
            {path, price, revision, ...spec});
          samples.push({first, revision, price, ...reading});
        }
      }
      rows.push({spec, samples});
    }
    const transitions = calls.splice(0);
    // The offer stays unchanged here. Supply the revision, don't discover it.
    // Use the identical versioned URL with zero TTL first, then default TTL.
    const repeat = [];
    for (const spec of [
      {id:"default", path:"/repeat/Q"},
      {id:"client_off", path:"/repeat/Q?rev=2", ttl:0},
      {id:"revision_url", path:"/repeat/Q?rev=2"},
    ]) {
      const reader = tool(spec.ttl);
      const state = {path:spec.path, price:700000, revision:2};
      const reads = [];
      for (let i=0; i<=20; i++) {
        const {received, requests, cached} = await observe(reader, state);
        reads.push([received, requests, cached]);
      }
      repeat.push({spec, price:state.price, revision:state.revision,
        columns:["received","requests","cached"], reads, calls:calls.splice(0)});
    }
    process.stdout.write(JSON.stringify({
      scope:"synthetic loopback HTTP, one isolated process, no gateway or provider",
      openclaw:version, node:process.version, rows, calls:transitions, repeat,
    }));
  } finally {
    server.closeAllConnections();
    server.close();
  }
}

if (__filename === workerPath && process.execPath === "/lab/node") {
  run().catch(error=>{console.error(error);process.exitCode=1;});
} else {
  isolate(process.argv[2]);
}
