"""Offline receipt recheck verification and optional real local Chromium service worker test."""

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FILE = ROOT / "results/measured/catch-beacon-cache.json"
PLAN = ROOT / "research/catch-beacon-cache-plan.ko.md"
MODES = ("single", "guard", "stored", "final", "validate", "retry")
# prewarm, read, cart, final
CASES = {
    "opening": "HAAA",
    "active": "AAAA",
    "replacement": "ABBB",
    "withdrawal": "AOOO",
    "over": "HHHH",
    "cartWithdraw": "AAOO",
    "cartBetter": "AABB",
    "lateWithdraw": "AAAO",
    "lateBetter": "AAAB",
    "fault": "AAAA",
    "cancel": "AAAA",
}
VALUES = {"A": 99000, "B": 97000, "H": 120000, "O": 99000}
NODE = r"""
const {chromium}=require('playwright'),http=require("node:http"),assert=require("node:assert/strict");
const source = "self.addEventListener('install',e=>e.waitUntil(self.skipWaiting()));"+
"self.addEventListener('activate',e=>e.waitUntil(self.clients.claim()));"+
"self.addEventListener('fetch',e=>e.respondWith(("+handle.toString()+")(e.request)))";
async function handle(req){
  const u=new URL(req.url),mode=u.searchParams.get('m');
  if(u.pathname!=="/offer"||!['stored','final','validate','retry'].includes(mode))return fetch(req);
  const final=req.headers.has('if-match');
  if(final&&mode!=='stored')return fetch(req);
  const cache=await caches.open("lab"),prior=await cache.match(req);
  if(prior&&['stored','final'].includes(mode))return prior;
  const headers=new Headers(req.headers);
  if(prior)headers.set("if-none-match",prior.headers.get('etag'));
  const res=await fetch(req,{headers,cache:'no-store'});
  if(prior&&res.status===304)return prior;
  if(res.status===200)await cache.put(req,res.clone());
  return res;
}
async function run({m,c,rep}){
  const suffix="?m="+m+"&c="+c+"&r="+rep;
  const read=async(stage,etag)=>{
    const headers={"X-Stage":String(stage)};
    if(etag)headers["If-Match"]=etag;
    const route=stage===2||stage===5?"/cart":"/offer";
    const res=await fetch(route+suffix,{headers,cache:"no-store",credentials:"omit"});
    return res.ok?{row:await res.json(),tag:res.headers.get("etag")}:res.status===412?null:{error:true};
  };
  const warm=await read(0);
  if(!warm)throw Error("missing warm");
  const same=(a,b)=>a&&b&&a.revision===b.revision&&a.amount===b.amount&&a.run===b.run&&a.live===b.live;
  const take=r=>r&&r.live&&r.amount<=100000;
  const seen=[];
  for(let i=0;i<(m==="retry"?2:1);i++){
    const val=await read(3*i+1);
    const r=val?.row;
    if(!r)break;
    seen.push(r.revision);
    if(!take(r))break;
    const quote=(await read(3*i+2))?.row;
    if(!same(r,quote))continue;
    if(m!=="single"){
      const proof=await read(3*i+3,val.tag);
      if(proof?.error)break;
      if(!proof||proof.tag!==val.tag||!same(quote,proof.row))continue;
    }
    if(c==="cancel")break;
    return {seen,chosen:quote}
  }
  return {seen,chosen:null}
}
async function main(){
 let trace=[],err=0;
 const h=http.createServer((req,res)=>{
  const u=new URL(req.url,"http://127.0.0.1");
  function send(status,mime,raw,tag){
    res.setHeader("Cache-Control","no-store");
    res.setHeader("Content-Type",mime);
    if(tag)res.setHeader("ETag",tag);
    res.writeHead(status);res.end(raw)
  }
  if(u.pathname==="/")return send(200,"text/html","<!doctype html><title>Cache</title>");
  if(u.pathname==="/sw.js")return send(200,"application/javascript",source);
  if(!["/cart","/offer"].includes(u.pathname))return send(404,"text/plain","");
  try{
    assert.equal(req.method,"GET");
    const {c,m,r}=Object.fromEntries(u.searchParams),step=Number(req.headers["x-stage"]);
    const row=DATA.cases[c][Math.min(3,step)],tag='"v'+row.revision+'"';
    const match=req.headers['if-match']||null,none=req.headers['if-none-match']||null;
    const status=c==="fault"&&step===3?503:match&&match!==tag?412:none===tag?304:200;
    const raw=status===200?JSON.stringify(row):"";
    trace.push([m,c,+r,u.pathname,step,status,match,none,Buffer.byteLength(raw)]);
    send(status,"application/json",raw,status<=304?tag:undefined);
  }catch(e){err++;send(500,"text/plain","")}
 });
 await new Promise(r=>h.listen(0,"127.0.0.1",r));
 const base="http://127.0.0.1:"+h.address().port;
 const browser=await chromium.launch({args:["--disable-background-networking","--disable-component-update","--no-proxy-server","--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1"]});
 const records=[];
 try{
  for(let rep=0;rep<2;rep++){
    const context=await browser.newContext({serviceWorkers:"allow"});
    const page=await context.newPage();
    page.on("request",q=>{if(!q.url().startsWith(base+"/"))err++});
    await page.goto(base+"/");
    await page.evaluate(async()=>{
      await navigator.serviceWorker.register("/sw.js");
      await navigator.serviceWorker.ready;
      if(!navigator.serviceWorker.controller)await new Promise(resolve=>navigator.serviceWorker.addEventListener("controllerchange",resolve,{once:true}))
    });
    const order=xs=>rep?[...xs].reverse():xs;
    for(const c of order(Object.keys(DATA.cases)))for(const m of order(DATA.modes)){
      trace=[];
      const reply=await page.evaluate(run,{c,m,rep});
      records.push({m,c,rep,...reply,trace});
    }
    await context.close()
  }
  assert.equal(err,0);
  console.log(JSON.stringify({version:browser.version(),records}))
 }finally{await browser.close();h.close()}
}
main().catch(e=>{console.error(e);process.exit(1)})
"""


