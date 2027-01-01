"""Real OpenClaw traces plus package checks with synthetic profiles."""

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from optional import catch_renew_freshgroup_host as host
from optional import skill_openclaw


class Sessions(unittest.TestCase):
    def test_decisions_are_identical_but_private(self):
        doc = host.read()
        trace = doc["host"]
        self.assertNotIn("token", json.dumps(doc))
        self.assertEqual(trace["sessions"], 4)
        self.assertEqual(trace["publicFields"], ["at", "scope", "seq", "zone"])
        reads = [
            path[phase]
            for path in (trace["direct"], trace["shared"], *trace["cases"].values())
            for phase in ("first", "next")
            if phase in path
        ]
        self.assertEqual(sum(r["anonymous"] for r in reads), 35)
        self.assertTrue(all(r["anonymous"] == len(r["calls"]) for r in reads))
        direct = trace["direct"]["first"]
        shared = trace["shared"]["first"]
        self.assertEqual(len(direct["calls"]), 12)
        self.assertEqual(shared["calls"], [host.KEY])
        for key in ("outcomes", "shown", "pending", "reads"):
            self.assertEqual(direct[key], shared[key])
        self.assertEqual(shared["reads"], 20)
        self.assertEqual(len(shared["shown"]), 8)
        self.assertIn("1A=200000", shared["shown"])
        self.assertIn("2A/rejected/none", shared["outcomes"])
        self.assertIn("3C/rejected/none", shared["outcomes"])
        self.assertIn("4E/rejected/none", shared["outcomes"])
        self.assertFalse(trace["shared"]["next"]["calls"])
        self.assertFalse(trace["shared"]["next"]["shown"])

    def test_public_splits_drift_and_failures(self):
        scenarios = host.read()["host"]["cases"]
        self.assertEqual(len(scenarios), 15)
        for key in ("zone", "scope", "time", "seq"):
            self.assertEqual(len(set(scenarios[key]["first"]["calls"])), 2)
        for key in ("failure", "timeout", "drift"):
            self.assertFalse(scenarios[key]["first"]["shown"])
            self.assertEqual(scenarios[key]["first"]["pending"], ["1A", "3A"])
            self.assertEqual(len(scenarios[key]["next"]["calls"]), 1)
        self.assertEqual(scenarios["timeout"]["discarded"], 1)
        self.assertEqual(scenarios["timeout"]["next"]["shown"], [host.A, host.B])
        self.assertFalse(scenarios["drift"]["next"]["shown"])
        for key in ("withdraw", "cancel", "late", "budget"):
            self.assertEqual(scenarios[key]["first"]["shown"], [host.B])
        self.assertEqual(scenarios["duplicate"]["first"]["shown"], [host.A, host.B])
        self.assertFalse(scenarios["expired"]["first"]["calls"])
        for key in ("extra", "wrongZone"):
            self.assertFalse(scenarios[key]["first"]["shown"])

    def test_detect_modified_trace(self):
        for path, value in (
            (("host", "sent"), False),
            (("host", "interfaces"), ["lo", "eth0"]),
            (("host", "publicFields"), ["at", "scope", "seq", "zone", "user"]),
            (("host", "direct", "first", "calls"), [host.KEY]),
            (("host", "shared", "first", "anonymous"), 0),
            (("host", "shared", "first", "shown", 0), "2A=200000"),
            (("host", "shared", "first", "outcomes", 0), "1A/rejected/none"),
            (("host", "shared", "next", "shown"), [host.A]),
            (("host", "cases", "cancel", "first", "shown"), []),
            (("host", "cases", "withdraw", "first", "shown"), [host.A, host.B]),
            (("host", "cases", "timeout", "discarded"), 0),
            (("host", "cases", "drift", "next", "calls"), [host.KEY]),
            (("host", "cases", "zone", "first", "calls"), [host.KEY]),
            (("host", "cases", "duplicate", "first", "reads"), 4),
            (("sources", "tools/offerwatch_renew_freshgroup_openclaw.cjs"), "wrong"),
            (("summary", "merged_requests"), 0),
        ):
            doc = host.read()
            obj = doc
            for key in path[:-1]:
                obj = obj[key]
            obj[path[-1]] = value
            with self.subTest(path=path), self.assertRaises(ValueError):
                host.verify(doc)

    def test_readonly_isolated_launch(self):
        with tempfile.TemporaryDirectory() as root:
            base = Path(root).resolve()
            paths = {
                "node": base / "node",
                "bwrap": base / "bwrap",
                "openclaw": base / "openclaw" / "openclaw.mjs",
            }
            paths["openclaw"].parent.mkdir()
            for path in paths.values():
                path.touch()
            with patch.object(skill_openclaw, "installed", paths.__getitem__):
                cmd = host.sandbox()
            self.assertNotIn("--bind", cmd)
            for flag in (
                "--clearenv",
                "--unshare-net",
                "--unshare-pid",
                "--unshare-ipc",
            ):
                self.assertIn(flag, cmd)
            mounts = {
                cmd[i + 2]: cmd[i + 1]
                for i, flag in enumerate(cmd)
                if flag == "--ro-bind"
            }
            self.assertEqual(mounts["/lab/worker.cjs"], host.WORKER)
            for name, path in host.APPS.items():
                self.assertEqual(mounts["/lab/" + name], path)
            self.assertNotIn("freshgroup.cjs", host.host.APPS)


