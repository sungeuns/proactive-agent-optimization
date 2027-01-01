"""Check the recorded host and run the same transition locally without OpenClaw."""

import tempfile
import unittest
from collections import Counter
from pathlib import Path
from unittest.mock import patch

from optional import catch_renew_tracegap_host as host
from optional import skill_openclaw
from tools import offerwatch_renew_resume as feed
from tools import offerwatch_renew_resume_device as device
from tools import offerwatch_renew_resume_mcp as mcp
from tools import offerwatch_renew_tracegap as gaps
from tools import offerwatch_renew_tracegap_board as board


class TraceGapHost(unittest.TestCase):
    def test_capture(self):
        doc = host.read()
        trace = doc["host"]
        self.assertEqual((trace["sessions"], trace["reads"]), (3, 8))
        self.assertEqual(trace["interfaces"], ["lo"])
        self.assertEqual(trace["tools"] + trace["sent"] + trace["model_calls"], 0)
        self.assertEqual(trace["rejected"], ["changed_same_revision"])
        self.assertEqual(trace["revoked"], [True, True])
        self.assertEqual(trace["states"][2:4], ["ready", "hold"])
        self.assertEqual(trace["snapshots"][:6], [[]] * 6)
        self.assertEqual(trace["snapshots"][6:], [["OW-A", "OW-F"]] * 2)
        trace["snapshots"][-1].append("OW-G")
        with self.assertRaises(ValueError):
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
                self.assertEqual(mounts[f"/lab/{name}.py"], path)
            env = {cmd[i + 1]: cmd[i + 2] for i, v in enumerate(cmd) if v == "--setenv"}
            self.assertEqual(env["OPENCLAW_CONFIG_PATH"], "/tmp/config.json")
            self.assertEqual(env["OPENCLAW_SKIP_CHANNELS"], "1")
            self.assertEqual(env["HOME"], "/tmp/home")

    def test_projection_across_budget_boundaries_and_join_dates(self):
        data = host.inputs()
        counts = Counter()
        for key in ("partial", "repaired"):
            raw = data[key].encode()
            public = feed.decode(board.project(raw, data["current"].encode(), 200, 300))
            for sku, history in gaps.parse(raw).items():
                for j, (price, stock) in enumerate(history[:-1], 1):
                    if price is None or stock != 1:
                        continue
                    span = history[j - 1 :]
                    caps = {1, gaps.MAX}
                    for total, _ in span:
                        if total is not None:
                            caps.update((total - 1, total))
                    for cap in caps:
                        status = gaps.decision(span, cap)
                        witness = feed.witness(public, sku, j, cap, "continuous")
                        self.assertEqual(
                            status == "yes", witness is not None, (key, sku, j, cap)
                        )
                        counts[key, status] += 1
        self.assertEqual(
            counts,
            {
                ("partial", "yes"): 124,
                ("partial", "hold"): 62,
                ("partial", "no"): 1088,
                ("repaired", "yes"): 193,
                ("repaired", "no"): 1220,
            },
        )

    def test_revocation_has_a_positive_control_and_same_revision_is_immutable(self):
        data = host.inputs()
        first = feed.publish(None, data["first"].encode(), 100, 200)
        partial, repaired = (
            board.project(data[key].encode(), data["current"].encode(), 300, 500)
            for key in ("partial", "repaired")
        )
        prefs = [
            {"sku": "OW-" + k, "mode": "continuous", "cap": 100000} for k in "ACFG"
        ]
        for packet, withdraw, codes in [
            (partial, True, ""),
            (partial, False, "G"),
            (repaired, True, "AF"),
            (repaired, False, "AFG"),
        ]:
            with tempfile.TemporaryDirectory() as temp:
                db, path, head = [
                    Path(temp) / k for k in ("private.db", "board", "head")
                ]
                device.apply(
                    db,
                    "join",
                    packet=first,
                    head=feed.marker(first),
                    prefs=prefs,
                    consent=True,
                    now=110,
                )
                if withdraw:
                    device.apply(db, "revoke", sku="OW-G", now=120)
                device.apply(
                    db, "check", packet=packet, head=feed.marker(packet), now=310
                )
                before = db.read_bytes()
                path.write_bytes(packet)
                head.write_bytes(feed.marker(packet))
                with patch.object(device, "clock", return_value=320):
                    self.assertEqual(
                        mcp.read_resource(db, path, head),
                        {
                            "state": "ready",
                            "items": [
                                {"sku": "OW-" + k, "total": 100000, "revision": 6}
                                for k in codes
                            ],
                        },
                    )
                    if packet == partial:
                        path.write_bytes(repaired)
                        head.write_bytes(feed.marker(repaired))
                        with self.assertRaises(ValueError):
                            device.apply(
                                db,
                                "check",
                                packet=repaired,
                                head=head.read_bytes(),
                                now=320,
                            )
                        self.assertEqual(
                            mcp.read_resource(db, path, head),
                            {"state": "hold", "items": []},
                        )
                self.assertEqual(db.read_bytes(), before)
