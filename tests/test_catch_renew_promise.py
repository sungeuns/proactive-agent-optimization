"""Host policy limits and independent mutation checks across two paired trials."""

import copy
import json
import unittest

from optional import catch_renew_promise as price
from optional import catch_renew_timing as timing
from tools import offerwatch_renew_promise as policy

ROW = [3, 1500, 96000, 4000, True, 31500]
OFFER = {
    "scope": price.KEY,
    "revision": 3,
    "unit": 96000,
    "fee": 4000,
    "issued": 1700,
    "through": 3800,
}


class Margin(unittest.TestCase):
    def test_edge(self):
        ok = policy.accepts
        self.assertTrue(ok(price.KEY, ROW, OFFER, 2000))
        self.assertFalse(ok(price.KEY, ROW, OFFER, 2001))
        self.assertFalse(ok(price.KEY, ROW, OFFER, 1699))
        self.assertFalse(ok(price.KEY, ROW, OFFER, 2000, margin=1000))
        self.assertFalse(ok(price.KEY, ROW, OFFER, 2000, margin=True))
        self.assertFalse(ok(price.KEY, [*ROW[:4], False, 31500], OFFER, 2000))

    def test_scope_and_price_must_match_not_just_total(self):
        for offer in (
            None,
            [],
            {},
            {**OFFER, "fee": 4001, "unit": 95999},
            {**OFFER, "scope": [*price.KEY[:2], "04524"]},
            {**OFFER, "scope": ["Other", "CL-101", "63122"]},
            {**OFFER, "revision": 3.0},
            {**OFFER, "revision": 2},
            {**OFFER, "issued": 1499},
            {**OFFER, "through": 31501},
            {**OFFER, "through": 3800.0},
            {**OFFER, "budget": 100000},
        ):
            with self.subTest(offer=offer):
                self.assertFalse(policy.accepts(price.KEY, ROW, offer, 2000))

    def test_screen_inputs_against_rule(self):
        for mod in (price, timing):
            data = json.loads(mod.OUT.read_bytes())
            for c in data["main"]["cases"]:
                key, rows = price.earlier.agent.w.parse(c["latest"])
                for x in c["lanes"]:
                    if not x.get("guarded", x.get("mode") == "strict"):
                        continue
                    allowed = policy.accepts(
                        key,
                        rows[c["head"] + 2],
                        c["offer"],
                        c.get("decided", x.get("at")),
                    )
                    self.assertEqual(allowed, "send" in x)


class Archives(unittest.TestCase):
    def test_promise(self):
        self.assertEqual(
            price.summary(price.verified()),
            {
                "base": {"correct": 16, "stale": 8, "skipped": 0, "avoided": 0},
                "guarded": {"correct": 8, "stale": 4, "skipped": 8, "avoided": 4},
            },
        )

    def test_timing(self):
        results = timing.verified()
        summary = timing.summary(results)
        self.assertEqual(len(results), 56)
        for key, expected in {
            "correct": [8, 4, 8, 8],
            "stale": [6, 2, 4, 2],
            "avoided": [0, 4, 2, 4],
            "skipped": [0, 4, 0, 0],
            "carts": [7, 7, 11, 7],
        }.items():
            self.assertEqual([summary[m][key] for m in timing.MODES], expected)
        self.assertEqual(
            {r["scene"] for r in results if r["stale"] and r["mode"] == "late"},
            {"later"},
        )

    def test_mutations(self):
        for lab in (price, timing):
            original = json.loads(lab.OUT.read_bytes())
            for field in (
                "offer",
                "evidence",
                "truth",
                "duration",
                "price",
                "app",
                "scope",
                "screen",
            ):
                data = copy.deepcopy(original)
                c = next(z for z in data["main"]["cases"] if z["scene"] == "steady")
                lane = c["lanes"][0]
                if field == "offer":
                    c["offer"]["through"] -= 1
                elif field == "evidence":
                    lane["evidence"][1] -= 1
                elif field == "truth":
                    c["post"]["cart"][3] += 1
                elif field == "duration":
                    lane["close"] = lane["send"] + 100
                elif field == "price":
                    lane["card"]["total"] += 1
                elif field == "scope":
                    c["offer"]["scope"][2] = "04524"
                elif field == "app":
                    data["main"]["app"] = "wrong"
                else:
                    c["templates"][0].clear()
                with self.subTest(field=field), self.assertRaises(ValueError):
                    lab.audit(data)

    def test_late_cart_stamp_is_independent(self):
        original = json.loads(timing.OUT.read_bytes())
        for field in ("checked", "quote", "order", "mode"):
            data = copy.deepcopy(original)
            c = next(z for z in data["main"]["cases"] if z["scene"] == "breach")
            lane = next(x for x in c["lanes"] if x["mode"] == "late")
            if field == "checked":
                lane["checked"] = c["cart"]["finish"]
            elif field == "quote":
                lane["quote"] = "ready"
            elif field == "order":
                c["decided"] = c["later"]["finish"]
            else:
                lane["mode"] = "early"
            with self.subTest(field=field), self.assertRaises(ValueError):
                timing.audit(data)
