"""Offline regression checks for the captured default OpenClaw extraction experiment."""

import json
import unittest
from copy import deepcopy
from itertools import combinations

from optional import lead_agent as a


class LeadAgentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.r = json.loads(a.REPORT.read_bytes())
        cls.c = a.cases()
        cls.samples = {}
        for x, s in zip(cls.r["capture"]["out"], cls.r["scores"], strict=True):
            key = (*cls.r["pages"][x["i"]][:2], x["mode"], x["limit"])
            cls.samples[key] = x, s

    def result(self, view, case="all", limit=1536, mode=None):
        return self.samples[(case, view, mode, limit)][1]

    def test_verify_every_digest_against_recorded_woo_shop(self):
        self.assertEqual(self.r, a.report(self.r["capture"]))
        self.assertEqual(len(self.samples), 864)
        self.assertEqual(sum(len(x["reads"]) for x, s in self.samples.values()), 411)
        for fragment in (
            "BOARD-",
            "offerwatch.invalid",
            "<pre>",
            "offerwatch-delivery",
        ):
            self.assertNotIn(fragment, a.REPORT.read_text())

    def test_text_has_only_one_extra_row_at_the_smallest_limit(self):
        differences = []
        for (case, view, mode, limit), (_, s) in self.samples.items():
            if mode is not None:
                continue
            text = self.result(view, case, limit, "text")
            if text != s:
                differences.append((limit, text["rows"] - s["rows"]))
        self.assertEqual(differences, [(1536, 1)] * 14)
        self.assertEqual(self.r["summary"]["text_differs"], len(differences))

    def test_reject_changed_observation(self):
        c = deepcopy(self.r["capture"])
        c["out"][0]["prefix_sha256"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "Extraction mismatch"):
            a.report(c)

    def test_full_board_and_defaults(self):
        for case in self.c:
            for view in a.VIEWS:
                score = self.result(view, case, None)
                self.assertEqual(
                    (score["exact"], score["miss"], score["false"]), (100, 0, 0)
                )
                if view in (
                    "lead",
                    "price",
                    "drop",
                    "compact",
                    "article",
                    "amount_drop",
                ):
                    self.assertEqual(score, self.result(view, case, 4096))
        for (case, view, mode, limit), (x, s) in self.samples.items():
            if mode is None:
                self.assertEqual(
                    self.samples[case, view, "markdown", limit],
                    ({**x, "mode": "markdown"}, s),
                )

    def test_readability_and_position(self):
        for limit in a.LIMITS:
            self.assertEqual(self.result("aside", limit=limit)["rows"], 0)
        self.assertEqual(
            [
                self.result(v, limit=4096)["rows"]
                for v in ("story", "table", "json", "intro", "after", "article")
            ],
            [37, 78, 42, 90, 97, 100],
        )
        self.assertEqual(self.result("hidden"), self.result("lead"))
        self.assertEqual(self.result("price")["hit"], 22)
        self.assertEqual(self.result("price", mode="text")["hit"], 23)

    def test_delivery_noise_and_rank_counterexamples(self):
        for name, found in {
            "tail": [0, 9, 0, 9],
            "noise": [0, 1, 0, 9],
            "fee": [7, 8, 0, 0],
            "all": [15, 15, 22, 22],
            "missed": [15, 19, 22, 19],
        }.items():
            self.assertEqual(
                [
                    self.result(v, name)["hit"]
                    for v in ("compact", "lead", "price", "drop")
                ],
                found,
            )
        c = self.c["fee"]
        self.assertEqual(len(c["eligible"]), 31)
        for i, sku, unit, fee, end in a.ordered("drop", c)["rows"][:22]:
            self.assertEqual(c["prior"][i], [i, sku, unit, fee + 1000, end])
            self.assertNotIn(i, c["approved"])

    def test_partial_json_and_partial_deadline(self):
        x, s = self.samples["all", "json", None, 4096]
        text = a.reconstruction("json", self.c["all"], "markdown")[: x["inline"]]
        with self.assertRaises(json.JSONDecodeError):
            json.loads(text)
        self.assertEqual(len(list(a.parse_rows(text, "json"))), s["rows"])
        truncated = a.reconstruction("lead", self.c["all"], "text")[:-1]
        self.assertEqual(len(list(a.parse_rows(truncated, "lead"))), 99)

    def test_adversary(self):
        for view in ("wrong_host", "expired"):
            s = self.result(view, limit=None)
            self.assertEqual((s["exact"], s["hit"], s["scope"]), (100, 0, False))
        self.assertEqual(self.result("lookalike")["false"], 0)
        self.assertEqual(self.result("fake", limit=None)["false"], 0)
        s = self.result("fake")
        self.assertEqual((s["wrong_amount"], s["false"]), (1, 1))

    def test_five_watch_denominators(self):
        sets = [set(g) for g in combinations(range(9), 5) if min(g) < 4]
        some = sum(bool(s & {0, 1}) for s in sets)
        complete = sum(not s & {2, 3} for s in sets)
        self.assertEqual(
            a.watches(9, 4, 2), {"possible": len(sets), "some": some, "all": complete}
        )
