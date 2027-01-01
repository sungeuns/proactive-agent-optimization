"""Captured QueueOnce path plus the distributable CLI and adapter in a fresh folder."""

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from optional import catch_renew_queueonce_host as host
from optional import skill_openclaw


class Sessions(unittest.TestCase):
    def test_two_readers_one_final_verification_and_callback(self):
        doc = host.read()
        data, result = doc["host"], doc["summary"]
        self.assertNotIn("token", json.dumps(doc))
        self.assertEqual(data["sessions"], 3)
        self.assertEqual(data["interrupted"]["outcome"][0], "queued")
        self.assertFalse(data["interrupted"]["displayed"])
        self.assertEqual(data["interrupted"]["code"], 75)
        self.assertEqual(result["race_listed"], 2)
        self.assertEqual(result["race_verifications"], 1)
        self.assertEqual(result["race_grants"], 1)
        self.assertEqual(result["race_callbacks"], 1)
        self.assertEqual(result["race_waits"], 1)
        self.assertEqual(data["race"]["after"], [])
        self.assertEqual(data["spent"]["outcome"], ["done", 1, 0, 0, "none"])
        self.assertEqual(data["displays"], ["OW-A", "OW-C"])

    def test_stale_repriced_and_consumed_grants(self):
        data = host.read()["host"]
        for key, verdict, display in (
            ("withdraw", "stale", "none"),
            ("changedCost", "stale", "none"),
            ("fee", "rejected", "none"),
            ("promo", "rejected", "none"),
            ("afterCommit", "won", "skipped"),
            ("failedDisplay", "won", "unconfirmed"),
        ):
            final = data[key]["final"]
            with self.subTest(key=key):
                self.assertEqual(final["outcome"][0], verdict)
                self.assertEqual(final["outcome"][-1], display)
                self.assertFalse(data[key]["after"])
        self.assertEqual(data["fee"]["newerDisplay"]["sinks"], ["OW-C"])
        self.assertEqual(data["afterCommit"]["final"]["reads"], 2)
        self.assertFalse(data["afterCommit"]["final"]["sinks"])
        self.assertEqual(data["failedDisplay"]["final"]["sinks"], ["OW-H"])
        for phase in ("fee", "afterCommit", "failedDisplay"):
            self.assertEqual(data[phase]["replay"]["outcome"][0], "done")
            self.assertEqual(data[phase]["replay"]["sinks"], [])
        self.assertTrue(data["expiry"]["aborted"])
        self.assertLess(data["expiry"]["requested"], 1800)
        self.assertGreaterEqual(data["expiry"]["completed"], 1800)
        self.assertEqual(data["expiry"]["outcome"][0], "timeout")

    def test_detect_tampering(self):
        for path, value in (
            (("host", "interrupted", "code"), 0),
            (("host", "interrupted", "displayed"), True),
            (("host", "interrupted", "reads", 0, 0), 699),
            (("host", "race", "snapshots", 1, 0, "token"), "bad"),
            (("host", "race", "runs", 0, "verification", 0, 1), 600),
            (("host", "race", "runs", 1, "sinks"), [600]),
            (("host", "race", "runs", 1, "outcome", 2), 0),
            (("host", "fee", "final", "checks", 0, 0), 292000),
            (("host", "afterCommit", "final", "outcome", 4), "returned"),
            (("host", "failedDisplay", "replay", "sinks"), ["OW-H"]),
            (("host", "expiry", "aborted"), False),
            (("host", "expiry", "completed"), 1799),
            (("host", "interfaces"), ["lo", "eth0"]),
            (("host", "sent"), False),
            (("sources", "tools/offerwatch_renew_queueonce.py"), "wrong"),
            (("summary", "race_callbacks"), 2),
        ):
            doc = host.read()
            target = doc
            for key in path[:-1]:
                target = target[key]
            target[path[-1]] = value
            with self.subTest(path=path), self.assertRaises(ValueError):
                host.verify(doc)

    def test_private_home_without_network_or_old_adapter(self):
        self.assertNotIn("shared.cjs", host.APPS)
        self.assertNotIn("inbox.py", host.APPS)
        self.assertIn("queueonce.cjs", host.APPS)
        self.assertIn("dispatch.py", host.APPS)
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
            self.assertNotIn("queueonce.cjs", host.host.APPS)


