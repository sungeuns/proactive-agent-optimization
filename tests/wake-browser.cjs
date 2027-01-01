"use strict";
// Compare the standalone calculator with the Python model, including offline use.
const assert = require("node:assert/strict");
const { createHash } = require("node:crypto");
const { execFileSync } = require("node:child_process");
const { readFileSync } = require("node:fs");
const { resolve } = require("node:path");
const { pathToFileURL } = require("node:url");
const { chromium } = require("playwright");
const root = resolve(__dirname, "..");
const file = resolve(process.argv[2] || resolve(root, "docs/wake.ko.html"));
const url = pathToFileURL(file).href;
const src = readFileSync(file, "utf8");
const csp = src.match(/http-equiv="Content-Security-Policy" content="([^"]+)"/)[1].split("; ");
for (const rule of ["default-src","connect-src","base-uri","form-action"])
  assert.ok(csp.includes(rule+" 'none'"));
for (const tag of ["script","style"]) {
  const chunks = src.split("<"+tag+">");
  assert.equal(chunks.length,2);
  const digest = createHash("sha256").update(chunks[1].split("</"+tag+">")[0]).digest("base64");
  assert.ok(csp.includes(tag+"-src 'sha256-"+digest+"'"));
}
const base = JSON.parse(readFileSync(resolve(root,"examples/wake/response.json"),"utf8"));
function reference(rows,seller) {
  return JSON.parse(execFileSync("python3",["-B","-c",[
    "import sys,json",
    "from tools.refresh_clock import simulate,public_ttl,formatdate,header",
    "rows,sellers=json.load(sys.stdin)",
    "def attempt(row):",
    "    try: return simulate(row)",
    "    except ValueError: return None",
    "def offer(t,c,edges):",
    "    try: return {'example_only':{'Date':formatdate(t,usegmt=True),",
    "                 'Cache-Control':header(public_ttl(t,c,edges))}}",
    "    except ValueError: return None",
    "print(json.dumps([[attempt(r) for r in rows],[offer(*s) for s in sellers]]))"
  ].join("\n")],{cwd:root,input:JSON.stringify([rows,seller]),encoding:"utf8"}));
}
const time = base.received_ms;
const cases = [
  {age:"0"},{age:"9999999999"},{age:"29"},{age:"0010"},{cap_ms:13500},
  {date:"Wed, 01 Jan 2031 00:00:05 GMT",age:"10"},
  {control:"\tPUBLIC, Max-AGE=00030, MUST-REVALIDATE\t"},
  {control:"max-age=86400",cap_ms:86400000},
  {remaining:10000},{floor_ms:1,cap_ms:1},{floor_ms:45000},
  {now_ms:time},{until_ms:1924992030001},{remaining:0,until_ms:1},
  {date:"Tue, 01 Jan 2031 00:00:00 GMT"},{date:"Wed, 01 Jan 2031 00:00:13 GMT"},
  {received_ms:base.sent_ms-1},{now_ms:time-1},{sent_ms:0},{until_ms:4102444800001},
  {remaining:10001},{remaining:-1},{remaining:1.5},{floor_ms:0},{cap_ms:999},{cap_ms:86400001},
  ...["","-1","x","12345678901","0\n"].map(age=>({age})),
  ...["private","no-store, max-age=4","no-cache","max-age=86401","max-age=000000","max-age=+5",
      "max-age=2, max-age=3","MAX-AGE=1, Max-Age=1","max-age=1, public, private",
      "max-age=1, public, Public","max-age=1,","max-age=1\n","max-age=1"+" ".repeat(192),
      "<img src='https://invalid.example/'>"].map(control=>({control}))
].map(changes=>({...base,...changes}));
const t=1924992000;
const sellers = [[t,300,[t+30,t+60]],[t,7,[t+30,t+1,t-1]],[t,12,[t,t-1]],
  [t,10,[t+30]],[t,0,[t+1]],[0,15,[1]],[t,10,[4102444801]]];
async function run() {
  const browser = await chromium.launch({headless:true});
  try {
    const page = await browser.newPage({offline:true,serviceWorkers:"block",acceptDownloads:false});
    const errors=[];
    page.setDefaultTimeout(5000);
    page.on("console",m=>{if(m.type()==="error") errors.push(m.text());});
    page.on("pageerror",e=>errors.push(e.message));
    page.on("request",r=>{if(r.url()!==url) errors.push("external request");});
    const fit = async()=>assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
    const text = id => page.textContent("#"+id);
    async function fill(data) {
      await page.evaluate(values=>{
        for (const [k,v] of Object.entries(values)) document.getElementById(k).value=v;
        document.getElementById(Object.keys(values)[0]).dispatchEvent(new Event("input"));
      },data);
    }
    for (const width of [360,1280]) {
      await page.setViewportSize({width,height:920});
      await page.goto(url);
      await fit();
      const rows=[],seen=[],out=[];
      async function collect() {
        const bad = await page.isHidden("#results");
        assert.equal(Boolean(await text("alert")),bad);
        if (bad) {
          assert.equal(await text("json"),"");
          assert.equal(await text("utc"),"");
          seen.push(null);
        } else {
          const r = JSON.parse(await text("json"));
          const expected = r.at_ms ? new Date(r.at_ms).toISOString().replace("T"," ").replace("Z"," UTC") : "";
          assert.equal(await text("utc"),expected);
          seen.push(r);
        }
      }
      for (const mode of ["normal","floor","cap","resume","budget","expired"]) {
        await page.selectOption("#example",mode);
        const row = await page.evaluate(b=>Object.fromEntries(Object.entries(b).map(([k,v])=>{
          const value = document.getElementById(k).value;
          return [k,typeof v==="number"?Number(value):value];
        })),base);
        if (mode==="normal") assert.deepEqual(row,base);
        rows.push(row);
        await collect();
        await fit();
      }
      for (const row of cases) {
        await fill(row);
        rows.push(row);
        await collect();
      }
      await page.selectOption("#example","normal");
      await page.fill("#floor_ms","1e3");
      assert.ok(await page.isHidden("#results"));
      await page.click("#reset");
      await page.click("#results summary");
      await page.click("#merchant summary");
      assert.ok(await page.isVisible("#edges"));
      await fit();
      for (const [date,cap,edges] of sellers) {
        await fill({seller_date:date,seller_cap:cap,edges:edges.join("\n")});
        const bad=await page.isHidden("#seller_result");
        assert.equal(Boolean(await text("seller_alert")),bad);
        out.push(bad ? null : JSON.parse(await text("seller_json")));
        assert.deepEqual(JSON.parse(await text("json")),seen[0]);
        await fit();
      }
      assert.deepEqual([seen,out],reference(rows,sellers));
      await fill({edges:"1\n".repeat(10001)});
      assert.ok(await page.isHidden("#seller_result"));
      assert.deepEqual(errors,[]);
      console.log(width+" px offline, "+rows.length+" agent and "+out.length+" seller results match Python.");
    }
  } finally { await browser.close(); }
}
run().catch(e=>{console.error(e);process.exitCode=1;});
