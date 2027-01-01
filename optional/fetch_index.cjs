"use strict";

// node optional/fetch_index.cjs "$(command -v openclaw)"
// Linux-only fixture. The installed tool and HTTP seller run in one new
// loopback-only namespace. No Gateway, profile, real URLs or credentials.
const assert = require("node:assert/strict");
const {execFileSync} = require("node:child_process");
const {readFileSync, realpathSync} = require("node:fs");
const {createServer} = require("node:http");
const {dirname, join} = require("node:path");

const version = "2026.12.12";
const host = "127.0.0.1";
const workerPath = "/lab/fetch_index.cjs";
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
  ], {encoding:"utf8", timeout:180000, stdio:["ignore","pipe","inherit"]});
  process.stdout.write(JSON.stringify(JSON.parse(output)) + "\n");
}


// Each seller publishes twelve products to every reader. No personal price
// ceiling, watch list or customer identifier is sent to the index or list.
const skus = Array.from({length:12}, (_,i)=>"Q"+String(i+1).padStart(2,"0"));
const limit = 700000;
const layout = `<!doctype html><html lang="en"><head><title>Mattress sizes</title></head>
  <body><main><article><h1>Mattress sizes</h1>
  <p>SKU {sku} · Delivered price {price} KRW · Stock {stock}</p>
  <p>Check the mattress size before ordering. Delivery to the selected region is
  included in the price. The removable fabric cover can be cleaned separately.
  Please read the care label before washing. The size and delivery terms refer
  to this product only. The price shown includes all mandatory charges.</p>
  </article></main></body></html>`;

function detail(sku,[,price,stock]) {
  return layout.replace("{sku}",sku).replace("{price}",price).replace("{stock}",stock);
}

function sparse() {
  // [immutable revision, delivered KRW, stock]. Checkpoints start at zero.
  const initial = skus.map((_,i)=>[1,900000+1000*i,1]);
  initial[0] = [1,700000,1];
  initial[1] = [1,695000,0];
  const updates = {
    2:[0,[2,700000,0]], 3:[2,[2,690000,1]], 4:[3,[2,680000,1]],
    5:[2,initial[2]], 6:[3,[3,680000,0]], 7:[0,initial[0]],
    8:[4,[2,650000,1]], 9:[4,[3,904000,1]], 11:[1,[2,695000,1]],
    13:[1,[3,700001,1]], 14:[5,[2,700000,1]], 15:[5,initial[5]],
    16:[3,initial[3]], 18:[0,[3,700001,1]],
  };
  const current = initial.slice();
  return Array.from({length:20}, (_,t)=>{
    if (updates[t]) current[updates[t][0]] = updates[t][1];
    return current.slice();
  });
}

function churn() {
  return Array.from({length:6}, (_,t)=>skus.map((_,i)=>
    [t+1, ((t+i)%2 ? 890000 : 670000)+t*100+i, (t+i)%3 ? 1 : 0]));
}

function catalog(frame, index) {
  const products = Object.fromEntries(skus.map((sku,i)=>
    [sku,index ? frame[i][0] : frame[i].slice(1)]));
  return JSON.stringify(index ? products : {currency:"KRW",products});
}

function sellerViews(frames) {
  const archive = new Map();
  return frames.map(frame=>{
    const views = new Map();
    for (const [i,sku] of skus.entries()) {
      const data = detail(sku,frame[i]);
      const path = "/" + sku;
      const frozen = path+"?rev="+frame[i][0];
      if (archive.has(frozen)) assert.equal(archive.get(frozen),data);
      archive.set(frozen,data);
      views.set(path,data);
    }
    views.set("/prices",catalog(frame,false));
    views.set("/index",catalog(frame,true));
    return new Map([...views,...archive]);
  });
}

function payload(text) {
  // The fixture emits no markup, separators or URLs inside the JSON fields.
  const match = text.match(/\n---\n(\{[\s\S]*\})\n<<</);
  assert.ok(match, "Missing web_fetch JSON output");
  return JSON.parse(match[1]);
}

const same = (a,b)=>a[0]===b[0] && a[1]===b[1];
const eligible = ([price,stock])=>stock===1 && price<=limit;

function score(frames, observations) {
  const totals = {
    reads:0, requests:0, bodyBytes:0, stale:0,
    changes:0, missedChanges:0, missedCandidates:0, falseCandidates:0,
  };
  for (const [t,row] of observations.entries()) {
    totals.reads += row.cached.length;
    totals.requests += row.get.length;
    totals.bodyBytes += row.get.reduce((n,[,size])=>n+size,0);
    for (const [i,seen] of row.seen.entries()) {
      const truth = frames[t][i].slice(1);
      const stale = !same(truth,seen);
      const changed = t>0 && !same(truth,frames[t-1][i].slice(1));
      if (stale) totals.stale++;
      if (changed) totals.changes++;
      if (stale && changed) totals.missedChanges++;
      if (eligible(truth) && !eligible(seen)) totals.missedCandidates++;
      if (eligible(seen) && !eligible(truth)) totals.falseCandidates++;
    }
  }
  return totals;
}

