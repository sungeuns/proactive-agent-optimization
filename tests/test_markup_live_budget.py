import json
import unittest
from copy import deepcopy

from optional import markup_live as live
from optional import markup_live_budget as replay
from optional import markup_live_kit as kit


class LiveBudgetTest(unittest.TestCase):
    def test_same_paths_except_packing_disclosure(self):
        result = replay.report()
        self.assertEqual(result, json.loads(replay.OUT.read_bytes()))
        expected = {
            "plain": ((6, 2, 2), (10, 6, 6)),
            "wait": ((6, 5, 4), (6, 5, 4)),
            "unit": ((6, 2, 2), (7, 3, 3)),
            "rate": ((6, 4, 4), (8, 6, 6)),
            "shipping": ((5, 4, 4), (5, 4, 4)),
            "terms": ((6, 5, 5), (7, 6, 6)),
            "lag": ((4, 3, 2), (4, 3, 2)),
            "amount": ((6, 6, 6), (6, 6, 6)),
        }
        for rule, pair in expected.items():
            for cap, (checks, hits, first) in enumerate(pair, 1):
                self.assertEqual(
                    result["budgets"][str(cap)][rule],
                    {"checks": checks, "hits": hits, "first_hit": first},
                )

    def test_history_only_bound_excludes_case_name_and_order(self):
        cases = live.parse(live.measured("first").read_bytes())["cases"][:6]
        traces = [case["phases"] for case in cases]
        result = replay.one_check(traces, "plain")
        self.assertEqual(result["attainable"], [[2, 2], [3, 3], [4, 3], [5, 4]])
        self.assertEqual(result["strategies"], 4)
        self.assertEqual(replay.one_check(list(reversed(traces)), "plain"), result)
        self.assertEqual(replay.one_check(traces, "rate")["max_first_hit"], 5)
        self.assertEqual(replay.one_check(traces, "terms")["max_hits"], 5)
        self.assertEqual(replay.one_check(traces, "amount")["max_first_hit"], 6)
        for rule in ("shipping", "terms", "lag"):
            relabeled = deepcopy(traces)
            for phases in relabeled:
                for p in phases:
                    p["version"] = "random" + p["version"]
                    p["allVersion"] = "random" + p["allVersion"]
            self.assertEqual(
                replay.one_check(traces, rule), replay.one_check(relabeled, rule)
            )

    def test_before_reveal_and_after_check(self):
        cases = live.parse(live.measured("first").read_bytes())["cases"]
        p = next(c["phases"] for c in cases if c["name"] == "mixed")
        self.assertEqual(replay.replay(p, "rate", 1), ([1], None))
        self.assertEqual(replay.replay(p, "rate", 2), ([1, 2], 2))
        self.assertEqual(replay.replay(p, "amount", 1), ([2], 2))
        # No available second attempt can expose a hidden fee if the
        # version only covers shipping and the first check already failed.
        self.assertEqual(replay.replay(p, "shipping", 2), ([1], None))
        with self.assertRaises(ValueError):
            replay.replay(p, "future", 1)

    def test_offline_projection_shares_only_amounts_and_decisions(self):
        s = kit.render()
        self.assertEqual(kit.OUT.read_text(encoding="utf8"), s)
        self.assertTrue(s.startswith("window.OfferLive = "))
        source = json.loads(s.split(" = ", 1)[1].removesuffix(";\n"))
        self.assertEqual(set(source), {"end", "runs", "packing"})
        for name in ("runs", "packing"):
            for group in source[name].values():
                self.assertEqual(set(group), set(live.CASES))
                for phases in group.values():
                    self.assertEqual(len(phases), 3)
                    for p in phases:
                        self.assertEqual(
                            set(p),
                            {"unit", "shipping", "fee", "total", "revoked", "lanes"},
                        )
                        self.assertEqual(set(p["lanes"]), set(live.METHODS))
                        for row in p["lanes"].values():
                            self.assertEqual(
                                set(row), {"read", "check", "received", "shown"}
                            )
                self.assertTrue(group["revoke"][2]["revoked"])
                self.assertIsNone(group["expiry"][2]["lanes"]["terms"]["shown"])
                self.assertGreaterEqual(
                    group["expiry"][2]["lanes"]["terms"]["received"], live.END
                )
