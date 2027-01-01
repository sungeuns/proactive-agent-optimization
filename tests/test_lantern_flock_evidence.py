"""Reconcile the sealed guest stress run and reject inconsistent edited copies."""

import unittest
from copy import deepcopy
from unittest.mock import patch

from optional import lantern_flock as replay


class FlockEvidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = replay.load()
        cls.runs = replay.check(cls.doc)

    def reject(self, *changes):
        """Only mutate in-memory copies. A rejection must come from the verifier."""
        for path, value in changes:
            with self.subTest(path=path):
                doc = deepcopy(self.doc)
                target = doc
                for key in path[:-1]:
                    target = target[key]
                target[path[-1]] = value
                with self.assertRaises(RuntimeError):
                    replay.check(doc)

    def test_digest_and_canonical_form_are_both_required(self):
        with patch.object(replay, "PIN", "0" * 64), self.assertRaises(RuntimeError):
            replay.load()
        with (
            patch.object(replay.lab.h.lab, "canonical", return_value=b"{}"),
            self.assertRaises(RuntimeError),
        ):
            replay.load()

    def test_seven_serial_sweeps(self):
        self.assertEqual(
            [(s["mode"], s["limit"]) for s in self.runs], list(replay.exp.CASES)
        )
        self.assertEqual(
            [s["ready"] for s in self.runs], [52, 100, 100, 100, 100, 55, 10]
        )
        self.assertEqual([s["pages"] for s in self.runs], [1, 10, 2, 2, 10, 1, 1])
        self.assertEqual(
            [s["carts"] for s in self.runs], [53, 100, 100, 100, 100, 56, 10]
        )
        self.assertEqual([s["late"] for s in self.runs], [1, 0, 0, 0, 0, 1, 0])
        self.assertEqual([s["attempted"] for s in self.runs], [100] * 6 + [10])
        self.assertTrue(
            all(s["afterReserve"] == 0 and s["lastReadyMs"] <= 11400 for s in self.runs)
        )

    def test_measured_time_bytes_and_requests(self):
        self.assertEqual(
            [s["elapsed"] for s in self.runs],
            [5050, 9729, 9164, 8983, 10075, 5062, 1050],
        )
        self.assertEqual(
            [s["wire"] for s in self.runs],
            [256551, 496995, 484261, 484343, 496937, 270960, 49663],
        )
        self.assertEqual(
            [s["requests"] for s in self.runs], [107, 210, 202, 202, 210, 113, 21]
        )
        self.assertEqual(
            (self.doc["guests"], self.doc["requests"], self.doc["orders"]),
            (620, 1277, 0),
        )
        self.assertEqual(101 + sum(s["carts"] for s in self.runs), self.doc["guests"])
        # Warm-up and catalog, then seven registrations, two HTTP calls per
        # measured guest, and one public request per batch.
        self.assertEqual(
            3 + 7 + 2 * self.doc["guests"] + sum(s["pages"] for s in self.runs),
            self.doc["requests"],
        )

    def test_shop_sources_and_scope(self):
        self.reject(
            (("writer",), "other"),
            (("sources", "tools/lantern_islands_index.py"), "other"),
            (("sources", replay.exp.PLAN), "other"),
            (("versions", "timezone"), "UTC"),
            (("versions", "php"), "other"),
            (("pages", 2, "slug"), "ow-public"),
            (("catalog", "pairs", 99, 1), "TEA-151"),
            (("catalog", "pairs", 1, 0), self.doc["catalog"]["pairs"][0][0]),
            (
                ("background", "rows", 1, "code"),
                self.doc["background"]["rows"][0]["code"],
            ),
            (("approved", "approved"), 150),
            (("approved", "page"), self.doc["pages"][2]["page"]),
            (("build", "rows"), 442),
            (("orders",), False),
            (("guests",), 619),
            (("requests",), 1278),
        )

    def test_first_exclusion_and_one_hundred_independent_controls(self):
        self.assertIsNone(self.doc["excluded"]["amounts"])
        self.assertEqual(len(self.doc["truth"]), 100)
        self.reject(
            (("excluded", "amounts"), [104200, 10000, 0, 94200]),
            (("excluded", "http", 2), 200),
            (("change", "rows", 0, "members", 100), self.doc["setup"]["ids"][220]),
            (("truth", 1), self.doc["truth"][0]),
            (("truth", 1, "start"), self.doc["truth"][0]["start"]),
            (("truth", 42, "http", 1), 200),
            (("truth", 99, "amounts", 2), False),
            (("truth", 99, "amounts", 3), 94200.0),
            (("truth", 99, "code"), self.doc["background"]["rows"][1]["code"]),
            (("truth", 99, "Cart-Token"), "unexpected"),
            (("truth",), self.doc["truth"][:-1]),
        )

    def test_baseline_membership_and_immutable_deadline(self):
        row = ("rows", 2)
        source = self.doc["rows"][2]
        self.reject(
            (row + ("mode",), "single"),
            (
                row + ("previous", "rows", 0, "members"),
                source["change"]["rows"][0]["members"],
            ),
            (row + ("baseline", "data", "content", "rendered"), ""),
            (row + ("change", "rows", 0, "end"), source["due"] // 1000 + 12),
            (row + ("due",), source["due"] - 1),
            (row + ("start",), source["due"] - 1),
            (row + ("limit",), 10),
            (row + ("batches",), source["batches"][:1]),
            (("rows", 6, "limit"), 100),
            (("rows",), self.doc["rows"][:-1]),
        )

    def test_public_and_private_response_binding(self):
        root = ("rows", 1, "batches", 1)
        bill = root + ("carts", 0)
        payload = root + ("results", 0, 1)
        self.reject(
            (root + ("read", "cache"), None),
            (root + ("read", "n"), 2),
            (root + ("read", "path"), "/wp/v2/pages/1"),
            (root + ("read", "data", "content", "protected"), True),
            (root + ("read", "data", "content", "rendered"), ""),
            (root + ("read", "data", "extra"), 0),
            (bill + ("sku",), "TEA-51"),
            (bill + ("item",), self.doc["catalog"]["pairs"][0][0]),
            (bill + ("http", 2), 400),
            (bill + ("wire",), 0),
            (bill + ("amounts", 2), 2500),
            (bill + ("amounts", 0), 104201),
            (bill + ("amounts", 1), 10001),
            (payload + ("until",), self.doc["background"]["rows"][0]["end"] * 1000),
            (payload + ("sku",), "TEA-51"),
            (payload + ("krw",), 94200.0),
            (payload + ("coupon",), self.doc["background"]["rows"][1]["code"]),
            (("rows", 1, "repeat", 99, 0), "ready"),
            (("rows", 1, "repeat"), [["spent", None]] * 99),
        )

    def test_late_cart_never_promoted_even_with_adjusted_repeat(self):
        for index in (0, 5):
            doc = deepcopy(self.doc)
            row = doc["rows"][index]
            group = row["batches"][0]
            final = len(group["carts"]) - 1
            bill = group["carts"][final]
            self.assertGreater(bill["finish"], group["read"]["start"] + 5000)
            group["results"][final][:2] = [
                "ready",
                {
                    **group["results"][0][1],
                    "sku": bill["sku"],
                },
            ]
            row["repeat"].append(["spent", None])
            with self.assertRaises(RuntimeError):
                replay.check(doc)

    def test_internal_clock_can_start_after_outer_batch_timestamp(self):
        # The reader starts after binding 100 subscriptions and before the
        # public GET. Move the final successful check to the latest possible
        # deadline, then one ms past it. Keep the following late cart serial.
        doc = deepcopy(self.doc)
        group = doc["rows"][5]["batches"][0]
        last = len(group["carts"]) - 2
        bound = group["read"]["start"] + 5000
        self.assertGreater(bound, group["start"] + 5000)
        for instant in (bound, bound + 1):
            group["carts"][last]["finish"] = instant
            group["results"][last][2] = instant
            group["carts"][last + 1]["start"] = instant
            if instant == bound:
                self.assertEqual(replay.check(doc)[5]["ready"], 55)
            else:
                with self.assertRaisesRegex(RuntimeError, "late candidate"):
                    replay.check(doc)

    def test_cannot_invent_early_refusal_or_reuse_cart(self):
        root = ("rows", 4, "batches", 1)
        group = self.doc["rows"][4]["batches"][1]
        self.reject(
            (root + ("results", 0), ["retry", None, group["results"][0][2]]),
            (root + ("results", 1, 2), group["carts"][1]["finish"] - 1),
            (root + ("carts", 1), group["carts"][0]),
            (root + ("carts",), group["carts"][:-1]),
            (root + ("results",), group["results"][:-1]),
        )

    def test_paced_break_requires_insufficient_remaining_time(self):
        doc = deepcopy(self.doc)
        group = doc["rows"][2]["batches"][0]
        # Keeping the same finished time but pretending the last cart took
        # one millisecond would leave room for another attempt in this group.
        bill = group["carts"][-1]
        bill["start"] = bill["finish"] - 1
        self.assertLess(group["finish"] + 1, group["start"] + 5000)
        with self.assertRaisesRegex(RuntimeError, "stopped too early"):
            replay.check(doc)


if __name__ == "__main__":
    unittest.main()
