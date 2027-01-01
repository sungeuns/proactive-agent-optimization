"""Check the measured autonomous session, isolated invocation and packaged adapter."""

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from optional import catch_renew_duewatch_host as host
from optional import skill_openclaw


class DuewatchHost(unittest.TestCase):
    def test_cost_and_completion(self):
        doc = host.read()
        result = doc["summary"]
        self.assertEqual(set(result["signal"]["latency"]), set(host.TIMES))
        self.assertEqual(set(result["fast"]["latency"]), set(host.TIMES))
        self.assertEqual(set(result["even"]["latency"]), {"OW-D"})
        self.assertEqual(
            set(result["odd"]["latency"]), {"OW-A", "OW-C", "OW-E", "OW-F"}
        )
        self.assertEqual(
            [result[key]["reads"] for key in ("signal", "fast", "even", "odd")],
            [4, 40, 4, 4],
        )
        self.assertEqual(
            [result[key]["returned"] for key in ("signal", "fast")], [5, 25]
        )
        trace = doc["host"]["comparison"]
        self.assertEqual(trace["signal"]["stats"]["waiter"]["reads"], 18)
        self.assertEqual(trace["signal"]["deliveries"][-1][-1], ["OW-E", "OW-F"])
        self.assertLess(trace["signal"]["deliveries"][0][0], trace["edits"][1][1])
        for paths in result.values():
            self.assertTrue(all(0 <= lag < 500 for lag in paths["latency"].values()))

    def test_race_restarts_and_idle_timer(self):
        data = host.read()["host"]
        self.assertEqual(data["sessions"], 3)
        self.assertEqual(data["race"]["calls"][0][3], ["OW-S", "OW-T"])
        self.assertEqual(
            [e[2] for e in data["race"]["deliveries"]], [["OW-S"], ["OW-T"]]
        )
        self.assertEqual(data["restart"]["deliveries"][0][2], ["OW-S", "OW-T"])
        self.assertEqual(data["closed"]["stats"]["reads"], 0)
        self.assertEqual(data["closed"]["deliveries"], [])
        self.assertEqual([x[1] for x in data["hold"]["deliveries"]], ["hold", "ready"])
        self.assertEqual(data["hold"]["deliveries"][-1][-1], ["OW-V"])
        idle = data["idle"]
        self.assertEqual(idle["stats"]["waiter"]["changes"], 0)
        self.assertEqual(idle["stats"]["waiter"]["timer"], 1)
        self.assertEqual(idle["stats"]["waiter"]["guard"], 0)
        self.assertGreaterEqual(idle["calls"][0][0], 550)
        self.assertEqual(idle["deliveries"][0][2], ["OW-U"])

    def test_reject_modified_results(self):
        for path, value in (
            (("host", "idle", "calls", 0, 0), 549),
            (("host", "race", "deliveries", 0, 2), ["OW-R", "OW-S"]),
            (("host", "comparison", "signal", "deliveries", 0, 0), 900),
            (("host", "comparison", "even", 0, 3), ["OW-B"]),
            (("host", "comparison", "signal", "stats", "waiter", "guard"), 1),
            (("host", "interfaces"), ["lo", "eth0"]),
            (("host", "sent"), False),
            (("summary", "fast", "reads"), 4),
            (("sources", "tools/offerwatch_renew_duewatch_openclaw.cjs"), "tampered"),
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


# This adapter contract test uses the actual isolated Python waiter with a
# deterministic resource stub. The capture above uses the installed runtime.
BRIDGE = r"""
const assert=require("node:assert/strict");
const fs=require("node:fs");
const bridge=require("./openclaw.cjs");
const python=process.argv[1], file=require("node:path").resolve("state.json");
const config=bridge.server(file,{python});
assert.equal(config.command,python);
assert.deepEqual(config.args.slice(-2),["serve",file]);
const ready=(...skus)=>({state:"ready",items:skus.map(sku=>({sku}))});
const hold={state:"hold",items:[]};
function reply(body){
  return {contents:[{uri:bridge.uri,mimeType:"application/json",text:JSON.stringify(body)}]};
}
const fake=body=>({async readResource(name,uri){
  assert.equal(name,"local");assert.equal(uri,bridge.uri);
  return reply(body);
}});
async function exercise(){
  const opt={name:"local",limitMs:1800,guardMs:5000,python};
  assert.deepEqual(await bridge.readNow(fake(ready("A")),opt),ready("A"));
  for(const bad of [
    {state:"error",items:[]},
    {state:"hold",items:[{sku:"A"}]},
    {state:"ready",items:[{sku:"A",total:100}]},
    {...ready("A"),private:"test"},
    ready("A","a"),ready("=invalid"),ready(...Array.from({length:129},(_,i)=>"P"+i))
  ])await assert.rejects(bridge.readNow(fake(bad),opt));
  await assert.rejects(bridge.listen(fake(hold),file,()=>{},{...opt,guardMs:0}));
  const cancelled=new AbortController();
  cancelled.abort();
  assert.equal((await bridge.listen(fake(hold),file,()=>{},{...opt,signal:cancelled.signal})).reads,0);
  const now=Date.now();
  const input={format:"OfferWatch-Recheck-1",watches:["A","B"].map(sku=>({
     sku,state:"active",receivedAt:now,until:now+60000,cost:100,hint:{reviewAt:now}
  }))};
  const raw=JSON.stringify(input);
  fs.writeFileSync(file,raw);
  for(const mode of ["recover","blocked","malformed"]){
    const abort=new AbortController(),out=[];
    let attempts=0;
    const runtime={async readResource(){
      attempts++;
      if(mode==="malformed")return reply({...ready("A"),quantity:5});
      if(attempts===1)throw new Error("Temporary read failure");
      return reply(mode==="recover"?ready("B","C"):hold);
    }};
    const stats=await bridge.listen(runtime,file,body=>{
      out.push(body);abort.abort();
    },{...opt,signal:abort.signal});
    assert.equal(stats.reads,2);
    assert.equal(attempts,2);
    assert.equal(stats.signals,1);
    assert.deepEqual(out,[mode==="recover"?ready("B"):hold]);
    assert.equal(fs.readFileSync(file,"utf8"),raw);
  }
  fs.writeFileSync(file,"{");
  const controller=new AbortController();
  const out=[];
  const stats=await bridge.listen(fake(ready("A")),file,body=>{
    out.push(body);controller.abort();
  },{...opt,signal:controller.signal});
  assert.deepEqual(out,[hold]);
  assert.equal(stats.reads,1);
  console.log(JSON.stringify({passed:true}));
}
exercise().catch(err=>{console.error(err);process.exitCode=1;});
"""


class Kit(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "linux", "Linux waiter")
    def test_read_filter_retry_and_abort(self):
        with tempfile.TemporaryDirectory() as root:
            for name, path in host.APPS.items():
                shutil.copyfile(path, Path(root) / name)
            out = subprocess.check_output(
                ["node", "-e", BRIDGE, sys.executable], cwd=root, timeout=15
            )
            self.assertEqual(json.loads(out), {"passed": True})
