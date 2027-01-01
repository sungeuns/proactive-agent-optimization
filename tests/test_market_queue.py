"""The public shortlist never selects new subscriptions or authorizes alert delivery."""

import json
import unittest
from copy import deepcopy
from pathlib import Path

from optional.sitemap_evidence import REPORT, unpack
from tools import market_queue as mq
from tools import woo_list
from tools.woo_watch import Invalid

EXAMPLES = Path(__file__).resolve().parents[1] / "examples/directory"
NOW = 1924992040


class ShopTest(unittest.TestCase):
    def setUp(self):
        self.old, self.current, self.local, self.board = [
            mq.load(EXAMPLES / (k + ".json"))
            for k in ("earlier", "current", "local", "drops")
        ]

    def plan(self, clock=NOW, budget=2):
        return mq.shortlist(self.board, self.local, clock, 30, budget)

    def test_approval_stays_local(self):
        self.assertEqual(self.board, mq.bulletin(self.old, self.current))
        self.assertNotIn("limit", json.dumps(self.board))
        self.assertNotIn("150000", json.dumps(self.board))
        selection = self.plan()
        self.assertEqual(
            selection,
            {
                "purpose": "read_current_public_offers_only",
                "used": 2,
                "planned": [{"line": 3, "reason": "lower", "possible": 2}],
                "deferred": 3,
                "needs_full_refresh": [],
            },
        )
        self.assertFalse(
            any(
                word in json.dumps(selection)
                for word in ("market", "sku", "limit", "south", "100000")
            )
        )
        self.local.pop(2)
        self.assertEqual(
            self.plan()["planned"], [{"line": 3, "reason": "lower", "possible": 1}]
        )
        for row in self.local[2]["watches"]:
            row.update(max_discount_krw=4999)
        self.assertEqual(self.plan()["planned"][0]["reason"], "rotation")

    def test_cold_start_stale_gap_and_missed_update(self):
        self.assertEqual(self.plan(budget=1)["planned"], [])
        for clock in (NOW - 11, NOW + 20, NOW + 55):
            self.assertEqual(self.plan(clock)["needs_full_refresh"], [1, 2, 3, 4])
        self.assertFalse(self.plan(NOW + 19)["needs_full_refresh"])
        self.local[2]["last_observed"] -= 1
        self.local[3]["last_observed"] += 30
        self.board["shops"].pop(0)
        self.assertEqual(self.plan()["needs_full_refresh"], [1, 3, 4])
        self.assertEqual(self.plan(budget=5)["planned"][1]["reason"], "gap")

    def test_prior_gap_has_lower_priority_and_never_releases_old_price(self):
        prior = deepcopy(self.old)
        for row in prior:
            row["observed"] -= 60
            row["until"] -= 60
        self.old[3]["items"].pop(0)
        self.board = mq.bulletin(self.old, self.current, [prior])
        self.assertEqual(self.board["shops"][3]["returns"], [[11, "A", 105000]])
        plan = mq.shortlist(self.board, self.local, NOW, 30, 5, candidates_only=True)
        self.assertEqual([r["reason"] for r in plan["planned"]], ["lower", "returns"])
        self.assertEqual(plan["used"], 3)
        self.assertEqual(plan["needs_full_refresh"], [])
        self.board["shops"][3]["lower"].append([11, "A", 105000])
        with self.assertRaises(Invalid):
            self.plan()
        prior[3]["items"][0][1] = "RETIRED"
        self.assertFalse(
            mq.bulletin(self.old, self.current, [prior])["shops"][3]["returns"]
        )
        with self.assertRaises(Invalid):
            mq.bulletin(self.old, self.current, [prior, prior])

    def test_binding_and_stock(self):
        self.current[2]["items"][0][-1] = 0
        self.current[2]["items"][1][1] = "B2"
        self.assertEqual(mq.bulletin(self.old, self.current)["shops"][2]["lower"], [])
        self.local[2]["watches"][1]["sku"] = "B2"
        self.assertEqual(self.plan()["needs_full_refresh"], [3])
        self.assertEqual(self.plan()["planned"][0]["line"], 4)

    def test_invalid_documents(self):
        def duplicate(data):
            data["shops"].append(data["shops"][1])

        for bad in (
            duplicate,
            lambda d: d.update(currency="USD"),
            lambda d: d.update(meta=1),
            lambda d: d["shops"][0].update(since=False),
            lambda d: d["shops"][0].update(until=NOW - 10),
            lambda d: d["shops"][0].update(lower=[[1, "A", False]]),
            lambda d: d["shops"][0].update(lower=[[1, "A", 1], [1, "B", 2]]),
            lambda d: d["shops"][0].update(lower=[[1, "A", 1], [2, "a", 2]]),
        ):
            doc = deepcopy(self.board)
            bad(doc)
            with self.assertRaises(Invalid):
                mq.shortlist(doc, self.local, NOW, 30, 2)
        with self.assertRaises(Invalid):
            mq.bulletin(self.old, self.current[:-1])
        with self.assertRaises(Invalid):
            mq.bulletin(self.old, self.old)
        with self.assertRaises(Invalid):
            self.plan(budget=False)

    def test_real_catalog_projection_is_only_a_hint(self):
        # Replay real native API payloads. The 100 starting prices in this test
        # are the synthetic setup, not an additional measured API read.
        data = json.loads(REPORT.read_bytes())
        cases = []
        for row in data["trials"]:
            t = row["base"] // 1000
            previous = {
                "market": "lab-kr",
                "currency": "KRW",
                "format": "ow-lab/1",
                "observed": t - 1,
                "until": t + 1,
                "items": [
                    [i, s, 150000, 1]
                    for i, s in zip(
                        data["ids"],
                        [f"OW-{i:03}" for i in range(99)] + ["UTC"],
                        strict=True,
                    )
                ],
            }
            wanted = [
                {
                    "market": "lab-kr",
                    "last_observed": t - 1,
                    "watches": [
                        {
                            "id": data["ids"][-1],
                            "sku": "UTC",
                            "limit_krw": 100000,
                            "max_discount_krw": 10000,
                        }
                    ],
                }
            ]
            seen = []
            for step, frame in enumerate(row["rounds"]):
                token = frame["scans"]["api"]["http"][0][-1]
                api = json.loads(unpack(data["bodies"][token]))
                now = t + step * 2
                current = woo_list.build([api], "lab-kr", now, now + 2)
                summary = mq.bulletin([previous], [current])
                ranked = mq.shortlist(summary, wanted, now, 5, 2)
                seen.append(ranked["planned"][0]["reason"])
                previous = current
                wanted[0]["last_observed"] = now
            self.assertEqual(seen, ["lower", "rotation"])
            cases.append(row["case"][0])
        self.assertEqual(len(cases), 36)
        self.assertIn("delivery", cases)
        self.assertIn("stop", cases)
        self.assertIn("fee", cases)
