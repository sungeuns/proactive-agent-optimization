"""Check the isolated host against separately captured cart observations."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from optional import catch_renew_keepsake_host as host
from optional import skill_openclaw
from tools import offerwatch_renew_keepsake as store


class KeepsakeHost(unittest.TestCase):
    def test_enroll_revoke_accept_restart(self):
        doc = host.read()
        trace = doc["host"]
        self.assertEqual((trace["sessions"], trace["reads"]), (3, 7))
        self.assertEqual(trace["interfaces"], ["lo"])
        self.assertEqual(
            (trace["tools"], trace["model_calls"], trace["sent"]), (0, 0, 0)
        )
        self.assertEqual(trace["enrollments"], [[1, 43, 43], [4, 21, 64]])
        snapshots = trace["snapshots"]
        self.assertEqual(list(map(len, snapshots)), [0, 0, 21, 20, 20, 0, 0])
        self.assertEqual(trace["states"][1], "hold")
        self.assertEqual(trace["states"][-2:], ["ready", "ready"])
        self.assertEqual(set(snapshots[2]) - set(snapshots[3]), {"OW-G"})
        self.assertEqual(snapshots[3], snapshots[4])
        self.assertEqual(snapshots[4], trace["accepted"])
        self.assertEqual(
            trace["rejected"], ["stale_merchant_marker", "duplicate_accept"]
        )
        snapshots[-1].append("OW-G")
        with self.assertRaises(ValueError):
            host.verify(doc)

    def test_separate_guest_cart_truth(self):
        observations = []
        for batch in host.recorded.load("first")["bench"]:
            carts = [x["result"] for x in batch["cart"]]
            self.assertEqual(len(carts), 64)
            self.assertEqual({x["sku"] for x in carts}, set(host.cases.plan.SKUS))
            for x in carts:
                self.assertEqual(x["zone"], "04524")
                self.assertEqual((x["currency"], x["quantity"]), ("KRW", 1))
                self.assertEqual(x["status"], 201 if "total" in x else 400)
            observations.append({x["sku"]: x.get("total") for x in carts})
        self.assertEqual(len(observations), 6)
        prefs = {
            watch["sku"]: (int(join), watch["cap"])
            for join, items in host.inputs()["groups"].items()
            for watch in items
        }
        self.assertEqual(set(prefs), set(observations[0]))
        self.assertEqual(len({cap for _, cap in prefs.values()}), 60)
        expected = []
        fixed = set()
        for sku, (join, cap) in sorted(prefs.items()):
            self.assertIsNotNone(observations[join - 1][sku])
            if join == 1 and cap == observations[0][sku]:
                fixed.add(sku)
            proof = None
            for rev, prices in enumerate(observations[join - 1 : -1], join):
                if prices[sku] is None:
                    proof = None
                elif prices[sku] > cap:
                    proof = rev
            current = observations[-1][sku]
            if proof and current is not None and current <= cap:
                expected.append(
                    {"sku": sku, "total": current, "witness": proof, "revision": 6}
                )
        trace = host.read()["host"]
        self.assertEqual(trace["candidates"], expected)
        self.assertEqual(len(fixed), 17)
        self.assertEqual(len(fixed.intersection(trace["accepted"])), 13)

    def test_merchant_body_excludes_local_preferences(self):
        data = host.inputs()
        state = {}
        for text in data["boards"]:
            _, _, rev, items = store.u.catalog(text.encode())
            state = store.step(state, rev, items)
        body = store.pack(state)
        self.assertEqual(len(body), 1408)
        self.assertEqual(sum(len(points) for _, points in state.values()), 112)
        self.assertEqual(store.unpack(body, items, rev), state)
        self.assertEqual(state["OW-C"], (3, [(6, 100000)]))
        self.assertEqual(state["OW-F"], (0, [(5, 100001), (6, 100000)]))
        self.assertIn("OW-G", state)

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
                self.assertEqual(mounts[f"/lab/{name}.py"], path)
            env = {cmd[i + 1]: cmd[i + 2] for i, v in enumerate(cmd) if v == "--setenv"}
            self.assertEqual(env["OPENCLAW_CONFIG_PATH"], "/tmp/config.json")
            self.assertEqual(env["OPENCLAW_SKIP_CHANNELS"], "1")
            self.assertEqual(env["HOME"], "/tmp/home")
