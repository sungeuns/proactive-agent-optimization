"use strict";

// node optional/fetch_list.cjs "$(command -v openclaw)" < examples.json
// Linux-only fixture. The installed tool and HTTP seller run in one new
// loopback-only namespace. No Gateway, profile, real URLs or credentials.
const assert = require("node:assert/strict");
const {execFileSync} = require("node:child_process");
const {readSync, readFileSync, realpathSync} = require("node:fs");
const {createServer} = require("node:http");
const {isDeepStrictEqual} = require("node:util");
const {dirname, join} = require("node:path");

const version = "2026.12.12";
const host = "127.0.0.1";
const workerPath = "/lab/fetch_list.cjs";
const manifest = root => JSON.parse(readFileSync(join(root, "package.json"), "utf8"));

function isolate(cli,input) {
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
  ], {encoding:"utf8", timeout:60000, input:JSON.stringify(input), stdio:["pipe","pipe","inherit"]});
  process.stdout.write(JSON.stringify(JSON.parse(output)) + "\n");
}


// Accept only fixed-schema synthetic fixtures. Nothing in the JSON is used
// as a URL, filename, source of authority or client configuration.
function validate(input) {
  function keys(value,expected) {
    return value && typeof value === "object" && !Array.isArray(value) &&
      Object.keys(value).length === expected.length &&
      expected.every(k=>Object.hasOwn(value,k));
  }
  function valid(x) {
    const fields = ["format","market","currency","observed","until","items"];
    if (x && Object.hasOwn(x,"part")) {
      const p=x.part;
      if (!Array.isArray(p) || p.length!==3 || !Number.isSafeInteger(p[0]) ||
          !Number.isSafeInteger(p[1]) || p[0]<1 || p[0]>p[1] || p[1]>240 ||
          typeof p[2]!=="string" || !/^[a-f0-9]{64}$/.test(p[2])) return false;
      fields.push("part");
    }
    if (!keys(x,fields) ||
      x.format!=="ow-lab/1" || x.market!=="lab-kr" || x.currency!=="KRW" ||
      !Number.isSafeInteger(x.observed) || !Number.isSafeInteger(x.until) ||
      x.observed<0 || x.until<=x.observed ||
      !Array.isArray(x.items) || !x.items.length || x.items.length>240) return false;
    const ids = new Set(), skus = new Set();
    for (const row of x.items) {
      if (!Array.isArray(row) || row.length!==4) return false;
      const [id,sku,price,stock] = row;
      if (!Number.isSafeInteger(id) || id<1 || ids.has(id) ||
          typeof sku!=="string" || !/^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$/.test(sku) ||
          skus.has(sku) || !Number.isSafeInteger(price) || price<0 ||
          (stock!==0 && stock!==1)) return false;
      ids.add(id);
      skus.add(sku);
    }
    return true;
  }
  return keys(input,["old","new"]) && valid(input.old) && valid(input.new);
}

function fixture() {
  const raw = Buffer.alloc(128*1024+1);
  let n=0;
  while (n<raw.length) {
    const count = readSync(0, raw, n, raw.length-n);
    if (!count) break;
    n += count;
  }
  let input;
  if (n<raw.length) {
    try { input = JSON.parse(raw.toString("utf8",0,n)); }
    catch { /* Report no input values. */ }
  }
  if (!validate(input)) throw new Error("Expected two bounded synthetic ow-lab/1 snapshots");
  return input;
}

async function run(input) {
  const {createWebFetchTool} = await import("/lab/openclaw/dist/web-fetch-DC0cy78N.mjs");
  const lanes = {};
  let sample;
  const server = createServer((req,res)=>{
    if (req.method!=="GET" || req.url!==sample?.path) return res.writeHead(404).end();
    const size = Buffer.byteLength(sample.body);
    sample.requests++;
    sample.bytes += size;
    res.writeHead(200,{"Content-Type":"application/json; charset=utf-8","Content-Length":size});
    res.end(sample.body);
  });
  await new Promise((resolve,reject)=>server.once("error",reject).listen(0,host,resolve));
  try {
    const base = "http://"+host+":"+server.address().port;
    for (const lane of ["default","off","short"]) {
      const fetch = {ssrfPolicy:{allowedHostnames:[host]}};
      if (lane!=="default") fetch.cacheTtlMinutes = 0;
      const reader = createWebFetchTool({config:{tools:{web:{fetch}}},
        hostnameAllowlistRef:{value:[host]}});
      const path = "/"+lane+"/prices";
      const request = {url:base+path};
      if (lane==="short") request.maxChars = 4096;
      lanes[lane] = [];
      for (const frame of [input.old,input.new,input.new]) {
        sample = {path,body:JSON.stringify(frame),requests:0,bytes:0};
        const {details:d} = await reader.execute("lab",request);
        assert.equal(d.status,200);
        assert.equal(d.extractor,"json");
        const {requests,bytes} = sample;
        const cached = d.cached===true;
        assert.equal(requests,cached ? 0 : 1);
        assert.equal(typeof d.truncated,"boolean");
        assert.ok(Number.isSafeInteger(d.length));
        let payload = null;
        if (!d.truncated) {
          const match = d.text.match(/\n---\n(\{[\s\S]*\})\n<<</);
          if (!match) throw new Error("Missing complete JSON frame");
          payload = JSON.parse(match[1]);
          if (!isDeepStrictEqual(payload,cached ? input.old : frame)) {
            throw new Error("Changed snapshot during extraction");
          }
        }
        lanes[lane].push({cached,requests,bytes,truncated:d.truncated,payload,length:d.length});
      }
    }
    process.stdout.write(JSON.stringify({openclaw:version,node:process.version,lanes}));
  } finally {
    server.closeAllConnections();
    server.close();
  }
}

if (__filename===workerPath && process.execPath==="/lab/node") {
  run(fixture()).catch(error=>{console.error(error.message);process.exitCode=1;});
} else {
  isolate(process.argv[2],fixture());
}
