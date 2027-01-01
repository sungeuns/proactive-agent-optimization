"""Check the measured autonomous session, isolated invocation and packaged adapter."""

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from optional import catch_renew_onecheck_host as host
from optional import skill_openclaw


class OnecheckHost(unittest.TestCase):
    def test_real_host_work_and_cost(self):
        doc = host.read()
        self.assertNotIn("token", json.dumps(doc))
        stats = doc["summary"]
        self.assertEqual([stats["control_checks"], stats["shared_checks"]], [3, 1])
        self.assertEqual([stats["control_reads"], stats["shared_reads"]], [3, 8])
        self.assertEqual(stats["waiting"], 2)
        self.assertLess(stats["control_first_ms"], stats["winner_ms"])
        data = doc["host"]
        self.assertEqual(data["sessions"], 5)
        self.assertLess(data["crash"]["stopped"], data["crash"]["until"])
        self.assertGreater(stats["takeover_after_expiry_ms"], 0)
        self.assertEqual(data["takeover"]["results"][0][1:], ["won", 2, 1, 1])
        for scenario, state in (
            ("restart", "done"),
            ("sameEvent", "done"),
            ("nextEvent", "won"),
            ("revoked", "stale"),
            ("rejected", "rejected"),
            ("repeatReject", "done"),
            ("retry", "retry"),
            ("afterRetry", "won"),
        ):
            self.assertEqual(data[scenario]["results"][0][1], state)
        self.assertFalse(data["afterRevoke"]["reads"])

    def test_reject_modified_results(self):
        for path, value in (
            (("host", "shared", 0, "results", 0, 1), "won"),
            (("host", "independent", 1, "reads", 0, 0), 699),
            (("host", "crash", "code"), 0),
            (("host", "crash", "until"), 2867),
            (("host", "takeover", "checks", 0, 0), 2800),
            (("host", "restart", "results", 0, 1), "won"),
            (("host", "revoked", "results", 0, 1), "won"),
            (("host", "interfaces"), ["lo", "eth0"]),
            (("host", "sent"), False),
            (("summary", "shared_reads"), 3),
            (("sources", "tools/offerwatch_renew_onecheck_openclaw.cjs"), "tampered"),
        ):
            doc = host.read()
            target = doc
            for field in path[:-1]:
                target = target[field]
            target[path[-1]] = value
            with self.subTest(path=path), self.assertRaises(ValueError):
                host.verify(doc)

    def test_isolation_without_runtime(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            installed = {
                "openclaw": root / "openclaw" / "openclaw.mjs",
                "node": root / "node",
                "bwrap": root / "bwrap",
            }
            installed["openclaw"].parent.mkdir()
            for p in installed.values():
                p.touch()
            with patch.object(skill_openclaw, "installed", installed.__getitem__):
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
                cmd[i + 2]: cmd[i + 1] for i, v in enumerate(cmd) if v == "--ro-bind"
            }
            self.assertEqual(mounts["/lab/worker.cjs"], host.WORKER)
            for name, path in host.APPS.items():
                self.assertEqual(mounts[f"/lab/{name}"], path)
            env = {cmd[i + 1]: cmd[i + 2] for i, v in enumerate(cmd) if v == "--setenv"}
            self.assertEqual(env["OPENCLAW_CONFIG_PATH"], "/tmp/config.json")
            self.assertEqual(env["OPENCLAW_SKIP_CHANNELS"], "1")
            self.assertEqual(env["HOME"], "/tmp/home")


# Exercise the packaged Python CLI and SQLite. Only the runtime resource is a stub.
BRIDGE = r"""
const assert=require("node:assert/strict");
const fs=require("node:fs");
const path=require("node:path");
const {setTimeout:sleep}=require("node:timers/promises");
const one=require("./shared.cjs");
const file=path.resolve("w.json"),db=path.resolve("work.db"),now=Date.now(),sku="OW-A";
const opt={python:process.argv[1],receivedAt:now,ttlMs:1800,timeoutMs:5000,waitMs:200};
const row={sku,state:"active",receivedAt:now,until:now+60000,cost:50,hint:{reviewAt:now}};
const raw=JSON.stringify({format:"OfferWatch-Recheck-1",watches:[row]});
fs.writeFileSync(file,raw);
const body={state:"ready",items:[{sku}]};
const fake={async readResource(name,uri){
  assert.equal(uri,one.uri);
  return {contents:[{uri,mimeType:"application/json",text:JSON.stringify(body)}]};
}};
const check=(event,verify,options={})=>one.check(fake,file,db,sku,event,verify,{...opt,...options});
async function exercise(){
  await assert.rejects(check("bad/event",()=>"accept"));
  await assert.rejects(check("a",()=>"accept",{ttlMs:49}));
  await assert.rejects(check("a",()=>"accept",{receivedAt:undefined}));
  const wrong=await check("a",()=>"accept",{receivedAt:now-1});
  assert.equal(wrong.state,"hold");assert.equal(wrong.checks,0);
  let attempts=0;
  const callback=async req=>{
    attempts++; assert.deepEqual(Object.keys(req).sort(),["event","signal","sku","until"]);
    await sleep(220);return "accept";
  };
  const results=await Promise.all([check("a",callback),check("a",callback),check("a",callback)]);
  assert.equal(attempts,1);
  assert.deepEqual(results.map(r=>r.state).sort(),["done","done","won"]);
  assert.ok(!JSON.stringify(results).includes("token"));
  assert.equal((await check("bad",()=>"unknown")).state,"hold");
  assert.equal((await check("reject",()=>"reject")).state,"rejected");
  assert.equal((await check("reject",()=>"accept")).state,"done");
  assert.equal((await check("b",()=>"retry")).state,"retry");
  assert.equal((await check("b",()=>"accept")).state,"won");
  let current={event:"c",receivedAt:now};
  const swapped=await check("c",()=>{current={event:"d",receivedAt:now+1};return "accept";},
    {eventFor:()=>current});
  assert.equal(swapped.state,"stale");
  const stop=new AbortController();
  assert.equal((await check("quit",()=>{stop.abort();return "accept";},
    {signal:stop.signal})).state,"cancelled");
  let tokenSignal;
  const slow=await check("slow",({signal})=>{tokenSignal=signal;return new Promise(()=>{});},
    {ttlMs:400});
  assert.equal(slow.state,"timeout");assert.ok(tokenSignal.aborted);
  assert.equal((await check("slow",()=>"accept")).state,"won");
  const hung={readResource:()=>new Promise(()=>{})};
  const stalled=await one.check(hung,file,db,sku,"x",callback,{...opt,timeoutMs:40});
  assert.equal(stalled.state,"timeout");assert.equal(stalled.checks,0);
  const abort=new AbortController(),out=[];
  await one.listen(fake,file,db,{...opt,limitMs:2000,signal:abort.signal,
    eventFor:()=>null,verify:callback,onResult:r=>{out.push(r);abort.abort();}});
  assert.deepEqual(out,[{sku,state:"hold"}]);assert.equal(attempts,1);
  assert.equal(fs.readFileSync(file,"utf8"),raw);
  console.log(JSON.stringify({passed:true}));
}
exercise().catch(err=>{console.error(err);process.exitCode=1;});
"""


class Kit(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "linux", "Linux waiter")
    def test_packaged_race_validation_cancellation_timeout(self):
        with tempfile.TemporaryDirectory() as root:
            for name, path in host.APPS.items():
                shutil.copyfile(path, Path(root) / name)
            out = subprocess.check_output(
                ["node", "-e", BRIDGE, sys.executable], cwd=root, timeout=25
            )
            self.assertEqual(json.loads(out), {"passed": True})
