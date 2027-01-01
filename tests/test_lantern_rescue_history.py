"""Dated rechecks are not evidence of checkout eligibility."""

import json
import sqlite3
import unittest
from contextlib import closing
from copy import deepcopy
from datetime import date
from itertools import product

from optional import lantern_rescue_history as r

D = date(2026, 10, 4)
T = D + r.DAY
SITE = ("x", "1")
PEER = ("x", "2")


def offer(floor=3, cap=None, pid="a", start=D, end=T + r.DAY):
    rule = r.Rule(4, floor, 4 if cap is not None else -1, cap)
    return r.Listing(pid, start, end, rule)


def snap(day, items, upcoming=()):
    return day, {SITE: {"sku": items} if items else {}}, {SITE: {"sku": upcoming}}, {}


class TestRescueHistory(unittest.TestCase):
    def test_unreadable_and_nonnumeric(self):
        for raw, error in (
            ({"minqty": "0"}, "low_zero"),
            ({"minqty": "1.5"}, "low_ambiguous"),
            ({"minqty": "2", "maxqty": "1"}, "high_conflict"),
            ({"minqty": "2", "bisweighted": "1"}, "weighted"),
            ({}, "low_missing"),
        ):
            self.assertEqual(r.rule([], [raw]), (None, error))
        self.assertEqual(r.rule([], [{}, {}]), (None, "repeat"))
        self.assertIsNone(r.rules({"promotionitems": "no"}))
        self.assertIsNone(r.rule([{"minqty": "1"}], [{"minqty": "1"}])[0])

    def test_scopes_and_multiple_markers(self):
        row = {
            "minqty": "3",
            "maxqty": "''",
            "promotionitems": json.dumps({"item": {"itemcode": "1"}}),
        }
        self.assertEqual(r.rules(row), {"1": (r.Rule(0, 3, -1, None), "")})
        nested = {
            "groups": json.dumps(
                {
                    "group": {
                        "minqty": "2",
                        "promotionitems": {
                            "promotionitem": [
                                {"itemcode": "1", "maxqty": "4"},
                                {"itemcode": "2"},
                                {"itemcode": "2"},
                            ]
                        },
                    }
                }
            )
        }
        got = r.rules(nested)
        self.assertEqual(got, {"1": (r.Rule(2, 2, 4, 4), ""), "2": (None, "repeat")})
        self.assertEqual(
            r.marks(r.rules(row)["1"][0], got["1"][0]), ("moved", "added", 0)
        )

    def test_thresholds(self):
        for start, end, cap in product(range(1, 6), range(1, 6), (None, 0, 1, 2, 3, 5)):
            if cap and cap < end:
                continue
            _, _, mask = r.marks(offer(start).rule, offer(end, cap).rule)
            for k in (1, 2, 3):
                self.assertEqual(
                    bool(mask & 2 ** (k - 1)),
                    start > k and k >= end and cap != 0 and (cap is None or k <= cap),
                )

    def test_positive_caps_and_unknown(self):
        for x, y, tag in (
            (3, 4, "up"),
            (4, 3, "down"),
            (3, 0, "zero_change"),
            (0, 0, "zero"),
            (None, 3, "added"),
            (3, None, "missing"),
            (None, None, "blank"),
        ):
            self.assertEqual(r.marks(offer(3, x).rule, offer(3, y).rule)[1], tag)

    def test_frozen_first_bulletin(self):
        old = snap(D, [offer()])
        rows = []
        for item in (
            [],
            [offer(1)],
            [offer(2, pid="b")],
            [offer(1, start=T)],
            [offer(1)] * 2,
        ):
            block = r.compare({}, old, snap(T, item))
            r.validate(block)
            rows.extend(block["events"])
        self.assertEqual([row[1] for row in rows], [0] * 5)
        self.assertEqual(
            [row[0] for row in rows],
            ["gone", "same", "replacement", "restart", "overlap"],
        )

    def test_expiry_replacement_and_wrong_date(self):
        future = offer(2, pid="b", start=T)
        old = snap(D, [offer(end=T)], [future])
        for now, match in (
            ([future], "yes"),
            ([offer(1, pid="b", start=T)], "no"),
            ([], "no"),
        ):
            block = r.compare({}, old, snap(T, now))
            r.validate(block)
            (row,) = block["events"]
            self.assertEqual(row[1], 11)
            self.assertEqual(row[-2], match)
        pred = r.forecast([], [future], T + r.DAY)
        self.assertEqual(pred, (2, []))
        self.assertEqual(r.forecast([], [future], D), (0, []))

    def test_unscheduled_vs_announced(self):
        for announced, observed in product((True, False), repeat=2):
            scheduled = [offer(start=T)] if announced else []
            now = [offer(start=T)] if observed else []
            block = r.compare({}, snap(D, [], scheduled), snap(T, now))
            r.validate(block)
            if not announced and not observed:
                self.assertFalse(block["events"])
                continue
            (row,) = block["events"]
            self.assertEqual(row[0], "appeared" if observed else "unseen")
            self.assertEqual(row[1], 10 if announced else 0)
            self.assertEqual(row[5], "yes" if announced and observed else "no")

    def test_peer_only_on_prior_day_and_matching_rule(self):
        previous = {PEER: {"sku": [offer()]}}
        old = snap(D, [offer()])
        old[1][PEER] = {"sku": [offer(2)]}
        for peer, flag in (
            (previous, 4),
            ({}, 0),
            ({PEER: {"sku": [offer(4)]}}, 0),
            ({("b", "2"): {"sku": [offer()]}}, 0),
        ):
            block = r.compare(peer, old, snap(T, [offer(1)]))
            r.validate(block)
            self.assertEqual(block["events"][0][1], flag)

    def test_branch_expiry_is_not_sku_notice(self):
        old = snap(D, [offer()])
        old[1][SITE]["other"] = [offer(end=T)]
        b = r.compare({}, old, snap(T, [offer(1)]))
        r.validate(b)
        stats = r.counts([b])
        self.assertNotIn("calendar", stats["eased"])
        self.assertEqual(stats["eased"]["branch"], 1)
        self.assertEqual(stats["baseline"]["calendar"], 1)
        self.assertEqual(stats["baseline"]["branch"], 2)

    def test_stored_denominators_and_sql(self):
        dataset = r.load()
        with closing(sqlite3.connect(":memory:")) as db:
            db.execute(
                "create table t(panel,category,cue,minimum,maximum,threshold,hit,n)"
            )
            for seller, d in dataset["sellers"].items():
                db.executemany(
                    "insert into t values (?,?,?,?,?,?,?,?)",
                    [(seller, *x) for block in d["windows"] for x in block["events"]],
                )
            queries = {
                "baseline": "category not in ('appeared','unseen')",
                "numeric": "minimum in ('up','down') or maximum in ('up','down')",
                "same_numeric": "category='same' and (minimum in ('up','down') or maximum in ('up','down'))",
                "min_down": "minimum='down'",
                "min_up": "minimum='up'",
                "eased": "minimum='down' or maximum='up'",
                "cross_1": "threshold%2=1",
                "cross_2": "(threshold/2)%2=1",
                "cross_3": "threshold>=4",
                "outside": "category in ('appeared','unseen')",
            }
            for panel, groups in dataset["summary"].items():
                for group, q in queries.items():
                    row = db.execute(
                        f"""select sum(n), sum((cue%4>0)*n), sum((cue>=8)*n),
                                    sum((hit='yes')*n)
                                    from t where (panel=? or (?='daily' and panel!='fall')) and ({q})""",
                        (panel, panel),
                    ).fetchone()
                    self.assertEqual(
                        tuple(v or 0 for v in row),
                        tuple(
                            groups.get(group, {}).get(k, 0)
                            for k in ("all", "calendar", "branch", "forecast_yes")
                        ),
                    )

    def test_reject_tampering(self):
        d = r.load()
        for col, v in ((1, 16), (4, 8), (6, 0), (1, True)):
            fixture = deepcopy(d)
            fixture["sellers"]["fall"]["windows"][0]["events"][0][col] = v
            with self.assertRaises(ValueError):
                r.check(fixture)
        d["summary"]["daily"]["baseline"]["all"] += 1
        with self.assertRaises(ValueError):
            r.check(d)

    def test_cap_denominator_and_recheck_claims(self):
        data = r.load()
        for panel, expected in (
            ("daily", (509, 40, 0, 0, 583, 116473)),
            ("fall", (20, 68, 0, 19, 156, 6549)),
        ):
            totals = [0] * len(expected)
            for seller, details in data["sellers"].items():
                if (seller == "fall") != (panel == "fall"):
                    continue
                for block in details["windows"]:
                    for state, signal, low, high, _, _, n in block["events"]:
                        if state in ("appeared", "unseen"):
                            continue
                        calendar = bool(signal & 3)
                        branch = bool(signal & 8)
                        if high in ("up", "down", "same"):
                            self.assertEqual(high, "same")
                            totals[0] += n
                        if low == "down":
                            totals[1] += n
                            totals[2] += calendar * n
                            totals[3] += branch * n
                        totals[4] += calendar * n
                        totals[5] += branch * n
            self.assertEqual(tuple(totals), expected)


if __name__ == "__main__":
    unittest.main()