COMMON = r"""
const assert=require("node:assert/strict");
const {AsyncLocalStorage}=require("node:async_hooks");
const ctx=new AsyncLocalStorage();
const runtime=buyer=>({async readResource(name,uri){
  assert.equal(name,buyer);
  assert.equal(uri,q.uri);
  if(ctx.getStore()!==undefined)assert.equal(ctx.getStore(),buyer);
  const text=JSON.stringify({state:"ready",items:[{sku:"OW-A"}]});
  return {contents:[{uri,mimeType:"application/json",text}]};
}});
"""

GUIDE = r"""
const present=fg.present;
fg.present=(...args)=>ctx.run(args.at(-1).name,()=>present(...args));
const shown=[];
const log=console.log;
console.log=(id,sku,want,total)=>{
  assert.equal(ctx.getStore(),id);
  shown.push([id,sku,want,total]);
};
demo(runtime("first"),runtime("second")).then(summary=>{
  assert.deepEqual(summary,{reads:1,states:["won","rejected"]});
  assert.deepEqual(shown,[["first","OW-A",2,200000]]);
  log(JSON.stringify({passed:true}));
}).catch(error=>{console.error(error);process.exit(1);});
"""

PACKAGE = r"""
const q=require("./queueonce.cjs"),fg=require("./freshgroup.cjs");
const fs=require("node:fs");
const opts={python:process.argv[1],name:"first",ttlMs:2400,timeoutMs:5000};
const rt=runtime("first"),file="w.json",db="queue.sqlite",item={sku:"OW-A",event:"sale7"};
const start=Date.now();
const registration={sku:item.sku,state:"active",receivedAt:start,until:start+60000,cost:10,hint:{reviewAt:start}};
fs.writeFileSync(file,JSON.stringify({format:"OfferWatch-Recheck-1",watches:[registration]}));
const rows=["OW-A","OW-B"].map(sku=>({sku,unit:98000,shipping:4000,fee:0,stock:3,held:1,promo:true}));
const heads=()=>({scope:"seller",zone:"north",seq:11,at:Date.now()});
let calls=0,view,mode,seen=0,cancelled=0,abort;
const source=fg.create(async(head,signal)=>{
  assert.equal(ctx.getStore(),undefined);
  assert.deepEqual(Object.keys(head).sort(),["at","scope","seq","zone"]);
  assert.ok(Object.isFrozen(head));
  calls++;
  const data={head:{...head},items:structuredClone(rows)};
  if(mode==="order")data.items.reverse();
  if(mode==="extra")data.items[0].account="private";
  if(mode==="missing")data.items.pop();
  if(mode==="full")data.items[1].held=4;
  if(mode==="string")data.items[1].promo="no";
  if(mode==="badhead")data.head.seq=12;
  if(mode==="oversize")data.items[0].unit=1e9;
  if(mode==="abort"){
    signal.addEventListener("abort",()=>{
      assert.equal(ctx.getStore(),undefined);
      cancelled++;
    },{once:true});
    setImmediate(()=>ctx.run("first",()=>abort.abort()));
    return new Promise(()=>{});
  }
  return data;
});
const hooks={
  current(){
    assert.equal(ctx.getStore(),"first");
    return view;
  },
  onDisplay(req,quote){
    assert.equal(ctx.getStore(),"first");
    seen++;
    assert.equal(req.sku,item.sku);
    assert.deepEqual(quote,{want:2,total:200000});
    assert.ok(Object.isFrozen(quote));
  }
};
function attempt(){
  return ctx.run("first",()=>fg.present(rt,file,db,item,source,hooks,{...opts,signal:abort?.signal}));
}
function profile(){
  return {...item,guard:"guard",head:heads(),skus:rows.map(r=>r.sku),eligible:true,want:2,cap:200000};
}
async function exercise(){
  assert.throws(()=>fg.create(()=>null,{timeoutMs:3001}));
  assert.throws(()=>fg.create(()=>null,{maxPending:0}));
  assert.throws(()=>fg.create(null));
  let stage=await q.stage(rt,file,db,{...item,receivedAt:start},()=>"accept",opts);
  assert.equal(stage.state,"queued");
  for(const bad of [
    {want:"2"},{cap:0},{event:"other"},{eligible:"true"},
    {skus:["OW-A","ow-a"]},{head:{...heads(),guest:"device"}},{head:{...heads(),at:start-5000}}
  ]){
    view={...profile(),...bad};
    assert.equal((await attempt()).state,"retry");
  }
  assert.equal(calls,0);
  for(const bad of ["order","extra","missing","full","string","badhead","oversize"]){
    mode=bad;view=profile();
    assert.equal((await attempt()).state,"retry");
  }
  assert.equal(calls,7);
  assert.equal(seen,0);
  mode="good";view=profile();
  const ready=await attempt();
  assert.equal(ready.display,"returned");
  assert.equal(seen,1);
  assert.equal((await attempt()).state,"done");
  assert.equal(calls,8);
  assert.equal(seen,1);

  registration.receivedAt=Date.now();registration.hint.reviewAt=registration.receivedAt;
  item.event="new";
  fs.writeFileSync(file,JSON.stringify({format:"OfferWatch-Recheck-1",watches:[registration]}));
  stage=await q.stage(rt,file,db,{...item,receivedAt:registration.receivedAt},()=>"accept",opts);
  assert.equal(stage.state,"queued");
  // Reuse the same public key after a successful read. There must be no
  // completed cache entry, so the new loader runs and can be cancelled.
  abort=new AbortController();mode="abort";view={...view,event:item.event};
  assert.equal((await attempt()).state,"cancelled");
  await new Promise(resolve=>setImmediate(resolve));
  assert.equal(calls,9);
  assert.equal(cancelled,1);
  assert.equal(seen,1);
  console.log(JSON.stringify({passed:true}));
}
exercise().catch(error=>{console.error(error);process.exit(1);});
"""


