"""Compare captured sessions and exercise the packaged adapter with an isolated local DB."""

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from optional import catch_renew_changepass_host as host
from optional import skill_openclaw


class Sessions(unittest.TestCase):
    def test_complete_history_catches_temporary_unavailability(self):
        doc = host.read()
        self.assertNotIn("token", json.dumps(doc))
        data = doc["host"]
        self.assertEqual(data["sessions"], 3)
        comparison = data["comparison"]
        self.assertEqual(comparison["mask"], "8000000000000004")
        self.assertEqual(comparison["endpoint"], ["OW-03"])
        self.assertEqual([n for _, n in comparison["history"]], [3, 2, 3, 3])
        direct, filtered = comparison["direct"], comparison["filtered"]
        self.assertEqual(len(direct["live"]), 32)
        self.assertEqual(filtered["live"], ["OW-03", "OW-64"])
        self.assertEqual(len(filtered["reused"]), 30)
        self.assertEqual(len(filtered["shown"]), 31)
        self.assertEqual(filtered["shown"], direct["shown"])
        self.assertEqual(filtered["rejected"], direct["rejected"])
        self.assertEqual(filtered["reads"], direct["reads"])
        self.assertEqual(filtered["reads"], 63)
        self.assertEqual(filtered["snapshots"], 65)
        self.assertEqual(sorted(filtered["reused"] + filtered["live"]), direct["live"])

    def test_seller_and_private_conditions(self):
        cases = host.read()["host"]["cases"]
        for name in ("scope", "missing", "gap", "dishonest"):
            self.assertEqual(cases[name]["plan"], ["fallback", 0])
        for name in ("drift", "private", "delay", "noReceipt"):
            self.assertEqual(cases[name]["plan"], ["matched", 1])
            self.assertEqual(cases[name]["first"][0], "live")
        self.assertEqual(cases["noReceipt"]["first"][2:5], ["won", "returned", 1])
        self.assertEqual(cases["dishonest"]["untrustedReuse"], ["OW-01"])
        self.assertGreaterEqual(cases["delay"]["age"], 3000)
        self.assertEqual(cases["during"]["first"][2], "retry")
        self.assertEqual(cases["during"]["next"][2], "rejected")
        self.assertEqual(cases["revoke"]["first"][2], "stale")
        self.assertEqual(cases["late"]["first"][2:5], ["won", "skipped", 0])
        self.assertEqual(cases["late"]["next"][2], "done")

    def test_modified_record_is_rejected(self):
        for path, value in (
            (("host", "sent"), False),
            (("host", "interfaces"), ["lo", "eth0"]),
            (("host", "initial", "checks"), 32),
            (("host", "comparison", "mask"), "0000000000000004"),
            (("host", "comparison", "history", 1, 1), 3),
            (("host", "comparison", "filtered", "shown", 1), "OW-03"),
            (("host", "comparison", "filtered", "live"), ["OW-03"]),
            (("host", "comparison", "filtered", "reads"), 32),
            (("host", "comparison", "direct", "elapsed"), -1),
            (("host", "cases", "delay", "age"), 2999),
            (("host", "cases", "late", "first", 3), "returned"),
            (("host", "cases", "during", "first", 2), "won"),
            (("host", "cases", "private", "first", 0), "reuse"),
            (("host", "cases", "dishonest", "untrustedReuse"), []),
            (("sources", "tools/offerwatch_renew_changepass.py"), "wrong"),
            (("summary", "filtered_live"), 1),
        ):
            doc = host.read()
            obj = doc
            for part in path[:-1]:
                obj = obj[part]
            obj[path[-1]] = value
            with self.subTest(path=path), self.assertRaises(ValueError):
                host.verify(doc)

    def test_private_mounts_and_no_gateway(self):
        self.assertNotIn("shared.cjs", host.APPS)
        self.assertIn("queueonce.cjs", host.APPS)
        self.assertIn("changepass.cjs", host.APPS)
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            paths = {
                "openclaw": base / "openclaw" / "openclaw.mjs",
                "node": base / "node",
                "bwrap": base / "bwrap",
            }
            paths["openclaw"].parent.mkdir()
            for path in paths.values():
                path.touch()
            with patch.object(skill_openclaw, "installed", paths.__getitem__):
                cmd = host.sandbox()
            for flag in (
                "--clearenv",
                "--unshare-net",
                "--unshare-pid",
                "--unshare-ipc",
            ):
                self.assertIn(flag, cmd)
            self.assertNotIn("--bind", cmd)
            mounts = {
                cmd[i + 2]: cmd[i + 1]
                for i, flag in enumerate(cmd)
                if flag == "--ro-bind"
            }
            self.assertEqual(mounts["/lab/worker.cjs"], host.WORKER)
            for name, path in host.APPS.items():
                self.assertEqual(mounts["/lab/" + name], path)
            self.assertNotIn("change.py", host.host.APPS)


RUNTIME = r"""
const assert=require("node:assert/strict");
const runtime={async readResource(name,uri){
  assert.equal(name,"prices");
  assert.equal(uri,q.uri);
  const text=JSON.stringify({state:"ready",items:[{sku:"OW-A"}]});
  return {contents:[{uri,mimeType:"application/json",text}]};
}};
"""

