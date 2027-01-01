"""Regression and counterexamples against local, pre-delivery observations only."""

import hashlib
import json
import unittest

from optional.woo import devnet as lab


class Devnet(unittest.TestCase):
    def test_sources_and_aggregate_protocol(self):
        expected = {
            lab.EDGE: "6119fbadf66ce8b10c88c1886eee5c47488b894730579a1a67f3815616da8785",
            lab.RESULT: "c82290ed98567eb01d759cae8c5ddae8c39f680e97cad90a55b729d58a140c9c",
            lab.CLOCK: "7a5084f333bccd186d396308b30de4706161e4064170b4c7bd4d7390e0916b0f",
        }
        for p, digest in expected.items():
            raw = p.read_bytes()
            self.assertEqual(hashlib.sha256(raw).hexdigest(), digest)
            self.assertEqual(lab.load_checked(p)["registrations"], 84)
            for key in (
                b"@",
                b"nonce",
                b"token",
                b"cookie",
                b"postcode",
                b"unsubscribe",
                b"recipient",
            ):
                self.assertNotIn(key, raw.lower())

    def test_same_prices_in_carts_even_when_mail_changes(self):
        a, b = map(lab.load_checked, (lab.EDGE, lab.RESULT))
        self.assertEqual(a["quotes"], b["quotes"])
        for sample in (a, b):
            self.assertEqual(len(sample["batches"]["direct"]["messages"]), 22)
        self.assertEqual(
            [len(s["batches"]["scheduled"]["messages"]) for s in (a, b)], [0, 22]
        )
        self.assertEqual(lab.score(a)["all"], lab.score(b)["all"])
        self.assertEqual(lab.score(a)["110000"]["missed"], 7)

    def test_cost_and_coverage(self):
        result = lab.score(lab.load_checked(lab.RESULT))
        self.assertEqual(
            result["all"], {"checks": 32, "valid": 14, "over": 18, "missed": 0}
        )
        self.assertEqual(
            result["100000"], {"checks": 16, "valid": 6, "over": 10, "missed": 8}
        )
        self.assertEqual(
            result["110000"], {"checks": 28, "valid": 14, "over": 14, "missed": 0}
        )
        self.assertEqual(
            result["rule-110000"], {"checks": 14, "valid": 14, "over": 0, "missed": 0}
        )

    def test_disjoint_price_ranges(self):
        rows = lab.load_checked(lab.RESULT)["quotes"]["direct"]
        for country, which in [("KR", [0, 3, 4, 5, 6]), ("JP", [0, 6])]:
            possible = [
                i for i in range(8) if rows[f"D{i}-{country}"]["total"] <= 100000
            ]
            self.assertEqual(possible, which)
            self.assertFalse(
                any(
                    possible == [i for i, p in enumerate(lab.VALUES) if p <= cap]
                    for cap in [0, *lab.VALUES]
                )
            )

    def test_mail_trigger_does_not_certify_availability(self):
        d = lab.load_checked(lab.RESULT)
        held = d["batches"]["held"]
        self.assertEqual(sum(k.startswith("STOCK-") for k, _ in held["messages"]), 4)
        self.assertEqual(d["quotes"]["held"]["STOCK-KR"]["status"], "unavailable")
        self.assertFalse(any(k.startswith("WAIT-") for k, _ in held["messages"]))
        self.assertEqual(
            [v for k, v in held["messages"] if k.startswith("CHANGE-")], [95000] * 4
        )
        self.assertEqual(
            [
                d["quotes"][phase]["SHIP-JP"]["total"]
                for phase in ("shipping", "new_terms")
            ],
            [105000, 90000],
        )
        self.assertEqual(d["shipping_idle"], [])
        self.assertEqual(
            d["batches"]["shipping"]["messages"], d["batches"]["reselected"]["messages"]
        )

    def test_late_price_checked_when_updated(self):
        d = lab.load_checked(lab.RESULT)
        b = d["batches"]["late"]
        self.assertEqual((b["queued"], b["messages"]), (4, []))
        self.assertEqual(len(d["batches"]["reopened"]["messages"]), 4)
        self.assertEqual(d["reopened_idle"], [])

    def test_detect_price_or_timing_disagreement(self):
        for kind in ("late", "stock", "duplicate", "target", "timing"):
            d = json.loads(lab.RESULT.read_bytes())
            if kind == "late":
                d["batches"]["late"]["messages"] = [["LATE-KR-100000", 100000]]
            if kind == "stock":
                d["snapshots"]["held"]["products"]["STOCK"][1] = True
            if kind == "duplicate":
                d["batches"]["direct"]["repeat"] = [["D0-KR-110000", 95000]]
            if kind == "target":
                d["batches"]["scheduled"]["messages"][0][1] += 1
            if kind == "timing":
                d["window"]["selected"] = 50000
            with self.subTest(kind=kind), self.assertRaises(ValueError):
                lab.verify(d)

    def test_stale_edit_price_cannot_be_dropped_from_evidence(self):
        d = lab.load_checked(lab.CLOCK)
        e = d["events"]["expired"]
        self.assertEqual(len(e["messages"]), 16)
        self.assertEqual(e["carts"]["S0"]["total"], 140000)
        self.assertEqual(e["prices"]["S0"], [150000, 100000, 100000])
        e["prices"]["S0"][1] = 150000
        with self.assertRaises(ValueError):
            lab.verify_clock(d)
