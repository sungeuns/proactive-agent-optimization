"""Check branch-page totals, individual episodes, inputs and ranking masks."""

import json
import unittest
from copy import deepcopy
from datetime import date

from optional import lantern_folio_scale as scale


def sample(values=None):
    return {
        "clubid": "0",
        "additionaliscoupon": "0",
        "additionalrestrictions": "''",
        "groups": json.dumps(
            {
                "group": {
                    "minpurchaseamount": "NO_BODY",
                    "promotionitems": {"promotionitem": values or line()},
                }
            }
        ),
        "chainid": "333",
        "storeid": "001",
        "promotionid": "1",
        "promotionstarthour": "''",
        "promotionendhour": "''",
        "promotionstartdatetime": "2026-01-01T00:00:00.000",
        "promotionenddatetime": "2026-02-01T00:00:00.000",
    }


def line(**kw):
    return {
        "itemcode": "0012",
        "bisweighted": "0",
        "minqty": "1.0000",
        "discountedprice": "9.99",
    } | kw


class GroupRows(unittest.TestCase):
    def test_eligibility(self):
        self.assertEqual(scale.lines(sample()), {"0012": {999}})
        self.assertEqual(
            scale.lines(sample([line(), line(discountedprice="8.00")])),
            {"0012": {999, 800}},
        )
        for k in ["clubid", "additionaliscoupon", "additionalrestrictions"]:
            self.assertFalse(scale.lines(sample() | {k: "1"}))
        for kw in [
            {"minqty": "2"},
            {"discountedprice": "9.999"},
            {"bisweighted": "1"},
            {"itemcode": "0"},
        ]:
            self.assertFalse(scale.lines(sample(line(**kw))))
        row = sample()
        g = json.loads(row["groups"])["group"]
        for alt in ([g], g | {"minpurchaseamount": "50.00"}):
            self.assertFalse(scale.lines(row | {"groups": json.dumps({"group": alt})}))

    def test_interval_and_branch(self):
        m = scale.src.h.PATTERN.fullmatch("PromoFull333-000-001-20260121-000000.xml")
        self.assertTrue(scale.record(sample(), date(2026, 1, 1), m)[-1])
        self.assertFalse(scale.record(sample(), date(2026, 2, 1), m)[-1])
        self.assertIsNone(
            scale.record(sample() | {"storeid": "1"}, date(2026, 1, 1), m)
        )
        self.assertIsNone(
            scale.record(
                sample() | {"promotionstarthour": "16:45"}, date(2026, 1, 1), m
            )
        )

    def test_conflicts(self):
        panel, blocked = scale.simplify(
            {
                ("S", "A"): (50, {"A": {20}, "B": {2, 3}, "C": {5}}, b"x"),
                ("S", "B"): (40, {"A": {20}, "C": {6}}, b"y"),
                ("S", "C"): None,
            }
        )
        self.assertEqual(panel, {"S": {"A": (20, 50)}})
        self.assertEqual(blocked, 2)


class Pages(unittest.TestCase):
    def test_exactly_on_cut(self):
        self.assertEqual(
            [scale.pages(v) for v in (0, 1, 99, 100, 101, 200, 201)],
            [1, 1, 1, 1, 2, 2, 3],
        )
        data = {f"{n:03}": (100, n) for n in range(205)}
        changed = dict.fromkeys(data, 0) | {"099": 1, "200": 1}
        masks = scale.select(data, changed, 2)
        for rank, pages in enumerate(
            (
                list(range(100)),
                list(range(105, 205)),
                list(range(200, 205)),
                list(range(105, 205)),
                list(range(98)) + [99, 200],
            )
        ):
            self.assertEqual(
                {int(s) for s, m in masks.items() if m & 1 << rank}, set(pages)
            )

    def test_loss_of_branch_and_disappearance(self):
        panel = scale.timeline(
            [
                {"A": {"a": (300, 1)}, "B": {}},
                {"A": {"a": (200, 2), "b": (500, 2)}, "B": {"c": (400, 2)}},
                {"B": {"c": (420, 2)}},
                {"A": {"a": (100, 3)}, "B": {}},
                {"B": {"c": (300, 4)}},
            ]
        )
        self.assertEqual(panel[1]["lower_codes"], 1)
        self.assertEqual(panel[2]["absent_branches"], 1)
        self.assertEqual(
            panel[1]["pairs"],
            [
                ["first", "gap", 31, 0, 1],
                ["first", "repriced", 31, 0, 1],
                ["lower", "gap", 31, 0, 1],
            ],
        )
        self.assertFalse(panel[2]["pairs"])
        self.assertFalse(panel[3]["pairs"])
        self.assertEqual(panel[4]["pairs"], [["return", "end", 31, 0, 1]])

    def test_next_page_after_stable_price(self):
        batch = {str(k): (4, 1) for k in range(200)}
        days = scale.timeline([{"A": {}}, {"A": batch}, {"A": batch}])
        m = scale.group([(1, p) for p in days[1]["pairs"]])
        self.assertEqual(m["events"]["same"], 200)
        self.assertEqual(m["found"]["rotate"]["paired_combined"], 200)
        self.assertEqual(m["found"]["changed"]["paired_combined"], 100)
        self.assertEqual(m["found"]["ascending"]["rescued"], 0)
        self.assertEqual(scale.pages_cost(days[1]["counts"], 100)["changed_pages"], 2)

    def test_recomputed_measures(self):
        doc = scale.verify()
        self.assertEqual(sum(r["input_rows"] for r in doc["results"].values()), 643556)
        self.assertEqual(
            sum(r["input_bytes"] for r in doc["results"].values()), 702685550
        )
        for k, full, delta, events, asc, start, changed in [
            ("goodpharm", 1770, 811, 3981, 1783, 1952, 3561),
            ("netivhased", 3392, 1083, 2904, 858, 1585, 2904),
        ]:
            report = doc["results"][k]
            costs = report["requests"]["100"]
            self.assertEqual((costs["full"], costs["delta"]), (full, delta))
            self.assertEqual(report["all"]["events"]["events"], events)
            counts = report["all"]["found"]
            self.assertEqual(
                [counts[m]["first"] for m in ("ascending", "start", "changed")],
                [asc, start, changed],
            )
            for f in counts.values():
                self.assertEqual(f["paired_first"] + f["rescued"], f["paired_combined"])
                self.assertLessEqual(
                    f["paired_combined"], report["all"]["events"]["next_day"]
                )

    def test_bad_evidence(self):
        report = scale.verify()["source"]["netivhased"]
        for path, value in [
            ([1, "pairs", 0, 2], 32),
            ([1, "counts", 0, 1], 50000),
            ([1, "absent_branches"], 300),
        ]:
            modified = deepcopy(report)
            target = modified["days"]
            for field in path[:-1]:
                target = target[field]
            target[path[-1]] = value
            with self.assertRaises(ValueError):
                scale.analyze("netivhased", modified)
