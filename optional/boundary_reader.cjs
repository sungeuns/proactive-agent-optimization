"use strict";

// node optional/boundary_reader.cjs "$(command -v openclaw)"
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
const workerPath = "/lab/boundary_reader.cjs";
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


const iso = ms => new Date(ms).toISOString().replace(".000Z", "Z");
function article(price, hint) {
  return '<!doctype html><html lang="en"><head><title>Queen mattress</title></head>' +
    '<body><main><article><h1>Queen mattress</h1>' +
    '<p>SKU Q · Delivered price ' + price + ' KRW · In stock' +
    (hint ? ' · Next check ' + iso(hint) : '') +
    '</p><p>Check the mattress size before ordering. Delivery to the selected region is ' +
    'included in the price. The removable fabric cover can be cleaned separately. ' +
    'Please read the care label before washing. The size and delivery terms refer ' +
    'to this product only. The price shown includes all mandatory charges.</p>' +
    '</article></main></body></html>';
}

async function capture() {
  const {createWebFetchTool} = await import("/lab/openclaw/dist/web-fetch-DC0cy78N.mjs");
  const tool = ttl => createWebFetchTool({
    config:{tools:{web:{fetch:{
      ssrfPolicy:{allowedHostnames:[host]},
      ...(ttl === undefined ? {} : {cacheTtlMinutes:ttl}),
    }}}},
    hostnameAllowlistRef:{value:[host]},
  });
  const readers = {normal:tool(), off:tool(0), short:tool(0.01)};
  const profiles = {
    http:["http","http"], default:["normal","normal"], off:["off","off"],
    short:["short","short"], switchOff:["normal","off"], switchShort:["normal","short"],
  };
  const cases = [];
  for (const profile in profiles) for (const hint of [false,true]) {
    for (const sale of [false,true]) for (const first of [0,1]) {
      cases.push({path:"/item-"+cases.length,profile,hint,sale,first,samples:[]});
    }
  }
  let start;
  const stage = now => now < start ? 0 : now < start+3000 ? 1 : 2;
  const traces = new Map();
  const pages = {};
  const server = createServer((req,res) => {
    const row = cases.find(item => req.url===item.path);
    if (req.method !== "GET" || !row) return res.writeHead(404).end();
    const now = Date.now();
    const phase = stage(now);
    const price = row.sale && phase===1 ? 100000 : 150000;
    const next = [start,start+3000,null][phase];
    // A two-second-old representation on initial reads only. Never backdate
    // a sale or post-sale price across its transition.
    const age = phase===0 ? 2 : 0;
    const date = Math.floor(now/1000)*1000-age*1000;
    const headers = {
      "Content-Type":"text/html; charset=utf-8", Date:new Date(date).toUTCString(),
      Age:String(age), "Cache-Control":"public, max-age="+(next ? (next-date)/1000 : 30)+", must-revalidate",
    };
    const body = article(price,row.hint && next);
    pages[Number(row.hint)+"-"+Number(row.sale)+"-"+phase] = body;
    assert(!traces.has(req.url));
    traces.set(req.url,{at:now-start,price,headers});
    res.writeHead(200,headers).end(body);
  });
  await new Promise((resolve,reject) => server.once("error",reject).listen(0,host,resolve));
  const base = "http://"+host+":"+server.address().port;
  const keys = {};
  async function probe(row,phase) {
    const url = base+row.path;
    const mode = profiles[row.profile][Number(phase>row.first)];
    let raw, cached=false, fetched=null, wire=null;
    const sent = Date.now()-start;
    if (mode==="http") {
      const response = await fetch(url);
      assert.equal(response.status,200);
      wire = Object.fromEntries(["age","cache-control","date"].map(k=>[k,response.headers.get(k)]));
      raw = await response.text();
    } else {
      const {details:d,content} = await readers[mode].execute("probe",{url,extractMode:"text",maxChars:4096});
      assert.equal(d.status,200);
      assert.equal(d.truncated,false);
      assert.equal(d.extractor,"readability");
      assert.equal(content.length,1);
      const model = JSON.parse(content[0].text);
      for (const [name,data] of [["details",d],["content",model]]) {
        assert(!/max-age|cache-control|must-revalidate|"(?:age|date|headers|expires)"\s*:/i.test(JSON.stringify(data)));
        keys[name] = [...new Set([...(keys[name] || []),...Object.keys(data)])].sort();
      }
      raw = model.text;
      assert.equal(d.text.match(/SKU Q[^\n]+/)[0],raw.match(/SKU Q[^\n]+/)[0]);
      cached = d.cached === true;
      fetched = Date.parse(d.fetchedAt)-start;
    }
    const done = Date.now()-start;
    const origin = traces.get(row.path) ?? null;
    traces.delete(row.path);
    assert.equal(cached,origin===null);
    assert.equal(stage(start+sent),phase);
    assert.equal(stage(start+done),phase);
    const matches = raw.match(/SKU Q[^<\n]+/g);
    assert.equal(matches.length,1);
    row.samples.push({phase,mode,sent,done,cached,fetched,line:matches[0].trim(),wire,origin});
  }
  try {
    start=Date.now()+30000;
    await probe({...cases.find(x=>x.profile==="off"),samples:[]},0);
    start = Math.ceil(Date.now()/1000)*1000+4000;
    for (const phase of [0,1,2]) {
      if (phase) await delay(start+(phase-1)*3000+250-Date.now());
      for (const row of cases) if (row.first<=phase) await probe(row,phase);
    }
    assert.equal(traces.size,0);
    process.stdout.write(JSON.stringify({
      openclaw:version, node:process.version, start:iso(start), keys, cases, pages,
    }));
  } finally {
    server.closeAllConnections();
    server.close();
  }
}

if (__filename===workerPath && process.execPath==="/lab/node") {
  capture().catch(error=>{console.error(error);process.exitCode=1;});
} else {
  isolate(process.argv[2]);
}
