"""Host capture integrity and independent due-time oracle for rechecks."""

import tempfile
import unittest
from itertools import product
from pathlib import Path
from unittest.mock import patch

from optional import catch_renew_rechecktime_host as host
from optional import skill_openclaw
from tools import offerwatch_renew_rechecktime_agent as agent


class RecheckTimeHost(unittest.TestCase):
    def test_real_host_replay_record(self):
        trace = host.read()["host"]
        self.assertEqual((trace["sessions"], trace["reads"], trace["hints"]), (3, 9, 7))
        self.assertEqual(trace["interfaces"], ["lo"])
        self.assertEqual(
            (trace["tools"], trace["model_calls"], trace["sent"]), (0, 0, 0)
        )
        self.assertTrue(
            trace["advanced"] and trace["lengthened"] and trace["cost_cutoff"]
        )
        items = trace["snapshots"]
        self.assertEqual(items[0], ["OW-A", "OW-C"])
        self.assertEqual(set(items[1]) - set(items[0]), {"OW-B"})
        self.assertEqual(set(items[1]) - set(items[2]), {"OW-A"})
        self.assertEqual(set(items[2]) - set(items[3]), {"OW-C"})
        self.assertEqual(items[3], ["OW-B"])
        self.assertEqual(items[3], items[4])
        self.assertEqual(items[5], ["OW-F"])
        self.assertEqual(items[6:], [[], [], []])
        self.assertEqual(trace["states"][6:], ["ready", "hold", "ready"])

    def test_tampering_rejected(self):
        for key, value in [
            ("sent", False),
            ("interfaces", ["lo", "eth0"]),
            ("tools", 1),
            ("states", ["ready"] * 9),
        ]:
            doc = host.read()
            doc["host"][key] = value
            with self.assertRaises(ValueError):
                host.verify(doc)
        doc = host.read()
        doc["sources"]["script"] = "modified"
        with self.assertRaises(ValueError):
            host.verify(doc)

    def test_eligibility_boundaries(self):
        # Offsets are relative to receipt. A hint may arrive late. All times
        # are integer milliseconds and close is an exclusive upper bound.
        origin = 100
        doc = agent.example(origin)
        doc["watches"] = doc["watches"][:1]
        row = doc["watches"][0]
        checks = 0
        for state, delay, close, cost, tick in product(
            ("active", "revoked", "checked"),
            (None, -1, 0, 1, 2, 3, 4, 5),
            range(1, 7),
            range(5),
            range(8),
        ):
            row.update(
                state=state,
                until=origin + close,
                cost=cost,
                hint={"reviewAt": None if delay is None else origin + delay},
            )
            eligible = (
                state == "active"
                and delay is not None
                and tick >= delay
                and tick + cost < close
            )
            self.assertEqual(
                agent.due(doc, origin + tick), [{"sku": "OW-A"}] if eligible else []
            )
            checks += 1
        self.assertEqual(checks, 5760)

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
