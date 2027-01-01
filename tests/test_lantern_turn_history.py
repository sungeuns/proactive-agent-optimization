"""Offline tests of same-identity numerical changes, denominator and exclusions."""

import json
import unittest
from collections import Counter
from copy import deepcopy
from datetime import date
from itertools import product

from optional import lantern_turn_history as turn


def body(codes="12", *, values=None, start="2026-12-01", end="2026-12-30", **meta):
    items = [{"itemcode": k, **(values or {}).get(k, {})} for k in codes]
    return [start, end, dict(meta, promotionitems=json.dumps({"promotionitem": items}))]


def branch(day, entries):
    index = {pid: json.dumps(msg, sort_keys=True) for pid, msg in entries.items()}
    members = {pid: set(turn.r.b.own(msg)[1]) for pid, msg in entries.items()}
    return turn.prepare(date(2026, 12, day), (index, members, entries))


def labels(old, new):
    changes = turn.classify(old, new, {"1"})
    (flags,) = changes
    return turn.labels(flags, True)


class Turn(unittest.TestCase):
    def test_numeric_change_normalization_and_units(self):
        for a, b, kind in (
            ("12.00", "12", None),
            ("2%", "2.000%", None),
            ("0.4", "40%", "other"),
            ("-3%", "-4%", "down"),
            ("0%", "5%", "up"),
            ("''", "NO_BODY", None),
            ("''", "2", "added"),
            ("2", None, "absent"),
        ):
            with self.subTest(a=a, b=b):
                changed = turn.field_changes({"discountrate": a}, {"discountrate": b})
                self.assertEqual(
                    {i for i in changed if i.startswith("rate_")},
                    set() if kind is None else {"rate_" + kind},
                )
        self.assertIn("cap_other", turn.field_changes({"maxqty": "0"}, {"maxqty": "1"}))

    def test_quantity_and_price_are_separate(self):
        old = body(values={"1": {"minqty": "1", "discountedprice": "9"}})
        new = body(values={"1": {"minqty": "2", "discountedprice": "7"}})
        fields = labels(old, new)
        self.assertTrue(
            {"item", "quantity_up", "one_to_many", "amount_down", "standalone"}
            <= fields
        )
        self.assertNotIn("lower_same_context", fields)
        unchanged = body(values={"1": {"minqty": "1", "discountedprice": "7"}})
        self.assertIn("lower_same_context", labels(old, unchanged))
        self.assertIn("many_to_one", labels(new, old))

    def test_all_quantity_transitions_and_same_value(self):
        for a, b in product(range(1, 6), repeat=2):
            keys = labels(body(minqty=str(a)), body(minqty=f"{b}.0"))
            self.assertEqual("quantity_up" in keys, a < b)
            self.assertEqual("quantity_down" in keys, a > b)
            self.assertEqual("quantity_shared" in keys, a != b)
            self.assertEqual("two_to_three" in keys, (a, b) == (2, 3))

    def test_moved_field_and_opposing_directions_are_not_prices_falling(self):
        old = body(minqty="1", values={"1": {"minqty": "2"}})
        new = body(minqty="2", values={"1": {"minqty": "1"}})
        self.assertIn("quantity_mixed", labels(old, new))
        a, b = body(minqty="2"), body(values={"1": {"minqty": "1"}})
        self.assertIn("quantity_mixed", labels(a, b))
        self.assertNotIn("quantity_down", labels(a, b))

    def test_dates_and_description_separate_from_common_rules(self):
        old = body()
        self.assertIn("dates_only", labels(old, body(end="2026-12-29")))
        self.assertIn("description_only", labels(old, body(remarks="notes")))
        self.assertIn(
            "dates_and_description",
            labels(old, body(remarks="notes", start="2026-12-02")),
        )
        flags = labels(old, body(allowmultiplediscounts="1", start="2026-12-02"))
        self.assertTrue(
            {"restriction", "common", "condition", "changed_allowmultiplediscounts"}
            <= flags
        )
        self.assertNotIn("same_start_change", flags)
        self.assertNotIn("standalone", flags)

    def test_unchanged_codes_different_order_or_unrelated_neighbors(self):
        old, new = branch(1, {"a": body()}), branch(2, {"a": body("21")})
        events = Counter()
        turn.compare(old, new, events)
        self.assertEqual(list(events), [(1, 1, 1, 1, (((), 2),))])
        self.assertNotIn("condition", labels(body(), body("13")))

    def test_mixed_singleton_filters_before_and_after(self):
        old = branch(1, {"a": body("112345"), "b": body("2"), "c": body("6")})
        new = branch(2, {"a": body("1234457"), "c": body("3")})
        events = Counter()
        row = dict(zip(turn.DENOM, turn.compare(old, new, events), strict=True))
        self.assertEqual(
            [row[k] for k in ("retained", "small", "single", "solo")], [5, 5, 3, 1]
        )
        self.assertEqual(
            [row[k] for k in ("live", "shared_ids", "retained_ids")], [2, 2, 1]
        )
        self.assertEqual(list(events), [(0, 0, 0, 1, (((), 1),))])

    def test_limit_and_missing_day(self):
        small = branch(1, {"a": body(list(map(str, range(100))))})
        large = branch(2, {"a": body(list(map(str, range(101))))})
        events = Counter()
        row = dict(zip(turn.DENOM, turn.compare(small, large, events), strict=True))
        self.assertEqual((row["retained"], row["small"]), (100, 0))
        self.assertFalse(events)
        with self.assertRaises(ValueError):
            turn.compare(small, branch(3, {}), events)

    def test_distinct_event_and_link_denominators(self):
        patterns = [[[], 1], [["item", "quantity_down", "quantity_item"], 2]]
        doc = turn.summarize([{"windows": [], "events": [[1, 1, 0, 1, patterns, 4]]}])
        group = doc["groups"]["fixed"]
        self.assertEqual(group["counts"]["condition"], [4, 8])
        self.assertEqual(group["counts"]["all"], [4, 12])
        self.assertEqual(
            (group["some_retained_changed"], group["all_retained_changed"]), (4, 0)
        )

    def test_reject_invalid_flags_and_mismatched_summary(self):
        for event in (
            [1, 0, 0, 1, [[["common"], 1]], 2],
            [1, 0, 1, 1, [[[], 1], [["description"], 2]], 1],
            [0, 1, 1, 0, [[[], 2]], 1],
            [1, 1, 1, 0, [[[], 101]], 1],
        ):
            with self.assertRaises(ValueError):
                turn.verify_event(event)
        data = turn.load()
        report = data["summary"]["combined"]
        self.assertEqual(
            (report["windows"], report["denominator"]["solo"]), (429, 516211)
        )
        self.assertEqual(report["groups"]["fixed"]["counts"]["condition"], [222, 510])
        altered = deepcopy(data)
        altered["summary"]["combined"]["windows"] += 1
        with self.assertRaises(ValueError):
            turn.check(altered)
        block = next(iter(next(iter(data["sellers"].values())).values()))
        block["events"][0][-1] += 1
        data["summary"] = turn.summaries(data["sellers"])
        with self.assertRaises(ValueError):
            turn.check(data)


if __name__ == "__main__":
    unittest.main()
