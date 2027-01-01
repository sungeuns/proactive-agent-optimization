"use strict";

// node optional/fetch_prices.cjs "$(command -v openclaw)" < pair.json
// Synthetic WooCommerce replies only. Both HTTP endpoints and the installed
// reader run inside one disposable, loopback-only Linux network namespace.
const {execFileSync} = require("node:child_process");
const {readFileSync, readSync, realpathSync} = require("node:fs");
const {createServer} = require("node:http");
const {dirname, join} = require("node:path");
const {isDeepStrictEqual} = require("node:util");

const version = "2026.12.12";
const host = "127.0.0.1";
const workerPath = "/lab/fetch_prices.cjs";
const maxBytes = 128 * 1024;

function isolate(cli, pair) {
  if (!cli || process.argv.length !== 3) throw new Error("Expected installed OpenClaw CLI");
  const root = dirname(realpathSync(cli));
  const pkg = JSON.parse(readFileSync(join(root, "package.json"), "utf8"));
  if (pkg.name !== "openclaw" || pkg.version !== version) throw new Error("Unexpected reader");
  const output = execFileSync("bwrap", [
    "--die-with-parent", "--unshare-net", "--unshare-pid", "--unshare-ipc",
    "--ro-bind", "/usr", "/usr", "--symlink", "usr/lib", "/lib",
    "--symlink", "usr/lib64", "/lib64", "--symlink", "usr/bin", "/bin",
    "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp",
    "--ro-bind", process.execPath, "/lab/node", "--ro-bind", root, "/lab/openclaw",
    "--ro-bind", __filename, workerPath, "--chdir", "/tmp", "--clearenv",
    "--setenv", "HOME", "/tmp", "--setenv", "PATH", "/lab:/usr/bin",
    "--setenv", "LANG", "C.UTF-8", "--", "/lab/node", workerPath,
  ], {encoding:"utf8", timeout:60000, input:JSON.stringify(pair), stdio:["pipe","pipe","inherit"]});
  return JSON.parse(output);
}

function keys(value, names) {
  return value && typeof value === "object" && !Array.isArray(value) &&
    Object.keys(value).length === names.length && names.every(k=>Object.hasOwn(value,k));
}

const positive = n=>Number.isSafeInteger(n) && n>0 && n<=1e12;
const flags = ["is_purchasable","is_in_stock","is_on_backorder"];
const priceKeys = ["price","regular_price","sale_price","price_range","currency_code",
  "currency_symbol","currency_minor_unit","currency_decimal_separator",
  "currency_thousand_separator","currency_prefix","currency_suffix"];

// Derive the compact rows independently. The two inputs must represent
// precisely the same cohort and prices before either reader trial starts.
function valid(pair) {
  if (!keys(pair,["native","prices"]) &&
      !(keys(pair,["native","prices","once"]) && pair.once===true)) return false;
  const {native, prices} = pair;
  if (!Array.isArray(native) || !native.length || native.length>100 ||
      !keys(prices,["format","market","currency","observed","until","items"]) ||
      prices.format!=="ow-lab/1" || prices.market!=="lab-kr" || prices.currency!=="KRW" ||
      !positive(prices.observed) || !positive(prices.until) || prices.until<=prices.observed ||
      !Array.isArray(prices.items) || prices.items.length!==native.length) return false;
  const ids = new Set(), skus = new Set(), rows = [];
  for (const row of native) {
    if (!keys(row,["id","sku","type","prices",...flags]) || row.type!=="simple" ||
        !positive(row.id) || ids.has(row.id) || flags.some(k=>typeof row[k]!=="boolean") ||
        typeof row.sku!=="string" || !/^(?:OW-[0-9]{1,61}|UTC)$/.test(row.sku) || skus.has(row.sku)) return false;
    const p = row.prices;
    if (!keys(p,priceKeys) || p.currency_code!=="KRW" || p.currency_minor_unit!==0 ||
        p.currency_symbol!=="₩" || p.currency_decimal_separator!=="." ||
        p.currency_thousand_separator!=="," || p.price_range!==null ||
        !((p.currency_prefix==="" && ["₩"," ₩"].includes(p.currency_suffix)) ||
          (p.currency_suffix==="" && ["₩","₩ "].includes(p.currency_prefix))) ||
        typeof p.price!=="string" || !/^[1-9][0-9]{0,11}$/.test(p.price) ||
        ![p.regular_price,p.sale_price].every(n=>typeof n==="string" && /^[0-9]{0,12}$/.test(n))) return false;
    ids.add(row.id);
    skus.add(row.sku);
    const stock = row.is_purchasable && row.is_in_stock && !row.is_on_backorder;
    rows.push([row.id,row.sku,Number(p.price),Number(stock)]);
  }
  return isDeepStrictEqual(prices.items, rows);
}

