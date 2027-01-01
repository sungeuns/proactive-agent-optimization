"""Recompute decision bounds independently of Woo, a browser and the agent hosts."""

import io
import json
import unittest
import zipfile
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory

from optional import skill_window
from optional.woo import skill_trial
from pilot.offerwatch.scripts import watch
from tools import agent_report, skill_kit


class AgentTrials(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads(skill_trial.REPORT.read_bytes())
        cls.window = json.loads(skill_window.REPORT.read_bytes())

    def test_exact_totals(self):
        self.assertEqual(
            skill_trial.verify(self.data),
            {
                "watches": 48,
                "checks": 144,
                "eligible": 20,
                "new_on_second": 4,
                "held_after_stop": 24,
                "replays": 32,
            },
        )
        self.assertEqual(self.data["orders"], 0)

    def test_replay_every_real_quote_with_current_script(self):
        with TemporaryDirectory() as tmp:
            for n, row in enumerate(self.data["rows"]):
                pub = row["public"]
                key, sku, amount, _ = next(x for x in pub["items"] if x[1] == "UTC")
                user = {
                    "id": key,
                    "sku": sku,
                    "market": pub["market"],
                    "buyer": "guest",
                }
                for arm, delta in [
                    ("tight", 0),
                    ("wide", 15000),
                    ("below", -1),
                    ("stop", 0),
                ]:
                    root = Path(tmp).resolve() / f"{n}-{arm}"
                    root.mkdir(mode=0o700)
                    watch.write(root, "prices", pub)
                    watch.write(
                        root,
                        "request",
                        dict(
                            user,
                            limit_krw=amount - 10000 + delta,
                            until=pub["until"] + 60,
                        ),
                    )
                    watch.run("start", root, True, lambda p=pub: p["observed"])
                    checks = []
                    for rev, item in enumerate(row["carts"], 1):
                        if rev == 2 and arm == "stop":
                            watch.run("stop", root)
                        watch.write(
                            root,
                            "cart",
                            skill_trial.quote(item["raw"], rev, item["at"], user),
                        )
                        checks.extend(
                            watch.run("check", root, clock=lambda c=item: c["at"])
                            for _ in range(rev)
                        )
                    self.assertEqual(checks, row["traces"][arm])

    def test_reject_trace_mutations(self):
        for field, value in (
            ("done", 2**48),
            ("change", True),
            ("carts", []),
            ("amount", 1),
        ):
            data = deepcopy(self.data)
            data["rows"][0][field] = value
            with self.assertRaises((ValueError, RuntimeError)):
                skill_trial.verify(data)
        data = deepcopy(self.data)
        data["rows"][2]["traces"]["tight"][1]["total_krw"] -= 1
        with self.assertRaises(RuntimeError):
            skill_trial.verify(data)

    def test_reject_late_follow(self):
        data = deepcopy(self.window)
        data["live"]["read_by_ms"] = 120001
        with self.assertRaises(ValueError):
            skill_window.verify(data)

    def test_public_reproduction(self):
        self.assertEqual(agent_report.generate(), agent_report.OUTPUT.read_bytes())
        with zipfile.ZipFile(io.BytesIO(skill_kit.package())) as z:
            for name in skill_kit.FILES:
                self.assertEqual(
                    z.read("offerwatch/" + name), (skill_kit.SOURCE / name).read_bytes()
                )
        sims = self.window["virtual"]
        self.assertEqual(len(sims), 27)
        self.assertEqual(
            len({r["window_bytes"] for r in sims if r["case"] == "match"}), 1
        )
        self.assertEqual(len({r["one_item_bytes"] for r in sims}), 1)
