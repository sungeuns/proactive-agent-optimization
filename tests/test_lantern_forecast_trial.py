"""Independent comparisons of identical visible content and actual due times."""

import copy
import itertools
import json
import re
import unittest
from datetime import datetime, timezone

from optional import lantern_forecast_trial as t
from tools import lantern_forecast as f
from tools import lantern_forecast_seller as s

TIME = "2030-05-12T06:00:00Z"
SKU = "LEAD-B"


class Merchant(unittest.TestCase):
    def test_same_text(self):
        labels = set()
        for mode in ("plain", "time", "json"):
            card = f.block(SKU, TIME, mode, approved=True)
            labels.add(re.sub("<[^>]+>", "", card.partition("<script")[0]))
            self.assertNotIn("97500", card)
            self.assertEqual(
                f.hint(card, SKU, korean=True), int(f.stamp(TIME).timestamp()) * 1000
            )
            self.assertEqual(f.hint(card, SKU) is None, mode == "plain")
            for bad in ("OTHER", "lead-b"):
                with self.assertRaises(ValueError):
                    f.hint(card, bad, korean=True)
        self.assertEqual(
            labels, {"다음 가격 확인 예정 · 한국 시각 2030년 05월 12일 15시 00분 00초"}
        )

    def test_no_unapproved_export(self):
        for approved in [False, 1, None, "yes"]:
            self.assertEqual(f.block(SKU, TIME, "json", approved=approved), "")
        for k in ("</script>", "a/", "", True, "A\n", "b "):
            with self.assertRaises(ValueError):
                f.block(k, TIME, "json", approved=True)
        for k in ("time", "json"):
            src = f.block(SKU, TIME, k, approved=True)
            for bad in (
                src.replace("15시", "13시"),
                src.replace("06:00", "06:01"),
                src + src,
                src + " ",
                src.replace(TIME, "2025-02-29T06:00:00Z"),
            ):
                with self.assertRaises(ValueError):
                    f.hint(bad, SKU)

    def check_offer(self, source=None, **kw):
        opts = {"sku": SKU, "current": 111000, "now": "2030-05-12T14:00:00+09:00"} | kw
        return s.audit(s.SAMPLE.read_bytes() if source is None else source, **opts)

    def test_preflight(self):
        before = self.check_offer()
        self.assertFalse(before["notify"])
        self.assertEqual(before["markup"], "")
        self.assertEqual(
            before["review"],
            ["first_future", "first_price_mismatch", "multiple_offers"],
        )
        with_hint = self.check_offer(approved_time=TIME)
        self.assertEqual(
            f.hint(with_hint["markup"], SKU), int(f.stamp(TIME).timestamp()) * 1000
        )
        self.assertTrue(
            self.check_offer(now=TIME, current=97500)["current_confirmed_in_input"]
        )
        self.assertIn(
            "first_expired", self.check_offer(now="2030-05-12T07:00:00Z")["review"]
        )
        for opts in (
            {"approved_time": "2030-05-12T07:00:00Z"},
            {"current": 97500, "approved_time": TIME},
            {"sku": "B"},
            {"now": "2030-05-12"},
            {"now": "2030-05-12T14:00:00-00:00"},
        ):
            with self.assertRaises(ValueError):
                self.check_offer(**opts)

    def test_ambiguous(self):
        src = s.SAMPLE.read_bytes()
        for bad in (
            src.replace(b'"sku"', b'"sku":"B","sku"'),
            src.replace(b"KRW", b"USD"),
            src.replace(b"InStock", b"Unknown"),
            src.replace(b'"97500"', b"975.0"),
            src.replace(b'"offers"', b'"offers":null,"offers"'),
            b"{" * 160000,
        ):
            with self.assertRaises(ValueError):
                self.check_offer(bad)
        doc = json.loads(src)
        doc["offers"].append(doc["offers"][-1])
        self.assertFalse(
            self.check_offer(json.dumps(doc).encode())["current_confirmed_in_input"]
        )

    def test_actual_pages(self):
        for again in (False, True):
            d = t.load(again)
            for r in d["cases"]:
                for sample in r["reads"]:
                    start, page, _ = sample["page"]
                    snapshot = page["schema"]
                    now = datetime.fromtimestamp(start // 1000, timezone.utc).strftime(
                        f.ISO
                    )
                    actual = snapshot["offers"][0]["price"]
                    audit = self.check_offer(
                        json.dumps(snapshot).encode(), current=actual, now=now
                    )
                    self.assertFalse(audit["notify"])
                    self.assertIn("date_only_not_used_for_timing", audit["review"])
                    self.assertEqual(audit["markup"], "")
                    bad = copy.deepcopy(snapshot)
                    bad["offers"][0]["priceSpecification"][0]["price"] = "1"
                    with self.assertRaises(ValueError):
                        self.check_offer(
                            json.dumps(bad).encode(), current=actual, now=now
                        )