@unittest.skipUnless(sys.platform == "linux", "Linux device")
class Kit(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        for name, path in host.APPS.items():
            shutil.copyfile(path, self.root / name)

    def run_script(self, script):
        output = subprocess.check_output(
            ["node", "-e", COMMON + script, sys.executable], cwd=self.root, timeout=30
        )
        self.assertEqual(json.loads(output), {"passed": True})

    def test_invalid_public_data_never_reaches_private_sink(self):
        self.run_script(PACKAGE)

    @unittest.skipUnless(
        Path("/usr/bin/python3").exists(), "Guide uses /usr/bin/python3"
    )
    def test_guide_separate_async_contexts(self):
        guide = (host.ROOT / "pilot/renew-freshgroup-agent.ko.md").read_text(
            encoding="utf-8"
        )
        sample = guide.split("```js\n", 1)[1].split("```", 1)[0]
        self.assertIn("reads++;", sample)
        sample = sample.replace(
            "reads++;", "assert.equal(ctx.getStore(),undefined); reads++;"
        )
        for user in ("first", "second"):
            folder = self.root / "fresh-demo" / user
            folder.mkdir(parents=True, mode=0o700)
            example = subprocess.check_output(
                ["/usr/bin/python3", "-I", "-B", "-S", "agent.py", "example"],
                cwd=self.root,
                timeout=5,
            )
            (folder / "w.json").write_bytes(example)
        self.run_script(sample + GUIDE)
