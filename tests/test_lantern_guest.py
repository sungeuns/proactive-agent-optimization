"""Public reference checks must fail closed before and after each asynchronous call."""

import io
import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

from optional import lantern_guest_format as fmt
from optional import lantern_guest_kit as kit
from optional import lantern_guest_trial as lab
from tools import lantern_guest as g
from tools import lantern_guest_demo as demo

ID = ["demo", "ShopTrial", 10, "LOC01"]


class Guest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = self.root / "a.db"
        self.second = self.root / "b.db"
        self.paths = [self.path, self.second]
        self.samples = kit.samples()
        self.clock = 0
        self.enterContext(patch.object(g, "now", lambda: self.clock))
        self.enterContext(patch.object(g.watch.time, "time", lambda: self.clock / 1000))
        for db, cap in zip(self.paths, [100000, 99000], strict=True):
            g.join(db, ID, cap)
        self.assertFalse(self.play(0)["ready"])
        self.clock, self.msg = self.samples[1]

    def play(self, i):
        self.clock, data = self.samples[i]
        return g.process(self.paths, "demo", data)

    def test_repeat_and_second_threshold(self):
        self.assertEqual([r["slot"] for r in self.play(1)["ready"]], [0])
        self.assertFalse(self.play(1)["ready"])
        self.assertEqual([r["slot"] for r in self.play(2)["ready"]], [1])
        self.assertFalse(self.play(2)["ready"])

    def test_two_checks_one_host(self):
        other = self.root / "c.db"
        g.join(other, ID, 100001)
        self.clock, start = self.samples[0]
        g.process([other], "demo", start)
        self.clock, msg = self.samples[1]
        calls = []

        def confirm(event):
            calls.append(event["seq"])
            return msg["sample"]

        paths = [*self.paths, other]
        twice = [g.process(paths, "demo", msg["event"], confirm) for _ in range(2)]
        self.assertEqual(calls, [2])
        self.assertEqual([[r["slot"] for r in d["ready"]] for d in twice], [[0, 2], []])

    def test_no_eligible_no_query(self):
        report = g.process(
            [self.second], "demo", self.msg["event"], lambda _: self.fail("unneeded")
        )
        self.assertEqual(report["held"], [])
        self.assertEqual(report["ready"], [])

    def test_withdrawal_inside_cart(self):
        def revoke(event):
            g.peak.stop(self.path, "demo")
            return self.msg["sample"]

        row = g.process(self.paths, "demo", self.msg["event"], revoke)
        self.assertEqual(row["held"], [0])
        self.assertFalse(row["ready"])
        self.assertFalse(self.play(1)["ready"])
        self.assertEqual(self.play(2)["ready"][0]["slot"], 1)

    def test_expiry_after_begin(self):
        def delayed(msg):
            self.clock = self.msg["sample"]["at"] + 2000
            return self.msg["sample"]

        with self.assertRaises(ValueError):
            g.process(self.paths, "demo", self.msg["event"], delayed)
        with self.assertRaises(ValueError):
            g.process(self.paths, "demo", self.msg)

    def test_late_after_lock(self):
        g.accept(self.path, "demo", self.msg["event"])
        self.clock = self.msg["sample"]["at"] + 2000
        with self.assertRaises(ValueError):
            g.claim(self.path, "demo", self.msg)

    def test_failed_request_can_retry(self):
        def unavailable(msg):
            raise TimeoutError

        with self.assertRaises(TimeoutError):
            g.process(self.paths, "demo", self.msg["event"], unavailable)
        self.assertEqual(len(self.play(1)["ready"]), 1)

    def test_superseded_before_confirmation(self):
        g.accept(self.path, "demo", self.msg["event"])
        self.assertEqual(
            g.accept(self.path, "demo", self.msg["event"])["decision"], "retry"
        )
        self.clock, next_msg = self.samples[2]
        g.accept(self.path, "demo", next_msg["event"])
        with self.assertRaises(ValueError):
            g.claim(self.path, "demo", self.msg)

    def test_generic_tap_not_opted_in(self):
        path = self.root / "generic.db"
        g.watch.join(path, ID, 100000)
        self.assertEqual(g.process([path], "demo", self.msg)["held"], [0])

    def test_no_implicit_enrollment_or_gap(self):
        other = self.root / "other.db"
        g.join(other, ID, 100000)
        self.assertEqual(g.process([other], "demo", self.msg)["held"], [0])
        self.assertEqual(self.play(2)["held"], [0, 1])

    def test_no_foreign_watch(self):
        self.assertEqual(g.process(self.paths, "another", self.msg)["held"], [0, 1])
        self.assertEqual(len(self.play(1)["ready"]), 1)

    def test_evidence(self):
        for key, v in [
            ("profile", "JP"),
            ("sample.cart.quantity", True),
            ("sample.at", -1),
            ("sample.end", self.clock + 1),
            ("sample.series", "Another"),
            ("sample.rev", 1),
            ("sample.cart.id", 11),
            ("sample.cart.address_matches", False),
            ("sample.cart.sku", "LOC02"),
            ("sample.cart.totals.total_tax", "1"),
            ("sample.cart.totals.total_price", "100001"),
            ("sample.cart.errors", ["stock"]),
            ("event.rev", True),
            ("event.expires", self.clock // 1000),
            ("event.fee", 1),
            ("sample.extra", 0),
            ("event.budget", 100000),
            ("sample", None),
        ]:
            data = deepcopy(self.msg)
            keys = key.split(".")
            target = data
            for k in keys[:-1]:
                target = target[k]
            target[keys[-1]] = v
            with self.subTest(key=key), self.assertRaises(ValueError):
                g.validate(data)

    def test_bounded_and_unambiguous_lines(self):
        for text in [b'{"x":1,"x":2}\n', b"{}", b" " * 5000 + b"{}\n", b"[" * 5000]:
            with self.assertRaises(ValueError):
                list(g.lines(io.BytesIO(text)))
        for paths in [[], [self.path, self.path], [self.path] * 101]:
            with self.assertRaises(ValueError):
                g.process(paths, "demo", self.msg)

    def test_replay_with_exact_slot_truth(self):
        amounts = lab.run.LIMITS
        result = demo.replay(self.samples, amounts)
        self.assertEqual(
            (
                result["seller_checks"],
                result["if_grouped_on_demand"],
                result["if_individual"],
            ),
            (10, 10, 300),
        )
        self.assertEqual(
            [len(lst) for lst in result["matches_by_slot"]],
            [
                sum(
                    m["event"]["unit"] + m["event"]["fee"] <= cap < m["event"]["prev"]
                    for _, m in self.samples[1:]
                )
                for cap in amounts
            ],
        )


class Evidence(unittest.TestCase):
    def test_proof_cost_and_deadline(self):
        data = lab.results()
        self.assertEqual(
            [r["timely"] for r in data["burst"]], [15, 48, 100, 100, 44, 15]
        )
        self.assertEqual(
            [r["carts"] for r in data["complete"]], [100, 4, 1, 1, 1, 1, 4, 100, 0, 1]
        )
        self.assertEqual(sum("screen_ms" in r for r in data["trace"]), 7)
        self.assertEqual(sum(r["count"] for r in data["trace"]), 300)

    def test_display_tamper(self):
        data = lab.load("sequence")
        data["rows"][1]["screen"][1][0][1] = "LOC02-100000exact"
        with self.assertRaises(ValueError):
            lab.sequence(data)

    def test_cart_tamper(self):
        data = lab.load("complete")
        data["runs"][1]["attempts"][0]["proofs"][0][1]["cart"]["errors"] = [1]
        with self.assertRaises(ValueError):
            lab.pressure(data)

    def test_matched_formats(self):
        result = fmt.compute()
        self.assertEqual(fmt.OUT.read_bytes(), fmt.canonical(result))
        for table in [*result["limits"].values(), result["all"]]:
            for name in ("pair", "current"):
                self.assertEqual(table["html_" + name], table["json_" + name])
        self.assertEqual(result["all"]["html_current"]["correct"], 120)
        self.assertEqual(result["all"]["html_pair"]["correct"], 300)
        self.assertEqual(result["all"]["every"]["duplicates"], 430)

    def test_extracted_kit(self):
        html, raw = kit.build()
        with (
            tempfile.TemporaryDirectory() as work,
            zipfile.ZipFile(io.BytesIO(raw)) as z,
        ):
            self.assertIsNone(z.testzip())
            z.extractall(work)
            root = Path(work) / kit.NAME
            self.assertEqual((root / "docs/lantern-guest.ko.html").read_bytes(), html)
            for limits, totals in [
                ([100000, 100001, 96000], [7, 6, 0]),
                ([96000, 96000], [0, 0]),
            ]:
                output = subprocess.check_output(
                    [
                        sys.executable,
                        "-I",
                        "-B",
                        "tools/lantern_guest_demo.py",
                        *map(str, limits),
                    ],
                    cwd=root,
                    timeout=8,
                )
                report = json.loads(output)
                self.assertEqual(
                    [len(row) for row in report["matches_by_slot"]], totals
                )
                self.assertEqual(report["if_grouped_on_demand"], max(totals))
                self.assertTrue(report["offline"])
