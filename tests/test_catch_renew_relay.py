"""Independent price path oracle plus offline desktop and seller socket evidence."""

import csv
import hashlib
import io
import json
import unittest
from copy import deepcopy
from itertools import product

from optional import catch_renew_relay_cost as trial
from tools import offerwatch_renew_digest as seller

review = trial.review
lab = trial.lab


class PublicSummary(unittest.TestCase):
    def setUp(self):
        self.raw = (
            seller.cal.HEADER
            + "\nA,2000,2010,100,100\nB,2000,2010,100,100\nA,3000,3010,100,70\nB,3000,3010,100,60\n"
        ).encode()
        self.body = seller.publish(self.raw, store="shop")
        self.args = {
            "sample": [3000, 3010, [["B", 100, 60], ["A", 100, 70]]],
            "store": "shop",
            "watches": {"A": [1000, 70], "B": [1000, 80]},
            "now": 3010,
            "until": 3100,
            "consent": True,
            "limit": 1,
        }

    def test_enumerated_price_paths_against_last_normal_amount(self):
        prices = [(100, 80), (100, 100), (70, 70), (100, 60)]
        checks = 0
        for path in product(prices, repeat=5):
            times = [2000 + 100 * i for i in range(len(path))]
            panel = (
                seller.cal.HEADER
                + "\n"
                + "".join(
                    f"A,{t},{t + 10},{ref},{unit}\n"
                    for t, (ref, unit) in zip(times, path, strict=True)
                )
            ).encode()
            normal = [
                (t, p)
                for t, (reg, p) in zip(times[:-1], path[:-1], strict=True)
                if reg == p
            ]
            reg, unit = path[-1]
            sample = [2400, 2410, [["A", reg, unit]]]
            for only in (False, True):
                msg = seller.publish(panel, store="shop", latest=only)
                for since in (1999, 2000, 2100, 2250, 2300):
                    expected = bool(
                        normal
                        and normal[-1][0] > since
                        and unit < min(reg, normal[-1][1])
                        and (not only or normal[-1][0] == 2300)
                    )
                    opts = self.args | {
                        "sample": sample,
                        "watches": {"A": [since, 100]},
                    }
                    result = seller.review(msg, **opts, latest=only)
                    self.assertEqual(result["check"], ["A"] if expected else [])
                    checks += 1
        self.assertEqual(checks, 10240)

    def test_private_watch_capacity_threshold_and_late_registration(self):
        self.assertEqual(
            seller.review(self.body, **self.args),
            {"check": ["B"], "deferred": ["A"], "sent": 0, "orders": 0},
        )
        for w in ({"A": [1000, 69]}, {"A": [2000, 70]}):
            self.assertEqual(
                seller.review(self.body, **(self.args | {"watches": w}))["check"], []
            )
        self.assertNotIn(b"watches", self.body)
        self.assertNotIn(b"cap", self.body)

    def test_hold_wrong_context_deadlines_types_and_consent(self):
        for key, values in {
            "store": ["elsewhere", None, "."],
            "now": [3011.0, 3009, 3100],
            "until": [False, 3010],
            "consent": [False, 1, None],
            "limit": [0, True, 1.0, 101],
            "sample": [
                [3000, 3011, [["A", 100, 70]]],
                [3000, 3010, [["A", 100, 70], ["B", 100, 80]]],
            ],
            "watches": [{}, {"C": [1000, 80]}, {"A": [1000, True]}, {"B": [3000, 100]}],
        }.items():
            for val in values:
                with self.subTest(key=key, val=val), self.assertRaises(ValueError):
                    seller.review(self.body, **(self.args | {key: val}))

    def test_reject_prior_out_of_order_or_unsupported_summary(self):
        for kind in (
            "short",
            "order",
            "duplicate",
            "reverse",
            "foreign",
            "wrong",
            "tag",
        ):
            body = json.loads(self.body)
            rows = body[-1]
            if kind == "short":
                rows[0].pop()
            elif kind == "order":
                rows.reverse()
            elif kind == "duplicate":
                rows[1] = rows[0]
            elif kind == "reverse":
                rows[0][4] = 3000
            elif kind == "foreign":
                rows[1][0] = "C"
            elif kind == "wrong":
                rows[0][-1] = 60
            else:
                body[0] = "latest-1"
            with self.subTest(kind=kind), self.assertRaises(ValueError):
                seller.review(seller.encode(body), **self.args)


class RelayRecord(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.docs = json.loads(lab.OUTPUT.read_bytes())
        cls.stats = json.loads(trial.OUTPUT.read_bytes())

    def test_integrity_and_cart_controls(self):
        self.assertEqual(
            hashlib.sha256(lab.OUTPUT.read_bytes()).hexdigest(),
            "b48e320b9c53fdc088f7585825011057fc1118b1625f88b3e7905510ccad486a",
        )
        result = review.verify(self.docs)
        for case in ("A", "B"):
            row = result[case]
            self.assertEqual(
                [
                    row[k]["hit"]
                    for k in ("html", "date", "probe", "markup", "packet", "latest")
                ],
                [2, 2, 2, 4, 4, 2],
            )
            self.assertEqual(row["html"]["outside"], 2)
            self.assertEqual(row["packet"]["outside"], 0)
        shock = result["fare"]
        self.assertEqual(shock["latest"]["unconfirmed"], {"WX-105": 1})
        self.assertEqual((shock["packet"]["held"], shock["packet"]["hit"]), (1, 3))

    def test_receipt_ledger_exactly_matches_lab_controls(self):
        raw = review.ledger(self.docs)
        self.assertEqual(
            raw, (lab.ROOT / "examples/renew-relay/screens.csv").read_bytes()
        )
        rows = list(csv.DictReader(io.StringIO(raw.decode())))
        self.assertEqual(len({r["pair_id"] for r in rows}), 24)
        self.assertEqual(len(rows), 48)
        for arm, hits, false in (("A", 6, 6), ("B", 11, 0)):
            shown = [
                r["qualifies"]
                for r in rows
                if r["arm"] == arm and r["evidence_status"] == "received"
            ]
            self.assertEqual((shown.count("true"), shown.count("false")), (hits, false))

    def test_record_swaps_and_edited_costs_must_fail(self):
        for i, value in ((0, "latest"), (2, 0), (4, 7), (5, "[]")):
            doc = deepcopy(self.docs[0])
            doc["relay"]["records"][0][i] = value
            with self.subTest(i=i), self.assertRaises(ValueError):
                review.publications(doc)
        for key in (
            "tx",
            "rx",
            "check",
            "connections",
            "candidates",
            "handshake",
            "close",
            "revision",
        ):
            data = deepcopy(self.stats)
            data["rows"][-1][key] += 1
            with self.subTest(key=key), self.assertRaises(ValueError):
                trial.check(data, self.docs)

    def test_conditional_reuse_and_pooling(self):
        self.assertEqual(
            hashlib.sha256(trial.OUTPUT.read_bytes()).hexdigest(),
            "dfd840d491037d351785358a81e622155ff1878fd4d1080b506e73d890f1ed7d",
        )
        measured = trial.check(self.stats, self.docs)
        self.assertEqual(measured[1]["independent"], measured[1]["shared"])
        self.assertEqual(measured[100]["shared"], [18474, 4671])
        self.assertEqual(measured[100]["revalidate"], [308049, 294246])
        self.assertEqual(
            measured[100]["independent"][0], 100 * measured[100]["shared"][0]
        )
        self.assertEqual(
            len({seller.encode(w) for w in trial.profiles(30000, 100)}), 100
        )