# The local resource replies are deterministic stubs here. All queue operations
# run the stand-alone Python entrypoint against a real, private SQLite database.
ADAPTER = r"""
const fs = require("node:fs");
const assert = require("node:assert/strict");
const path = require("node:path");
const {execFile} = require("node:child_process");
const q=require("./queueonce.cjs");
const file=path.resolve("w.json"), db=path.resolve("queue.sqlite");
const opt={python:process.argv[1],ttlMs:2000,timeoutMs:6000,waitMs:1000};
const key={sku:"OW-A",event:"H7"};
const now=Date.now();
const request={...key,receivedAt:now};
const row={sku:key.sku,state:"active",receivedAt:now,until:now+60000,cost:50,hint:{reviewAt:now}};
const raw=JSON.stringify({format:"OfferWatch-Recheck-1",watches:[row]});
fs.writeFileSync(file,raw);
const body={state:"ready",items:[{sku:key.sku}]};
function resource(make) {
  return {async readResource(name,uri){
    assert.equal(uri,q.uri);
    return {contents:[{uri,mimeType:"application/json",text:JSON.stringify(make())}]};
  }};
}
const rt=resource(()=>body);
const good=()=>"accept";
const stage=(change={},verify=good)=>q.stage(rt,file,db,{...request,...change},verify,opt);
const shown=[];
const show=req=>{assert.deepEqual(Object.keys(req).sort(),["event","signal","sku","until"]);shown.push(req.sku);};
const run=(item,verify=good,display=show,options={},runtime=rt)=>
  q.present(runtime,file,db,item,verify,display,{...opt,...options});
async function check() {
  const held={state:"hold",items:[]};
  assert.deepEqual(await q.pending(file,db,opt),held);
  assert.ok(!fs.existsSync(db));
  await assert.rejects(stage({event:"/bad"}));
  await assert.rejects(stage({receivedAt:undefined}));
  await assert.rejects(run(request));
  await assert.rejects(run(key,good,null));
  await assert.rejects(run(key,good,show,{ttlMs:49}));
  const wrong=await stage({receivedAt:now-1});
  assert.equal(wrong.state,"hold");assert.equal(wrong.checks,0);
  const initial=await stage();
  assert.equal(initial.state,"queued");assert.equal(initial.display,"none");
  assert.ok(!JSON.stringify(initial).includes("token"));
  assert.equal((await stage()).state,"done");
  assert.equal((await stage({event:"another"})).state,"hold");
  assert.deepEqual(await q.pending(file,db,opt),{state:"ready",items:[key]});
  for(const mismatch of [{...key,event:"other"},{...key,sku:"OW-Z"}]){
    const result=await run(mismatch);
    assert.equal(result.checks,0);
    assert.ok(["hold","stale"].includes(result.state));
  }
  const malformed=resource(()=>({...body,token:"extra"}));
  assert.equal((await run(key,good,show,{},malformed)).state,"hold");
  const hung={readResource:()=>new Promise(()=>{})};
  assert.equal((await run(key,good,show,{timeoutMs:40},hung)).state,"timeout");
  const cancelled=new AbortController();cancelled.abort();
  assert.equal((await run(key,good,show,{signal:cancelled.signal})).state,"cancelled");
  assert.equal((await run(key,()=>"retry")).state,"retry");
  assert.deepEqual(shown,[]);

  // When the owner never completes, an overlapping presenter can take over
  // after expiration. Only the latter may call the local sink.
  let began,old;
  const started=new Promise(resolve=>{began=resolve;});
  const stuck=run(key,req=>{old=req;began();return new Promise(()=>{});},show,{ttlMs:700});
  await started;
  const pending=await q.pending(file,db,opt);
  assert.deepEqual(pending.items,[key]);
  let takeoverAt;
  const successor=run(key,()=>{takeoverAt=Date.now();return "accept";});
  const [a,b]=await Promise.all([stuck,successor]);
  assert.equal(a.state,"timeout");assert.ok(old.signal.aborted);
  assert.ok(takeoverAt>=old.until);
  assert.equal(b.state,"won");assert.equal(b.display,"returned");
  assert.ok(b.waits>=1);
  assert.deepEqual(shown,[key.sku]);
  assert.deepEqual(await q.pending(file,db,opt),{state:"ready",items:[]});
  assert.equal((await run(key)).state,"done");assert.deepEqual(shown,[key.sku]);
  assert.equal(fs.readFileSync(file,"utf8"),raw);

  // A OneCheck DB must remain untouched, with no implicit migration.
  const previous=path.resolve("old.sqlite");
  const claim=await new Promise((resolve,reject)=>{
    const child=execFile(opt.python,["-I","-B","-S","share.py",previous,file],
       {env:{},timeout:5000},(err,out)=>err?reject(err):resolve(out));
    child.stdin.end(JSON.stringify({op:"claim",...request,ttl:1000})+"\n");
  });
  assert.equal(JSON.parse(claim).state,"owner");
  const original=fs.readFileSync(previous);
  assert.deepEqual(await q.pending(file,previous,opt),held);
  assert.equal((await q.stage(rt,file,previous,request,good,opt)).state,"hold");
  assert.deepEqual(fs.readFileSync(previous),original);
  console.log(JSON.stringify({passed:true}));
}
check().catch(err=>{console.error(err);process.exit(1);});
"""