async function run() {
  const {createWebFetchTool} = await import("/lab/openclaw/dist/web-fetch-DC0cy78N.mjs");
  function tool(params) {
    const fetch = {ssrfPolicy:{allowedHostnames:[host]}, ...params};
    return createWebFetchTool({config:{tools:{web:{fetch}}},
      hostnameAllowlistRef:{value:[host]}});
  }
  const standard = tool({});
  const fresh = tool({cacheTtlMinutes:0});
  let seller;
  const server = createServer((req,res)=>{
    if (req.method!=="GET" || !req.url.startsWith(seller.prefix+"/")) {
      return res.writeHead(404).end();
    }
    const key = req.url.slice(seller.prefix.length);
    const body = seller.views.get(key);
    if (!body) return res.writeHead(404).end();
    const mime = key==="/index" || key==="/prices" ? "application/json" : "text/html";
    const size = Buffer.byteLength(body);
    seller.get.push([key,size]);
    res.writeHead(200,{"Content-Type":mime+"; charset=utf-8","Content-Length":size});
    res.end(body);
  });
  await new Promise((resolve,reject)=>server.once("error",reject).listen(0,host,resolve));
  const base = "http://" + host + ":" + server.address().port;
  async function read(reader,key,cached) {
    const before = seller.get.length;
    const {details:d} = await reader.execute("lab",{url:base+seller.prefix+key});
    assert.equal(d.status,200);
    assert.equal(d.truncated,false);
    const hit = d.cached===true;
    assert.equal(seller.get.length-before,hit ? 0 : 1);
    cached.push(Number(hit));
    if (key==="/prices" || key==="/index") {
      assert.equal(d.extractor,"json");
      return payload(d.text);
    }
    assert.equal(d.extractor,"readability");
    const match = d.text.match(/SKU (Q\d{2}) · Delivered price (\d+) KRW · Stock ([01])/);
    assert.equal(match?.[1],key.slice(1,4));
    return [Number(match[2]),Number(match[3])];
  }
  // The reader sees only tool responses. Prefix isolation prevents cache hits
  // across lanes. The clock remains fixed until a complete snapshot is read.
  async function measure(lane) {
    const cached = [];
    const out = {cached, seen:[], get:seller.get};
    if (lane==="prices") {
      const list = await read(fresh,"/prices",cached);
      assert.equal(list.currency,"KRW");
      assert.deepEqual(Object.keys(list.products),skus);
      out.seen = skus.map(sku=>list.products[sku]);
      return out;
    }
    if (lane==="index" || lane==="lagged_index") {
      const head = await read(fresh,"/index",cached);
      assert.deepEqual(Object.keys(head),skus);
      out.head = skus.map(sku=>head[sku]);
    }
    for (const [i,sku] of skus.entries()) {
      let key = "/"+sku;
      if (out.head) {
        assert.ok(Number.isSafeInteger(out.head[i]) && out.head[i]>0);
        key += "?rev="+out.head[i];
      }
      out.seen.push(await read(lane==="fresh" ? fresh : standard,key,cached));
    }
    return out;
  }
  const campaigns = [];
  try {
    for (const [id,frames] of [["sparse",sparse()],["churn",churn()]]) {
      const states = sellerViews(frames);
      const lanes = {};
      const modes = ["default","fresh","index","prices"];
      if (id==="sparse") modes.push("lagged_index");
      for (const lane of modes) {
        const observations = [];
        for (const [t,values] of states.entries()) {
          const views = new Map(values);
          if (lane==="lagged_index" && (t===2 || t===8)) {
            views.set("/index",states[t-1].get("/index"));
          }
          seller = {prefix:"/"+id+"/"+lane,views,get:[]};
          observations.push(await measure(lane));
        }
        lanes[lane] = {totals:score(frames,observations),observations};
      }
      campaigns.push({id,frames,lanes});
    }
    process.stdout.write(JSON.stringify({
      scope:"synthetic loopback HTTP, serial public snapshots, no checkout or delivery",
      openclaw:version,node:process.version,skus,limit,layout,
      fields:{frame:["revision","price","stock"],seen:["price","stock"],
        get:["pathWithinLane","responseBodyBytes"]},
      campaigns,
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
