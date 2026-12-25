"""Checks for the matched HTML pilot. Uses only an ephemeral loopback server."""

import sys
import unittest
from itertools import product
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from experiments import storefront as sf


class StorefrontTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = sf.run()
        cls.cells = {(r["case"], r["arm"], r["intent"]): r for r in cls.report["rows"]}

    def test_complete_matching_and_consent(self):
        self.assertEqual(len(self.report["rows"]), 90)
        self.assertEqual(self.report["http_gets"], 144)
        self.assertEqual(
            set(self.cells),
            set(product(sf.CASES, "ABC", ("browse", "interest", "watch"))),
        )
        for (case, arm, intent), row in self.cells.items():
            with self.subTest(case=case, arm=arm, intent=intent):
                follow_up = intent == "watch" and case != "revoked"
                self.assertEqual(
                    [r["at"] for r in row["reads"]],
                    [-60, 2, 12] if follow_up else [-60],
                )
                self.assertEqual(row["reads"][0]["total"], 1_000_000)
                if not follow_up:
                    self.assertEqual(row["inbox"], {"visible": [], "cross_check": []})

    def test_real_pages_preserve_publication_arms(self):
        with sf.storefront() as fetch:
            for arm in "ABC":
                visit = fetch("on_time", arm, -60)
                self.assertIn("구매할 수 없습니다", visit)
                self.assertEqual("application/ld+json" in visit, arm != "A")
                self.assertEqual("할인 시작 예정 시각" in visit, arm == "C")
                self.assertEqual(
                    sf.OfferPage().read(fetch("freight", arm, 2)),
                    (700001, "absent" if arm == "A" else "agrees"),
                )
            self.assertIn("취소되었습니다", fetch("cancelled", "C", 2))
            with self.assertRaises(RuntimeError):
                fetch("on_time", "A", 59)

    def test_exact_local_receipts_including_faults(self):
        # Expected observations written without the grader or merchant's eligibility table.
        for (case, arm, intent), row in self.cells.items():
            if intent != "watch":
                continue
            for policy in ("visible", "cross_check"):
                at = {
                    "on_time": 2,
                    "delay_3": 12,
                    "stale_markup": 2,
                    "stale_visible": 2,
                    "both_stale": 2,
                }.get(case)
                if (
                    policy == "cross_check"
                    and arm in "BC"
                    and case in ("stale_markup", "stale_visible")
                ):
                    at = None
                expected = (
                    []
                    if at is None
                    else [{"at": at, "sku": "Q", "currency": "KRW", "total": 700000}]
                )
                self.assertEqual(row["inbox"][policy], expected, (case, arm, policy))

    def test_graded_tradeoff(self):
        for key, row in self.report["summary"].items():
            guarded = key in ("cross_check-B", "cross_check-C")
            self.assertEqual(row["eligible"], 5)
            self.assertEqual(row["hits"], 2 if guarded else 3)
            self.assertEqual(row["timely"], row["hits"])
            self.assertEqual(row["misses"], 5 - row["hits"])
            self.assertEqual(row["invalid"], 1 if guarded else 2)
            self.assertEqual(row["unauthorized"] + row["duplicates"], 0)

    def test_unknown_or_conflicting_terms(self):
        page = sf.snapshot("on_time", "B", 2)
        for old, new in [
            ("옵션 Q", "옵션 S"),
            ("재고 있음", "품절"),
            ("무료 배송", "배송비 미정"),
            ("₩700,000", "₩70,0"),
        ]:
            _, inbox = sf.observe(lambda t, a=old, b=new: page.replace(a, b), "watch")
            self.assertEqual(inbox, {"cross_check": [], "visible": []})
        for old, new in [
            ('"KRW"', '"USD"'),
            ('"Q"', '"S"'),
            ('"@type": "Product"', "BROKEN"),
            ("InStock", "OutOfStock"),
        ]:
            with self.subTest(replacement=new):
                self.assertEqual(
                    sf.OfferPage().read(page.replace(old, new)), (700000, "conflict")
                )

    def test_independent_receipt_boundaries(self):
        def receipt(at):
            return {"at": at, "sku": "Q", "currency": "KRW", "total": 700000}

        self.assertEqual(sf.score("on_time", "watch", [receipt(15)])["timely"], 0)
        bad = [
            receipt(-1),
            receipt(45),
            dict(receipt(1), sku="S"),
            dict(receipt(2), total=699999),
            dict(receipt(3), currency="USD"),
        ]
        result = sf.score("on_time", "watch", [receipt(0), receipt(44)] + bad)
        self.assertEqual(
            (result["hits"], result["duplicates"], result["invalid"]), (1, 1, 5)
        )
        self.assertEqual(sf.score("revoked", "watch", [receipt(2)])["unauthorized"], 1)
        self.assertEqual(
            sf.score("on_time", "interest", [receipt(1)])["unauthorized"], 1
        )
        self.assertEqual(sf.score("ended_at_2", "watch", [receipt(2)])["misses"], 1)

    def test_saved_report_matches_replay(self):
        self.assertEqual(sf.REPORT.read_bytes(), sf.serialize(self.report))


if __name__ == "__main__":
    unittest.main()