DEMO = r"""
const assert=require('node:assert/strict');
const runtime={async readResource(name,uri){
  assert.equal(name,'prices'); assert.equal(uri,q.uri);
  const text=JSON.stringify({state:'ready',items:[{sku:'OW-A'}]});
  return {contents:[{uri,mimeType:'application/json',text}]};
}};
(async()=>{
 const results=[];
 const log=console.log;
 const controller=new AbortController();
 console.log=(label,value)=>{results.push(value); if(value==="queued")controller.abort();};
 await runChecker(runtime,controller.signal);
 const first=await refreshScreen(runtime);
 const second=await refreshScreen(runtime);
 assert.equal(first.outcomes[0].state,"won");assert.equal(first.outcomes[0].display,"returned");
 assert.deepEqual(second,{state:'ready',outcomes:[]});
 assert.deepEqual(results,["queued","OW-A"]);
 log(JSON.stringify({passed:true}));
})().catch(err=>{console.error(err);process.exit(1);});
"""


@unittest.skipUnless(sys.platform == "linux", "Linux device")
class Kit(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        for name, path in host.APPS.items():
            shutil.copyfile(path, self.root / name)

    def exercise(self, script):
        raw = subprocess.check_output(
            ["node", "-e", script, sys.executable], cwd=self.root, timeout=25
        )
        self.assertEqual(json.loads(raw), {"passed": True})

    def test_real_cli_timeout_takeover_database_and_cancellation(self):
        self.exercise(ADAPTER)

    @unittest.skipUnless(
        Path("/usr/bin/python3").exists(), "Guide uses /usr/bin/python3"
    )
    def test_guide(self):
        doc = (host.ROOT / "pilot/renew-queueonce-agent.ko.md").read_text(
            encoding="utf-8"
        )
        example = subprocess.check_output(
            ["/usr/bin/python3", "-I", "-B", "-S", "agent.py", "example"],
            cwd=self.root,
            timeout=5,
        )
        (self.root / "queue-demo").mkdir(mode=0o700)
        (self.root / "queue-demo/w.json").write_bytes(example)
        code = doc.split("```js\n", 1)[1].split("```", 1)[0]
        self.exercise(code + DEMO)
