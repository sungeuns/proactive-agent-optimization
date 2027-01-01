"""Disconnected OpenClaw session evidence and wake-up adapter boundary tests."""

import json
import shutil
import subprocess
import tempfile
import time
import unittest
from copy import deepcopy
from io import BytesIO
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from optional import catch_renew_launch_host as host
from optional import catch_renew_launch_host_zip as kits
from optional import skill_openclaw
from tools import offerwatch_renew_bulletin_host as bulletin


class Sessions(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = host.read()

    def test_three_modes_same_events(self):
        for run in self.doc["hosts"]:
            self.assertEqual(run["raw"], [])
            self.assertEqual(run["servers"], ["offerwatch-bulletin"])
            self.assertIn("readResource", run["methods"])
            self.assertNotIn("subscribeResource", run["methods"])
            self.assertEqual(run["probes"], dict.fromkeys(host.BAD, "quiet"))
            self.assertEqual(run["restart"]["received"], [run["restart"]["issued"]])
            trace = run["test"]
            for method in host.MODES:
                self.assertEqual(trace["seen"][method][0][:3], trace["emitted"][0])
                self.assertTrue(all(s <= t < e for s, e, _, t in trace["seen"][method]))
        self.assertNotIn("CANARY", json.dumps(self.doc))
        summary = self.doc["summary"]
        self.assertEqual(summary["signals"], 240)
        self.assertEqual(summary["restart_repeats"], 3)
        self.assertGreater(summary["watch"]["seen"], summary["subscription"]["seen"])
        self.assertGreater(summary["subscription"]["seen"], summary["poll"]["seen"])
        for mode in host.MODES:
            self.assertEqual(
                summary[mode]["seen"], summary[mode]["250ms"] + summary[mode]["50ms"]
            )

    def test_tampered_inputs(self):
        for path, value in (
            (("sources", "archive"), "wrong"),
            (("summary", "restart_repeats"), 0),
            (("hosts", 0, "interfaces"), ["eth0"]),
            (("hosts", 0, "tools"), False),
            (("hosts", 0, "raw"), ["offerwatch-bulletin"]),
            (("hosts", 0, "methods"), ["subscribeResource"]),
            (("hosts", 0, "probes", "public"), "candidate"),
            (("hosts", 0, "restart", "received"), []),
            (("hosts", 0, "restart", "at"), 9999999),
            (("hosts", 0, "test", "stats", "watch", "reads"), 0),
            (("hosts", 0, "test", "seen", "watch", 0, 3), 999999),
            (("hosts", 0, "test", "seen", "poll", 0, 2), "replaced"),
            (("hosts", 0, "test", "emitted", 9, 1), 0),
            (
                ("hosts", 0, "test", "seen", "watch", 1),
                self.doc["hosts"][0]["test"]["seen"]["watch"][0],
            ),
        ):
            doc = deepcopy(self.doc)
            target = doc
            for key in path[:-1]:
                target = target[key]
            target[path[-1]] = value
            with self.subTest(path=path), self.assertRaises(ValueError):
                host.verify(doc)

    def test_compare_kit_host_code(self):
        launch = kits.kit.bundle()
        self.assertEqual(kits.compare(launch)["same_python_modules"], 15)
        for suffix in ("bulletin_host.py", "__main__.py"):
            buffer = BytesIO()
            with ZipFile(BytesIO(launch)) as src, ZipFile(buffer, "w") as target:
                for name in src.namelist():
                    content = src.read(name)
                    target.writestr(
                        name, content + (b"\n" if name.endswith(suffix) else b"")
                    )
            with self.subTest(suffix=suffix), self.assertRaises(ValueError):
                kits.compare(buffer.getvalue())
        with self.assertRaises(ValueError):
            kits.compare(host.kit.bundle())

    def test_64_changes_before_one_read(self):
        # Deliberately let the server miss every intermediate state.
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory).resolve()
            session = bulletin.Session(folder)
            session.listeners[None] = session.at
            now = int(time.time()) - 1
            for i in range(64):
                event = {
                    "status": host.ACTIVE[i % 3],
                    "until": now + 14,
                    "sku": f"SKU-{i}",
                }
                bulletin.pulse(folder, event, now=lambda i=i: now + i / 1000)
            self.assertEqual(len(session.updates()), 1)
            self.assertEqual(session.updates(), [])
            state = json.loads(session.read())
            self.assertEqual(
                state,
                {
                    "state": "candidate",
                    "atMs": int((now + 0.063) * 1000),
                    "untilMs": (now + 14) * 1000,
                },
            )
            # A different product with the same timestamp, state and deadline is indistinguishable.
            bulletin.pulse(folder, {**event, "sku": "OTHER"}, now=lambda: now + 0.063)
            self.assertEqual(session.updates(), [])
            self.assertEqual(
                bulletin.hint(folder, now=lambda: now + 14), {"state": "quiet"}
            )

    def test_sandbox_without_personal_state(self):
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
            app = base / "test.zip"
            app.touch()
            with patch.object(skill_openclaw, "installed", paths.__getitem__):
                cmd = host.sandbox(app)
            for flag in (
                "--unshare-net",
                "--unshare-pid",
                "--unshare-ipc",
                "--clearenv",
            ):
                self.assertIn(flag, cmd)
            self.assertNotIn("--bind", cmd)
            self.assertEqual(cmd[cmd.index("HOME") + 1], "/tmp/home")
            mounts = {
                cmd[i + 2]: cmd[i + 1]
                for i, flag in enumerate(cmd)
                if flag == "--ro-bind"
            }
            self.assertEqual(mounts["/lab/watch.cjs"], host.HELPER)
            self.assertEqual(mounts["/lab/worker.cjs"], host.WORKER)
            self.assertEqual(mounts["/lab/OfferWatch-Compact.zip"], app)

    @unittest.skipUnless(shutil.which("node"), "Node needed to exercise local adapter")
    def test_invalid_read_and_close_mid_read(self):
        script = """
        const assert = require("node:assert/strict");
        const b=require(process.argv[1]);
        const now=Date.now();
        const valid={state:"candidate",atMs:now,untilMs:now+10000};
        const reply=(body)=>({contents:[{uri:b.uri,mimeType:"application/json",text:JSON.stringify(body)}]});
        async function main() {
          const out=[];
          let pending;
          const fake={readResource:()=>new Promise(resolve=>{pending=resolve;})};
          const r=b.reader(fake,row=>out.push(row));
          for(const value of [valid, valid, {...valid,sku:"private"}, {...valid,atMs:now-10,untilMs:now}, {state:"quiet"}]){
            const waiting=r.wake(); pending(reply(value)); await waiting;
          }
          assert.deepEqual(out,[valid]);
          assert.deepEqual(r.stats,{reads:5,repeats:1,failures:1,quiet:2});
          const waiting=r.wake();
          r.close();
          pending(reply({...valid,state:"submitted"}));
          await waiting;
          assert.deepEqual(out,[valid]);
        }
        main().catch(()=>process.exit(1));
        """
        subprocess.run(
            [shutil.which("node"), "-e", script, host.HELPER],
            env={},
            check=True,
            timeout=10,
        )


if __name__ == "__main__":
    unittest.main()