ADAPTER = r"""
const cp=require("./changepass.cjs");
const q=require("./queueonce.cjs");
const fs=require("node:fs");
const opts={python:process.argv[1],ttlMs:2000,timeoutMs:6000};
const file="w.json", db="queue.sqlite", sku="OW-A", guard="buyer-7";
const input=()=>{
  const now=Date.now();
  const base={scope:"public-board",seq:11,at:now-100,until:now+60000,skus:[sku,"OW-B"]};
  const head={scope:base.scope,seq:12,at:now};
  const signal={scope:base.scope,from:11,to:12,through:now,bits:"2",complete:true};
  return {base,head,signal,watch:[sku]};
};
async function test(){
  const held={state:"hold",reuse:[],verify:[],why:"invalid"};
  const good=input();
  const untouched=await cp.plan(good,opts);
  assert.deepEqual(untouched,{state:"ready",reuse:[sku],verify:[],why:"matched"});
  assert.ok(Object.isFrozen(untouched));
  assert.throws(()=>untouched.reuse.push("OW-B"));
  assert.deepEqual(await cp.plan({...good,signal:null},opts),
    {state:"ready",reuse:[],verify:[sku],why:"fallback"});
  const abort=new AbortController(); abort.abort();
  assert.deepEqual(await cp.plan(good,{...opts,signal:abort.signal}),held);
  const cycle={};cycle.circular=cycle;
  for (const invalid of [
    null,cycle,{},undefined,{...good,watch:[sku,"ow-a"]},
    {...good,extra:"x".repeat(65536)},{...good,watch:["a/b"]}
  ]) assert.deepEqual(await cp.plan(invalid,opts),held);
  // A serialized answer alone must never authorize a reused check.
  const item={sku,event:"event-a"};
  for(const invalid of [structuredClone(untouched),held,null]){
    const result=await cp.present(runtime,file,db,item,invalid,{},opts);
    assert.equal(result.state,"hold");
  }
  assert.ok(!fs.existsSync(db));
  for(const mode of ["ticket","event","scope","order","guard","moved","missing","withdraw","last","clean"]){
    const {base,head,signal,watch}=input();
    const receivedAt=Date.now(),event=mode+"-sale";
    const row={sku,state:"active",receivedAt,until:receivedAt+60000,cost:10,hint:{reviewAt:receivedAt}};
    fs.writeFileSync(file,JSON.stringify({format:"OfferWatch-Recheck-1",watches:[row]}));
    const first=await q.stage(runtime,file,db,{sku,event,receivedAt},()=>"accept",opts);
    assert.equal(first.state,"queued");
    const plan=await cp.plan({base,head,signal,watch},opts);
    let approved=structuredClone({sku,event,receivedAt,base,guard});
    const latest=structuredClone(head);
    if(mode==="ticket")approved.receivedAt--;
    if(mode==="event")approved.event="different";
    if(mode==="scope")approved.base.scope="different";
    if(mode==="order")approved.base.skus.reverse();
    if(mode==="guard")approved.guard="other-buyer";
    if(mode==="moved")latest.seq++;
    if(mode==="missing")approved=null;
    let snapshots=0,shows=0,calls=0;
    const result=await cp.present(runtime,file,db,{sku,event},plan,{
      current(){
        snapshots++;
        if(mode==="withdraw")return null;
        if(mode==="last"&&snapshots>1)latest.seq++;
        return {approved,head:latest,guard};
      },
      verify(){calls++;return "reject";},
      onDisplay(){shows++;}
    },opts);
    assert.equal(result.liveCalls,calls);
    assert.ok(!JSON.stringify(result).includes("buyer-7"));
    if(mode==="withdraw"){
      assert.deepEqual([result.state,calls,shows],["retry",0,0]);
    }else if(mode==="last"||mode==="clean"){
      assert.equal(result.route,"reuse");
      assert.equal(result.state,"won");
      assert.equal(calls,0);
      assert.equal(shows,mode==="clean"?1:0);
      assert.equal(result.display,mode==="clean"?"returned":"skipped");
    }else{
      assert.deepEqual([result.route,result.state,calls,shows],["live","rejected",1,0]);
    }
  }
  console.log(JSON.stringify({passed:true}));
}
test().catch(err=>{console.error(err);process.exit(1);});
"""

DEMO = r"""
const log=console.log;
const shown=[];
console.log=(label,sku)=>shown.push(sku);
demo(runtime,runtime).then(result=>{
  assert.equal(result.route,process.argv[1]);
  assert.equal(result.liveCalls,Number(result.route==="live"));
  assert.equal(result.state,"won");
  assert.equal(result.display,"returned");
  assert.deepEqual(shown,["OW-A"]);
  log(JSON.stringify({passed:true}));
}).catch(error=>{console.error(error);process.exit(1);});
"""


@unittest.skipUnless(sys.platform == "linux", "Linux device")
class Kit(unittest.TestCase):
    def folder(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name).resolve()
        for name, path in host.APPS.items():
            shutil.copyfile(path, root / name)
        return root

    def exercise(self, folder, script, arg):
        raw = subprocess.check_output(
            ["node", "-e", script, arg], cwd=folder, timeout=30
        )
        self.assertEqual(json.loads(raw), {"passed": True})

    def test_local_proof_binding_and_last_moment_changes(self):
        self.exercise(self.folder(), RUNTIME + ADAPTER, sys.executable)

    @unittest.skipUnless(
        Path("/usr/bin/python3").exists(), "Guide uses /usr/bin/python3"
    )
    def test_guide_covers_both_routes(self):
        doc = (host.ROOT / "pilot/renew-changepass-agent.ko.md").read_text(
            encoding="utf-8"
        )
        code = doc.split("```js\n", 1)[1].split("```", 1)[0]
        for bits, route in (("4", "reuse"), ("5", "live")):
            with self.subTest(bits=bits):
                root = self.folder()
                example = subprocess.check_output(
                    ["/usr/bin/python3", "-I", "-B", "-S", "agent.py", "example"],
                    cwd=root,
                    timeout=5,
                )
                (root / "change-demo").mkdir(mode=0o700)
                (root / "change-demo/w.json").write_bytes(example)
                sample = code.replace('bits: "4"', f'bits: "{bits}"')
                self.exercise(root, sample + RUNTIME + DEMO, route)
