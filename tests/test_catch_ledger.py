"""Independent invariants for merchant review decisions and the local display replay."""

import copy
import itertools
import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from collections import Counter
from fractions import Fraction
from pathlib import Path

from optional import catch_ledger as lab
from optional import catch_ledger_page as page
from optional import catch_ledger_screen as screen
from tools import offerwatch_catch_ledger_watch as watcher

h = lab.h


class Matching(unittest.TestCase):
    def test_each_observable_mark(self):
        old = ("A", ("t1", "t2"), 20)
        for code, start, end, price in itertools.product(
            "AB", [False, True], [False, True], [10, 20, 30]
        ):
            mark = h.marks(
                old, (code, ("X" if start else "t1", "Z" if end else "t2"), price)
            )
            self.assertEqual(
                [bool(mark & (1 << n)) for n in range(5)],
                [price < 20, price > 20, end, start, code != "A"],
            )

    def test_one_sided_and_overlap_excluded(self):
        a = ("A", ("t1", "t2"), 20)
        b = ("B", ("t1", "t2"), 20)
        counts = Counter()
        hist = Counter()
        h.compare(
            {"shop": {"x": [a], "y": [b], "z": [a, b]}},
            {"shop": {"x": [b], "w": [a], "z": [b]}},
            counts,
            hist,
        )
        self.assertEqual(counts["multiple"], 1)
        self.assertEqual(counts["rows"], 1)
        self.assertEqual(counts["priorOnly"], 1)
        self.assertEqual(counts["latestOnly"], 1)
        self.assertEqual(hist, {((16, 1),): 1})

    def test_ties_and_unknowns(self):
        shape = [[0, 9], [16, 1]]
        self.assertEqual(
            lab.selected(shape, "terms", 1), {0: Fraction(1, 10), 16: Fraction(1, 10)}
        )
        self.assertEqual(lab.selected(shape, "blend", 1), {0: 0, 16: 1})
        self.assertEqual(
            lab.burden(Counter({Fraction(1, 10): 9, Fraction(9, 10): 1})), [1, 9, 10]
        )

    def test_oracle_ceiling(self):
        cases = lab.population([[[1, [[0, 9], [16, 1]]]]], 1)
        self.assertEqual(lab.envelope(cases, 10), {"baseLimit": 0.1, "maxRatio": 10.0})
        self.assertEqual(lab.envelope(cases, 100)["baseLimit"], 0)
        pool = lab.population([[[1, [[16, 1], [8, 1]]]]], 1)
        self.assertIsNone(lab.envelope(pool, 100)["maxRatio"])
        self.assertEqual(lab.envelope(pool, 100)["baseLimit"], 0.01)

    def test_marginal_deletion_detected(self):
        obj = json.loads(lab.extra.OUT.read_bytes())
        obj["cells"]["repeat_day"][0][0] += 1
        with self.assertRaises(ValueError):
            lab.extra.verify(obj)

    def test_public_review_burden(self):
        results = json.loads(lab.OUT.read_bytes())["results"]
        main = results["all"]["1"]
        self.assertEqual(main["items"], 1628693)
        self.assertEqual(main["checks"], 4066)
        self.assertEqual(main["unknown"]["words"]["review"], [172, 908, 1120])
        self.assertEqual(main["ceilings"]["100"]["maxRatio"], 13)
        for group in results.values():
            for r in group.values():
                self.assertEqual(r["drop"]["words"]["range"], [0, 0])
                self.assertEqual(r["drop"]["terms"]["range"], [0, 0])


class Local(unittest.TestCase):
    def test_replay_actions_match_cart_and_receipts(self):
        evidence = json.loads(screen.FILE.read_bytes())
        screen.verify(evidence)
        with tempfile.TemporaryDirectory() as tmp:
            for k in screen.LANES:
                db = Path(tmp) / (k + ".db")
                t = evidence["waves"][0]["start"] - 1

                def act(now, op, data=None, db=db):
                    return watcher.device(db, op, data, clock=lambda: now)

                ref = act(t, "start", screen.policy(k, t))["watch"]
                for i, (row, wave) in enumerate(
                    zip(screen.carts(), evidence["waves"], strict=True), 1
                ):
                    t = wave["start"]
                    log = wave["logs"][k]
                    decision = act(t, "check", screen.quote(ref, k, i, row, t))
                    self.assertEqual(decision["status"], log["check"])
                    if "receipt" in log:
                        card = act(t, "resume")["card"]
                        self.assertEqual(card["total"], row["carts"][0]["total"])
                        self.assertEqual(act(t, "begin", card)["status"], "ready")
                        a, b, t, _, ok, second = log["receipt"]
                        evidence_item = {
                            "card": card,
                            "outcome": "shown",
                            "start_ms": a,
                            "stop_ms": b,
                        }
                        self.assertEqual(act(t, "receipt", evidence_item)["status"], ok)
                        self.assertEqual(
                            act(t, "receipt", evidence_item)["status"], second
                        )
                    self.assertEqual(act(t, "status")["confirmed"], log["count"])

    def test_tampered_display_receipt(self):
        evidence = json.loads(screen.FILE.read_bytes())
        for field, val in ((4, "failed"), (5, "confirmed"), (1, 0)):
            altered = copy.deepcopy(evidence)
            altered["waves"][0]["logs"]["code"]["receipt"][field] = val
            with self.assertRaises(ValueError):
                screen.verify(altered)

    def test_portable_guide(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            archive = root / page.OUT.name
            archive.write_bytes(page.package())
            with zipfile.ZipFile(archive) as z:
                self.assertIsNone(z.testzip())
                z.extractall(root)
            cli = "offerwatch_catch_ledger.cjs"

            def run(*args):
                return subprocess.check_output(args, cwd=root, timeout=12)

            self.assertEqual(
                run("node", cli, "sample"), (root / "example.csv").read_bytes()
            )
            self.assertEqual(
                json.loads(run("node", cli, "audit", "example.csv"))["needed"], 2
            )
            self.assertEqual(
                len(run("node", cli, "review", "example.csv").splitlines()), 3
            )
            self.assertEqual(
                json.loads(run("node", cli, "audit", "example.csv", "total", "1", "1"))[
                    "min"
                ],
                -1,
            )
            self.assertEqual(
                json.loads(run("node", cli, "audit", "example.csv", "run", "1", "10"))[
                    "target"
                ],
                10,
            )
            self.assertEqual(
                json.loads(run("node", cli, "queue", "example.csv", "full", "1"))[0][
                    "check"
                ],
                ["first"],
            )
            self.assertEqual(
                json.loads(
                    run(
                        sys.executable,
                        "-I",
                        "-B",
                        "offerwatch_catch_ledger_watch.py",
                        "demo",
                    )
                )["retry"],
                "confirmed",
            )
