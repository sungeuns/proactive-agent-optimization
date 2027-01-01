"""Check the assignment counts with explicit pairs and SQL on anonymous records."""

import json
import sqlite3
import unittest
from contextlib import closing
from copy import deepcopy
from datetime import date
from itertools import permutations, product
from unittest.mock import patch

from optional import lantern_blend_history as b
from tools.sale_times import Invalid


def mock_state(codes, *, quantities=None, extra=None, **fields):
    products = [
        {"itemcode": str(code), "minqty": (quantities or {}).get(code, "3")}
        for code in codes
    ]
    row = {**fields, "promotionitems": json.dumps({"promotionitem": products})}
    members = {"x": set(map(str, codes))} if codes else {}
    if extra:
        members["y"] = {str(extra)}
    return b.prepare(
        date(2026, 12, 18), ({}, members, {"x": ["2026-12-11", "2026-12-19", row]})
    )


class BlendHistory(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = b.load()

    def test_single_minimum_location_and_uniformity(self):
        self.assertEqual(mock_state("12").focus, {"x": "item"})
        self.assertEqual(
            mock_state("12", quantities={"1": "", "2": ""}, minqty="3.00").focus,
            {"x": "offer"},
        )
        for state in (
            mock_state("12", minqty="3"),
            mock_state("12", minqty="0"),
            mock_state("12", quantities={"2": "2"}),
            mock_state("121"),
            mock_state("1"),
            mock_state(range(101)),
        ):
            self.assertFalse(state.focus)
        self.assertEqual(mock_state(range(100)).clean, {"x"})
        self.assertFalse(mock_state("12", extra="2").clean)

    def test_explicit_ordered_pairs_across_all_three_day_subsets(self):
        subsets = [{str(k) for k in range(4) if bits & (1 << k)} for bits in range(16)]
        states = [mock_state(s) for s in subsets]
        pairs = [set(permutations(s, 2)) for s in subsets]
        measured = 0
        for i, j, k in product(range(16), repeat=3):
            if not pairs[j]:
                continue
            e = b.event(states[i], states[j], states[k], "x")
            b.validate([*e, 1])
            stats = b.measures(e)
            old, now, future = pairs[i], pairs[j], pairs[k]
            self.assertEqual(stats["new_pairs"], len(now - old))
            self.assertEqual(stats["lost_pairs"], len(old - now))
            self.assertEqual(
                stats["missing_pairs"] + stats["dropped_pairs"], len(now - future)
            )
            self.assertEqual(stats["fresh_inside"], len((now - old) & future))
            self.assertEqual(
                stats["fresh_missing"] + stats["fresh_dropped"],
                len((now - old) - future),
            )
            measured += 1
        self.assertEqual(measured, 2816)

    def test_missing_branch_expired_offer_and_scope_change(self):
        old, now = mock_state("1"), mock_state("123")

        def metrics(future):
            return b.measures(b.event(old, now, future, "x"))

        self.assertNotIn("observed_pairs", metrics(None))
        lost = metrics(mock_state(""))
        self.assertEqual(
            [lost[k] for k in ("missing_pairs", "ended", "dropped_pairs")], [6, 1, 0]
        )
        outside = metrics(mock_state("123", minqty="2"))
        self.assertEqual(
            [outside[k] for k in ("outside_next", "fresh_outside", "missing_pairs")],
            [6, 6, 0],
        )

    def test_same_size_swap_and_three_way_intersection(self):
        e = b.event(mock_state("123"), mock_state("124"), mock_state("234"), "x")
        v = b.measures(e)
        self.assertEqual((e.common, e.left, e.triple), (2, 2, 1))
        self.assertEqual(
            (v["switch"], v["new_pairs"], v["lost_pairs"], v["fresh_inside"]),
            (1, 4, 4, 2),
        )
        with self.assertRaises(Invalid):
            b.validate([*e._replace(triple=0), 1])

    def test_totals_and_cap_sensitivity(self):
        summary = self.doc["summary"]["combined"]
        c = summary["counts"]["all"]
        self.assertEqual(
            [c[k] for k in ("events", "items", "pairs", "large")],
            [14980, 100696, 1458008, 2271],
        )
        self.assertEqual(
            sum(
                c[k]
                for k in (
                    "fresh_inside",
                    "fresh_outside",
                    "fresh_missing",
                    "fresh_dropped",
                )
            ),
            c["observed_new"],
        )
        self.assertEqual(next(cap for cap, n, p in summary["caps"] if p >= 10 * n), 28)
        self.assertEqual(summary["caps"][-1], [100, c["items"], c["pairs"]])
        self.assertEqual(summary["distinct"]["offer_id"]["large"], 153)
        self.assertEqual(summary["counts"]["single"]["large"], 0)
        self.assertEqual(b.pairs(100), 9900)

    def test_sql_decomposition_without_pair_differences(self):
        # Count two new items or one new and one retained, in both orders.
        with closing(sqlite3.connect(":memory:")) as db:
            db.execute(
                "CREATE TABLE t(merchant,level,clean,p,was,n,r,f,ok,s,u,expires,k)"
            )
            for name, seller in self.doc["sellers"].items():
                db.executemany(
                    "INSERT INTO t VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        [name, *row]
                        for d in seller["days"].values()
                        for row in d["events"]
                    ),
                )
            fields = [
                "events",
                "items",
                "pairs",
                "large",
                "added",
                "lost",
                "new_pairs",
                "lost_pairs",
                "switch",
                "fresh_inside",
                "fresh_outside",
                "fresh_dropped",
                "fresh_missing",
            ]
            query = """SELECT sum(k),sum(n*k),sum(n*(n-1)*k),sum((n>=11)*k),
                sum((n-r)*k),sum((p-r)*k),sum((n-r)*(n+r-1)*k),sum((p-r)*(p+r-1)*k),
                sum((n=p AND r<n)*k),sum(ok*(s-u)*(s+u-1)*k),
                sum((f>0 AND ok=0)*(s-u)*(s+u-1)*k),
                sum((f>0)*((n-r)*(n+r-1)-(s-u)*(s+u-1))*k),
                sum((f=0)*(n-r)*(n+r-1)*k)
                FROM t WHERE (merchant=? OR ?='combined') AND """
            for name, summary in self.doc["summary"].items():
                for group, criteria in (
                    ("all", "1"),
                    ("clean", "clean"),
                    ("large", "n>=11"),
                    ("continuing", "was"),
                    ("item", "level='item'"),
                    ("offer", "level='offer'"),
                    ("single", "p=1"),
                    ("expansion", "p>0 AND n>r"),
                ):
                    actual = db.execute(query + criteria, (name, name)).fetchone()
                    if group not in summary["counts"]:
                        self.assertEqual(actual, (None,) * len(fields))
                        continue
                    expected = summary["counts"][group]
                    self.assertEqual(
                        actual, tuple(expected[k] for k in fields), (name, group)
                    )

    def test_invalid_pin_summary_and_day_counts(self):
        with patch.object(b, "PIN", "0" * 64), self.assertRaises(Invalid):
            b.load()
        data = deepcopy(self.doc)
        data["summary"]["combined"]["counts"]["all"]["pairs"] += 2
        with self.assertRaises(Invalid):
            b.check(data)
        seller = next(iter(data["sellers"].values()))
        day = next(iter(seller["days"].values()))
        day["windows"][0][1] += 1
        with self.assertRaises(Invalid):
            b.check(b.build(data["sellers"]))


if __name__ == "__main__":
    unittest.main()