def require(condition):
    if not condition:
        raise ValueError("Cache experiment mismatch")


def sequence(steps):
    out = []
    rev = 1
    for i, x in enumerate(steps):
        rev += int(i > 0 and steps[i - 1] != x)
        out.append({"revision": rev, "amount": VALUES[x], "run": x, "live": x != "O"})
    return out


def encode(data):
    return json.dumps(data, separators=(",", ":"))


def sources():
    return {
        str(f.relative_to(ROOT)): hashlib.sha256(f.read_bytes()).hexdigest()
        for f in (Path(__file__), PLAN)
    }


def observe():
    payload = {"modes": MODES, "cases": {c: sequence(s) for c, s in CASES.items()}}
    script = "const DATA=" + encode(payload) + ";\n" + NODE
    env = dict(os.environ)
    default = (
        Path.home()
        / ".cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules"
    )
    if not env.get("NODE_PATH") and (default / "playwright").is_dir():
        env["NODE_PATH"] = str(default)
    result = subprocess.check_output(
        ["node", "-"], input=script.encode(), cwd=ROOT, env=env, timeout=60
    )
    return {"sources": sources(), **json.loads(result)}


def tag(entry):
    return '"v' + str(entry["revision"]) + '"'


def reference(c, m, rep):
    rows = sequence(CASES[c])
    trace = []
    seen = []
    cache = rows[0]

    def contact(index, status=200, match=None, none=None):
        row = rows[min(index, 3)]
        count = len(encode(row)) if status == 200 else 0
        trace.append(
            [
                m,
                c,
                rep,
                "/cart" if index in (2, 5) else "/offer",
                index,
                status,
                match,
                none,
                count,
            ]
        )

    contact(0)
    chosen = None
    for read in (1, 4) if m == "retry" else (1,):
        current = rows[min(read, 3)]
        if m in ("single", "guard"):
            contact(read)
            cache = current
        elif m in ("validate", "retry"):
            contact(read, 304 if cache == current else 200, none=tag(cache))
            cache = current
        seen.append(cache["revision"])
        if not cache["live"] or cache["amount"] > 100000:
            break
        contact(read + 1)
        if rows[min(read + 1, 3)] != cache:
            continue
        if m not in ("single", "stored"):
            status = 503 if c == "fault" else 200 if rows[-1] == cache else 412
            contact(read + 2, status, match=tag(cache))
            if status == 503:
                break
            if status == 412:
                continue
        if c != "cancel":
            chosen = cache
        break
    return {"c": c, "m": m, "rep": rep, "seen": seen, "chosen": chosen, "trace": trace}


def verify(obj):
    require(
        set(obj) == {"version", "records", "sources"} and obj["sources"] == sources()
    )
    require(
        len(obj["version"].split(".")) == 4
        and all(v.isdigit() for v in obj["version"].split("."))
    )
    entries = [(c, m) for c in CASES for m in MODES]
    order = [(*t, rep) for rep, seq in enumerate((entries, entries[::-1])) for t in seq]
    tallies = {
        m: dict.fromkeys(
            (
                "wanted",
                "hits",
                "miss",
                "wrong",
                "origin",
                "carts",
                "bytes",
                "s304",
                "s412",
                "s503",
            ),
            0,
        )
        for m in MODES
    }
    for rec, (c, m, rep) in zip(obj["records"], order, strict=True):
        expected = reference(c, m, rep)
        require(json.dumps(rec, sort_keys=True) == json.dumps(expected, sort_keys=True))
        if rep:
            continue
        tally = tallies[m]
        target = sequence(CASES[c])[-1]
        wanted = target["live"] and target["amount"] <= 100000 and c != "cancel"
        shown = rec["chosen"]
        good = wanted and shown == target
        tally["wanted"] += int(wanted)
        tally["hits"] += int(good)
        tally["miss"] += int(wanted and not good)
        tally["wrong"] += int(shown is not None and not good)
        for event in rec["trace"][1:]:
            route, stage, status, _, _, size = event[3:]
            require(stage > 0)
            tally["origin"] += 1
            tally["carts"] += int(route == "/cart")
            tally["bytes"] += size
            if status != 200:
                tally["s" + str(status)] += 1
    return tallies


def main():
    require(sys.argv[1:] in ([], ["--measure"], ["--replay"]))
    if sys.argv[1:]:
        observed = observe()
        summary = verify(observed)
        if sys.argv[1] == "--measure":
            with FILE.open("x") as out:
                print(encode(observed), file=out)
        else:
            reference_data = json.loads(FILE.read_bytes())
            require(observed["records"] == reference_data["records"])
    obj = json.loads(FILE.read_bytes())
    summary = verify(obj)
    print(obj["version"], summary)


if __name__ == "__main__":
    main()