function fixture() {
  const raw = Buffer.alloc(maxBytes+1);
  let n = 0;
  while (n<raw.length) {
    const count = readSync(0,raw,n,raw.length-n);
    if (!count) break;
    n += count;
  }
  if (n>maxBytes) throw new Error("Oversized fixture");
  const pair = JSON.parse(raw.toString("utf8",0,n));
  if (!valid(pair)) throw new Error("Invalid comparison");
  return pair;
}

async function run(pair) {
  const {createWebFetchTool} = await import("/lab/openclaw/dist/web-fetch-DC0cy78N.mjs");
  const fetch = {cacheTtlMinutes:0, ssrfPolicy:{allowedHostnames:[host]}};
  const reader = createWebFetchTool({config:{tools:{web:{fetch}}}, hostnameAllowlistRef:{value:[host]}});
  const limits = {};
  let active;
  const server = createServer((req,res)=>{
    if (req.method!=="GET" || req.url!==active?.path) return res.writeHead(404).end();
    active.requests++;
    res.writeHead(200,{"Content-Type":active.media+"; charset=utf-8",
      "Cache-Control":"no-store", "Content-Length":Buffer.byteLength(active.body)});
    res.end(active.body);
  });
  await new Promise((resolve,reject)=>server.once("error",reject).listen(0,host,resolve));
  try {
    const base = "http://"+host+":"+server.address().port;
    async function measure(name, payload, maxChars) {
        const plain = name.endsWith("_text");
        const body = JSON.stringify(payload).replaceAll("/", "\\/").replaceAll("₩","\\u20a9");
        active = {path:"/"+name,body,requests:0,
          media:plain ? "text/plain" : "application/json"};
        const {details:d} = await reader.execute("lab",{url:base+active.path,maxChars});
        if (d.status!==200 || d.extractor!==(plain ? "raw" : "json") || d.cached===true || active.requests!==1 ||
            !Number.isSafeInteger(d.length) || d.length<1 || typeof d.truncated!=="boolean") {
          throw new Error("Unexpected fetch result");
        }
        let value=null;
        if (!d.truncated) {
          const match = d.text.match(/\n---\n([\s\S]+)\n<<</);
          value = match ? JSON.parse(match[1]) : null;
          if (!isDeepStrictEqual(value,payload)) {
            throw new Error("Incomplete or altered extraction");
          }
        }
        const result = {length:d.length,truncated:d.truncated,requests:active.requests};
        if (pair.once) result.value = value;
        active = undefined;
        return result;
    }
    if (pair.once) {
      for (const [name,limit] of [["native",4096],["prices",4096],["prices_text",4096],["prices",20000]]) {
        limits[name+limit] = await measure(name,name==="native" ? pair.native : pair.prices,limit);
      }
      return {openclaw:version,node:process.version,limits};
    }
    for (const maxChars of [4096,20000]) {
      limits[maxChars] = {};
      for (const name of ["native","prices","native_text","prices_text"]) {
        const results = [];
        // Prefixes share the same IDs. Only the last pair is the entire store response.
        for (let n=1; n<=pair.native.length; ++n) {
          const payload = name.startsWith("prices") ? {...pair.prices,items:pair.prices.items.slice(0,n)}
            : pair.native.slice(0,n);
          results.push(await measure(name,payload,maxChars));
        }
        const complete = results.filter(x=>!x.truncated).length;
        if (results.some((x,i)=>x.truncated!==(i>=complete))) throw new Error("Irregular cutoff");
        limits[maxChars][name] = {complete, lengths:results.map(x=>x.length),
          requests:results.reduce((sum,x)=>sum+x.requests,0)};
      }
    }
    return {openclaw:version,node:process.version,limits};
  } finally {
    server.closeAllConnections();
    server.close();
  }
}

async function main() {
  const pair = fixture();
  const worker = __filename===workerPath && process.execPath==="/lab/node";
  const result = worker ? await run(pair) : isolate(process.argv[2],pair);
  process.stdout.write(JSON.stringify(result)+"\n");
}

main().catch(()=>{
  // A JSON parse error or subprocess exception might otherwise echo fixture data.
  console.error("Price comparison failed. Check the paired fixture and pinned isolated reader.");
  process.exitCode = 1;
});
