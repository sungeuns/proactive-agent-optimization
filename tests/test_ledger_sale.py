"""Test coverage, local consent, bounded history, cart binding and independent regrading."""

import copy
import json
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from optional import ledger_check as check
from tools import ledger_kit as kit
from tools import ledger_sale as w
from tools.ledger_demo import BASE, Cart, checkout, demo, grant, packet


class Watch(unittest.TestCase):
    def setUp(self):
        self.stamp = BASE * 1000
        root = self.enterContext(tempfile.TemporaryDirectory())
        self.folder = Path(root) / "watch"
        self.enterContext(patch.object(w.c, "millis", lambda: self.stamp))
        self.enterContext(patch.object(w.n.k.s, "quote", checkout))
        w.begin(self.folder, grant(), "price")
        self.stamp += 30000
        self.msg = packet([(5, 97501)])
        self.calls = []

    def run_cart(self, notice=None, signed=None):
        notice = notice or self.msg

        def factory(origin):
            self.calls.append(origin)
            return Cart(signed or notice)

        return w.hear(self.folder, notice, factory)

    def test_missed_is_not_a_new_permission(self):
        msg = packet([(8, 97500), (20, 98500)])
        self.assertEqual(self.run_cart(msg)["state"], "missed")
        self.assertEqual(self.run_cart()["state"], "conflict")
        self.assertEqual(self.run_cart(packet([], 29))["state"], "old")
        self.assertFalse(self.calls)

    def test_older_proof_on_one_side_of_registration(self):
        book = {"since": 1, "closed": [[100, 97500]]}
        for ms in (99000, 100000, 101100, 101999):
            self.assertEqual(w.prior(book, ms, 97500), "edge")
        self.assertIsNone(w.prior(book, 102000, None))
        self.assertIsNone(w.prior(book, 101100, 97499))
        self.assertEqual(w.prior(book, 98999, None), "missed")

    def test_retention_boundary(self):
        msg = packet([])
        msg["history"]["since"] = BASE - 1
        self.assertEqual(self.run_cart(msg)["state"], "gap")
        self.assertEqual(w.prior({"since": 100, "closed": []}, 101999, None), "gap")
        self.assertIsNone(w.prior({"since": 100, "closed": []}, 102000, None))
        self.assertFalse(self.calls)

    def test_invalid_history(self):
        first = BASE + 3
        for diff in (
            {"closed": [[first, 97500], [first + 1, 97500]]},
            {"closed": [[first, 97500], [first, 98000]]},
            {"closed": [[first, 97500], [first - 1, 98000]]},
            {"closed": [[first, True]]},
            {"closed": [[BASE - 61, 97500]]},
            {"closed": [[BASE + 28, 97500]]},
            {"closed": [[BASE - 60 + i, 97500 + i] for i in range(65)]},
            {"closed": [[first, 97500, 1]]},
            {"closed": "[]"},
            {"v": True},
            {"instance": "other"},
            {"sku": "LEAD-B"},
            {"since": BASE + 28},
        ):
            msg = copy.deepcopy(self.msg)
            msg["history"].update(diff)
            with self.subTest(diff=diff), self.assertRaises(ValueError):
                self.run_cart(msg)
        self.assertFalse(self.calls)

    def test_mismatch_in_last_response_costs_one_check(self):
        with self.assertRaises(ValueError):
            self.run_cart(signed=packet([(5, 97500)]))
        self.assertEqual(self.run_cart()["state"], "duplicate")
        self.assertEqual(len(self.calls), 1)
        self.assertFalse(w.n.current(self.folder / "device")["sent"])

    def test_revoke_and_minimal_permission(self):
        with self.assertRaises(ValueError):
            w.begin(self.folder.parent / "bad", grant(), "any")
        self.assertEqual(w.stop(self.folder)["hide"], [1])
        with self.assertRaises((ValueError, KeyError)):
            self.run_cart()
        for folder in (self.folder, self.folder / "device"):
            self.assertEqual(w.memory.current(folder), {"stopped": True})
        self.assertFalse(self.calls)

    def test_target_cancel(self):
        self.assertEqual(self.run_cart()["state"], "checked")
        void = {
            "origin": w.c.LAB,
            "product": 11,
            "cancel": self.msg["offer"]["instance"],
            "read": BASE + 30,
        }
        self.assertEqual(w.hear(self.folder, void)["hide"], [1])
        self.assertEqual(self.run_cart()["state"], "old")
        self.assertEqual(len(self.calls), 1)

    def test_parallel_once(self):
        with ThreadPoolExecutor(5) as pool:
            replies = list(pool.map(lambda _: self.run_cart(), range(5)))
        self.assertEqual(sum(bool(reply["alerts"]) for reply in replies), 1)
        self.assertEqual(self.calls, [w.c.LAB])

    def test_coverage_restored_but_after_grant(self):
        self.assertEqual(self.run_cart()["state"], "checked")
        self.stamp += 2000
        later = packet([], 32)
        later["history"]["since"] = BASE + 5
        self.assertEqual(self.run_cart(later)["hide"], [1])
        self.assertEqual(len(self.calls), 1)

    def test_public_sample_and_cart_not_interchangeable(self):
        raw = {
            "id": 11,
            "sku": "LEAD-B",
            "prices": {
                "price": "97500",
                "currency_code": "KRW",
                "currency_minor_unit": 0,
            },
            "on_sale": True,
            "extensions": {
                "offerwatch-next": self.msg["offer"],
                w.FIELD: self.msg["history"],
            },
        }

        def read():
            return w.sample(
                w.c.LAB, 11, "LEAD-B", lambda _: lambda path: (w.c.compact(raw), None)
            )

        self.assertEqual(read(), self.msg)
        raw["extensions"][w.FIELD] = []
        with self.assertRaises(ValueError):
            read()
        del raw["extensions"][w.FIELD]
        with self.assertRaises(KeyError):
            read()

    def test_zip(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / kit.ZIP.name
            dest.write_bytes(kit.package())
            reply = subprocess.check_output(
                [sys.executable, "-I", "-B", dest, "demo"], cwd=tmp
            )
            result = json.loads(reply)
            self.assertEqual(result, demo())
            decisions = result["decisions"]
            self.assertEqual(
                decisions["too_expensive"], {"price": "checked", "episode": "missed"}
            )
            self.assertEqual(decisions["matched_then_expensive"]["price"], "missed")


class Trial(unittest.TestCase):
    def test_displays(self):
        summary = check.verify(json.loads(check.live.REPORT.read_bytes()))
        for path, n in [
            ("latest", 5),
            ("one", 3),
            ("price", 2),
            ("episode", 1),
            ("html", 0),
            ("below", 0),
            ("stop", 0),
        ]:
            lanes = [v["lanes"][path] for v in summary.values()]
            self.assertEqual(sum(lane["visible"] >= 3000 for lane in lanes), n)
            self.assertEqual(sum(lane["requests"] for lane in lanes), n * 3)

    def test_independent_evidence(self):
        for field in (
            "cart",
            "copy",
            "seen",
            "hidden",
            "frames",
            "request",
            "cancel",
            "kit",
        ):
            data = json.loads(check.live.REPORT.read_bytes())
            row = data["cases"]["twice"]
            lane = row["lanes"]["latest"]
            if field == "cart":
                row["log"][2]["cart"]["total"] += 1
            elif field == "copy":
                row["packet"]["history"]["closed"] = row["packet"]["history"]["closed"][
                    -1:
                ]
            elif field == "seen":
                row["lanes"]["one"]["check"]["state"] = "missed"
            elif field == "hidden":
                data["restart"][w.FIELD]["closed"] = [
                    [data["restart"][w.FIELD]["since"], 99000]
                ]
            elif field == "frames":
                lane["frames"]["states"][1][1] = "wrong"
            elif field == "request":
                lane["check"]["traffic"][1][2] = 500
            elif field == "cancel":
                lane["cancel"]["hide"] = []
            else:
                data["kits"][0] = ""
            with self.subTest(field=field), self.assertRaises(ValueError):
                check.verify(data)
