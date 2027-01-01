import copy
import json
import random
import subprocess
import sys
import unittest

from optional import catch_renew_landed as lab
from optional import catch_renew_landed_kit as kit
from optional import catch_renew_span as span
from tools import offerwatch_renew_postage as pilot

p = lab.p
EX = lab.ROOT / kit.EX


class Delivered(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads(lab.OUT.read_bytes())
        cls.cases = lab.verified()

    def test_totals(self):
        counts = lab.totals(self.cases)
        self.assertEqual(
            [(v["hit"], v["false"], v["cart"]) for v in counts.values()],
            [
                (4, 0, 4),
                (4, 0, 4),
                (4, 4, 8),
                (16, 12, 36),
                (24, 12, 44),
                (18, 0, 24),
                (10, 0, 12),
                (24, 0, 32),
            ]
            + [(24, 0, 32)] * 3,
        )
        for c in self.cases:
            for item in c["by"]:
                lanes = item["lanes"]
                for arm in ("both", "full", "text", "marked"):
                    self.assertEqual(item["wanted"], lanes[arm]["ms"] >= 1000)
                self.assertEqual(
                    lanes["html"]["candidate"], lanes["offers"]["candidate"]
                )

    def test_crossed(self):
        for j in [4, 20]:
            for r in self.cases[j]["by"]:
                self.assertFalse(r["wanted"])
                self.assertGreaterEqual(r["lanes"]["split"]["ms"], 1000)
        self.assertEqual(
            [r["wanted"] for j in [5, 21] for r in self.cases[j]["by"]],
            [True, False, False, True],
        )

    def test_tamper(self):
        for path, val in [
            (["pixels"], {}),
            (["main", "count"], 644),
            (["main", "cases", 5, "steps", 1, "carts", 0, 4, 2], 100000),
            (["main", "cases", 1, "frames", "0-text", 1, -1, 4], 151),
            (["main", "cases", 2, "steps", 3, "rev"], 77),
            (["main", "cases", 15, "revoked"], 0),
            (["main", "cases", 23, "stopped"], 0),
            (["main", "cases", 31, "audit", 0, 4, 1], 1),
        ]:
            d = copy.deepcopy(self.data)
            ref = d
            for part in path[:-1]:
                ref = ref[part]
            ref[path[-1]] = val
            with self.subTest(path=path), self.assertRaises(ValueError):
                lab.audit(d)

    def test_replay_both_readers(self):
        for run in self.data["main"]["cases"]:
            for g in range(2):
                key = lab.fixed.address(g)
                rows = [lab.fixed.segment(x, g) for x in run["steps"]]
                doc = pilot.compact(pilot.lean(key, rows[:4]))
                rev, checked, unit, fee, ok, end = rows[-1]
                watch = {
                    "scope": key,
                    "anchor": rows[0][0],
                    "budget": 100000,
                    "consent": "revoked" not in run,
                    "at": run["shown"],
                    "receipt": {
                        "scope": key,
                        "revision": rev,
                        "checked": checked,
                        "unit": unit,
                        "fee": fee,
                        "available": ok,
                        "until": end,
                    },
                }
                expected = self.cases[run["j"]]["by"][g]["wanted"]
                r = pilot.check(doc, watch)
                self.assertEqual(r["status"] == "would_alert", expected)
                if expected:
                    self.assertEqual(r["total"], run["audit"][g][4][-1])

    def test_kit(self):
        self.assertEqual(kit.verify(kit.build()), lab.sha(kit.build()))

    def test_summary(self):
        doc = span.verified()
        self.assertEqual(doc["anchors"], 1689984)
        steps = span.checked_steps()
        self.assertEqual(steps["10080"]["fall"], 3691)
        self.assertGreater(doc["results"]["10080"]["fall"]["lean"], 1800000)


class Simulator(unittest.TestCase):
    def setUp(self):
        self.csv = (EX / "history.csv").read_text()
        self.doc = pilot.publish(self.csv)
        self.w = pilot.read((EX / "watch.json").read_text())

    def test_commands(self):
        cmd = [
            sys.executable,
            "-B",
            "-S",
            str(lab.ROOT / "tools/offerwatch_renew_postage.py"),
        ]
        raw = subprocess.check_output([*cmd, "publish", str(EX / "history.csv")])
        self.assertEqual(pilot.read(raw.decode()), self.doc)
        paths = [str(EX / "public.json"), str(EX / "watch.json")]
        self.assertEqual(
            json.loads(subprocess.check_output(cmd + ["check", *paths]))["total"], 99000
        )
        error = subprocess.run(
            cmd + ["check", *reversed(paths)], check=False, capture_output=True
        )
        self.assertEqual(
            (error.returncode, json.loads(error.stdout)), (2, {"status": "hold"})
        )

    def test_sources(self):
        self.assertEqual(self.doc, pilot.read((EX / "public.json").read_text()))
        for old, new in [
            ("97000", "97e3"),
            ("97000", "097000"),
            ("3001", "-1"),
            ("WX-101", "WX-102"),
            (",2,", ",4,"),
            (",1,179850018", ",2,179850018"),
            ("0001000", "0000000"),
        ]:
            with self.subTest(old=old, new=new), self.assertRaises(ValueError):
                pilot.publish(self.csv.replace(old, new, 1))
        with self.assertRaises(ValueError):
            pilot.read('{"a":1,"a":2}')

    def test_check(self):
        for key, value, status in [
            ("receipt", None, "ask"),
            ("consent", False, "skip"),
            ("budget", 100001, "skip"),
            ("anchor", 3, "skip"),
            ("budget", 99000, "would_alert"),
            ("budget", 98999, "skip"),
        ]:
            self.assertEqual(
                pilot.check(self.doc, dict(self.w, **{key: value}))["status"], status
            )
        for key, value in [
            ("scope", ["shop-kr", "WX-101", "04524"]),
            ("revision", 6),
            ("checked", self.w["at"] + 1),
            ("checked", self.doc["now"][1]),
            ("until", self.w["at"] + 1000),
            ("unit", 0),
            ("available", 1),
        ]:
            bad = dict(self.w["receipt"], **{key: value})
            with self.subTest(key=key), self.assertRaises(ValueError):
                pilot.check(self.doc, dict(self.w, receipt=bad))
        with self.assertRaises(ValueError):
            pilot.check(self.doc, dict(self.w, at=self.w["at"] + 30000))
        for receipt in [
            dict(self.w["receipt"], available=False),
            dict(self.w["receipt"], fee=5001),
        ]:
            self.assertEqual(
                pilot.check(self.doc, dict(self.w, receipt=receipt))["status"], "skip"
            )

    def test_anchors(self):
        rng = random.Random(271)
        for _ in range(60):
            rows = [
                [
                    j,
                    j * 12,
                    rng.randrange(1, 20),
                    rng.randrange(6),
                    bool(rng.randrange(3)),
                    700,
                ]
                for j in range(1, 21)
            ]
            key = self.w["scope"]
            doc = pilot.lean(key, rows)
            self.assertEqual(pilot.expand(pilot.compact(doc)), doc)
            for start in range(1, 21):
                for cap in [1, 10, 15, 20, 24]:
                    wanted = (
                        rows[-1][4]
                        and sum(rows[-1][2:4]) <= cap
                        and any(
                            r[4] and sum(r[2:4]) > cap for r in rows[start - 1 : -1]
                        )
                    )
                    self.assertEqual(
                        p.candidate(doc, key, start, cap, 241, True), wanted
                    )

    def test_steps(self):
        data = pilot.lean(self.w["scope"], list(span.trace(20000, "fall", 6)))
        small = pilot.compact(data)
        self.assertEqual(small["profile"], "kr-step-1")
        self.assertEqual(pilot.expand(small), data)
        for step in [20000, 19999, -1, True, 0]:
            bad = copy.deepcopy(small)
            bad["past"][1][0] = step
            with self.assertRaises(ValueError):
                pilot.expand(bad)

    def test_unsupported(self):
        for doc in [
            dict(self.doc, floor=2),
            dict(self.doc, past=[[2, 1, 97000, 3001]]),
            dict(self.doc, past=[[2, 2, 95000, 3], [3, 3, 97000, 3000]]),
            dict(self.doc, extra=True),
        ]:
            with self.assertRaises(ValueError):
                pilot.check(doc, self.w)