class Watch(unittest.TestCase):
    def test_receipt_integrity(self):
        for run in [False, True]:
            doc = t.load(run)
            scores = t.verify(doc)
            self.assertEqual(len(scores), 16 if run else 12)
            for field in ("time", "json", "korean"):
                self.assertEqual(t.summary(scores)[field]["false"], 0)
            for name in (
                "db",
                "requests",
                "title",
                "hint",
                "screen",
                "cart",
                "clock",
                "schedule",
                "code",
            ):
                sample = copy.deepcopy(doc)
                case = sample["cases"][0]
                row = next(
                    u for b in case["reads"] for u in b["users"] if "screen" in u
                )
                if name == "db":
                    row["db"]["total"] += 1
                if name == "title":
                    row["db"]["title"] = "wrong"
                if name == "hint":
                    row["hint"] = 100
                if name == "requests":
                    row["db"]["requests"][0][1] = "0" * 64
                if name == "screen":
                    row["screen"][1][2][1] = "wrong"
                if name == "cart":
                    row["cart"][1]["total"] += 1
                if name == "clock":
                    row["decision"] += 20000
                if name == "schedule":
                    case["reads"][1]["target"] += 1
                if name == "code":
                    sample["sources"].clear()
                with self.assertRaises(ValueError):
                    t.verify(sample)

    def test_fixed_limit(self):
        events = [2, 8, 6, 4, 10, 6, 10, 2, 6]
        for delay in (0, 500, 1000, 1400):
            best = max(
                sum(
                    any(1000 * x <= a and a + delay < 1000 * (x + 3) for a in pair)
                    for x in events
                )
                for pair in itertools.combinations(range(0, 14000, 100), 2)
            )
            self.assertEqual(t.best_fixed(delay)[0], best)

    def test_timing(self):
        self.assertEqual(f.schedule(100, 10, 2100, 0), 2600)
        self.assertEqual(f.schedule(100, 10, None, 0), 4600)
        self.assertEqual(f.schedule(100, 4700, 6100, 1), 6600)
        for bad in (1, None, False):
            self.assertIsNone(f.schedule(100, 10, 2100, 0, allowed=bad))
        self.assertIsNone(f.schedule(100, 11000, None, 1))
        self.assertIsNone(f.schedule(100, 4700, 6100, 2))

    def test_cart(self):
        record = t.load()["cases"][0]["active"][1] | {"quantity": 1}
        opts = {
            "now": 1099,
            "start": 10,
            "end": 2000,
            "allowed": True,
            "notified": True,
        }

        def decision(row, **kwargs):
            return f.eligible(row, SKU, 97500, 100000, **(opts | kwargs))

        self.assertTrue(decision(record))
        for k, v in (
            ("sku", "LEAD-A"),
            ("quantity", True),
            ("currency", "USD"),
            ("shipping", 0),
            ("total", 100001),
            ("fee", 1),
        ):
            self.assertFalse(decision(record | {k: v}))
        self.assertFalse(decision(record, allowed=False))
        self.assertFalse(decision(record, notified=False))
        self.assertFalse(decision(record, now=1100))
        self.assertFalse(decision(record, now=9))
        for val in (-1, "0", True):
            with self.assertRaises(ValueError):
                decision(record | {"fee": val})
