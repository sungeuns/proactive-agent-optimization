"""A campaign can cover many SKUs while requiring different terms per member."""

import json
import unittest
from copy import deepcopy
from itertools import combinations

from optional import lantern_board_history as b


def offer(ids, *, end="2027-01-01", floor="10", marks=None, group=False):
    items = [
        {"itemcode": value, "condition": (marks or {}).get(value, "standard")}
        for value in ids
    ]
    if group:
        obj = {"group": {"floor": floor, "promotionitems": {"promotionitem": items}}}
        field = "groups"
    else:
        obj = {"floor": floor, "item": items[0] if len(items) == 1 else items}
        field = "promotionitems"
    return ["2026-01-01", end, {field: json.dumps(obj)}]


def snapshot(**bodies):
    return (
        {k: json.dumps(v) for k, v in bodies.items()},
        {k: set(b.own(v)[1]) for k, v in bodies.items()},
        bodies,
    )


def replay(prev, cur):
    row = b.compare(prev, cur, "2026-12-21")
    return b.summarize([row])


class BoardHistory(unittest.TestCase):
    def test_edit_just_one_item(self):
        for group in (True, False):
            old = snapshot(a=offer("123", group=group))
            cur = snapshot(a=offer("123", marks={"1": "reduced"}, group=group))
            untouched = deepcopy(cur)
            out = replay(old, cur)
            self.assertEqual(cur, untouched)
            self.assertEqual(out["totals"]["full"], 3)
            self.assertEqual(out["totals"]["own"], 1)
            self.assertEqual(out["actions"]["revise"]["uniform"], 0)
            self.assertEqual(out["actions"]["revise"]["added"], 0)

    def test_change_to_shared_fields(self):
        prior = snapshot(a=offer("123", group=True))
        for item in (
            offer("123", floor="9", group=True),
            offer("123", end="2027-01-02", group=True),
        ):
            out = replay(prior, snapshot(a=item))
            self.assertEqual(out["totals"]["full"], 3)
            self.assertEqual(out["totals"]["own"], 3)
            self.assertEqual(out["writes_vs_own"]["fewer"], 1)

    def test_adds_on_existing_and_overlapping_offers(self):
        out = replay(snapshot(a=offer("1")), snapshot(a=offer("12"), b=offer("123")))
        self.assertEqual(
            out["totals"],
            {
                "full": 3,
                "own": 3,
                "fresh": 3,
                "new_on_existing_sku": 1,
                "multiple_adds": 1,
                "multiple_active": 2,
                "active_uniform_max_100": 2,
            },
        )
        self.assertEqual(out["actions"]["revise"]["added"], 1)
        self.assertEqual(out["actions"]["first"]["added"], 3)
        self.assertEqual(out["limited"]["10"]["uniform_single_active_added"], 1)
        self.assertEqual(out["limited"]["1"]["notices"], 0)

    def test_duplicates_do_not_qualify_even_if_values_match(self):
        for item in (offer("112"), offer("12", marks={"1": "different"})):
            out = replay(snapshot(), snapshot(a=item))
            self.assertEqual(out["totals"]["fresh"], 2)
            self.assertEqual(out["actions"]["first"]["uniform"], 0)

    def test_missing_before_and_at_scheduled_end(self):
        old = snapshot(a=offer("1"), b=offer("12", end="2026-12-21"), c=offer("234"))
        out = replay(old, snapshot(c=offer("23")))
        self.assertEqual(out["actions"]["missing"]["lost"], 1)
        self.assertEqual(out["actions"]["elapsed"]["lost"], 2)
        self.assertEqual(out["actions"]["revise"]["lost"], 1)
        self.assertEqual(out["totals"]["own"], 3)
        self.assertEqual(out["totals"]["full"], 4)
        self.assertEqual(out["split_writes"]["1"], 6)

    def test_split_replaces_old_pages(self):
        for n in (1, 2, 9, 10, 11, 99, 100, 101, 442, 443):
            catalog = snapshot(a=offer(list(map(str, range(n)))))
            issued = replay(snapshot(), catalog)
            withdrawn = replay(catalog, snapshot())
            for cap in b.CAPS:
                self.assertEqual(
                    issued["limited"][str(cap)]["added"], n if n <= cap else 0
                )
                self.assertEqual(issued["split_writes"][str(cap)], (n + cap - 1) // cap)
                self.assertEqual(withdrawn["split_writes"], issued["split_writes"])

    def test_reordering_and_empty_window(self):
        a = snapshot(a=offer("12"))
        self.assertEqual(replay(a, a)["writes_vs_own"]["unchanged"], 1)
        out = replay(a, snapshot(a=offer("21")))
        self.assertEqual(out["totals"]["own"], 0)
        self.assertEqual(out["writes_vs_own"]["more"], 1)

    def test_reject_inconsistent_counts(self):
        row = b.compare(snapshot(), snapshot(a=offer("12")), "2026-12-21")
        for index, bad in ((1, 3), (2, 0), (4, 1), (5, 1), (0, True), (6, 0)):
            wrong = deepcopy(row)
            wrong[index] = bad
            with self.assertRaises(ValueError):
                b.summarize([wrong])

    def test_choice_unknown_order_and_ties(self):
        old = snapshot(b=offer("1"), c=offer("4"), x=offer("58"))
        cur = snapshot(
            a=offer("12"), b=offer("1"), c=offer("45"), d=offer("67"), x=offer("58")
        )
        groups = replay(old, cur)["digest"]
        for mode, count, low in (("first", 2, 1), ("both", 3, 0), ("all_active", 5, 0)):
            self.assertEqual(groups[mode]["peak"], count)
            one = groups[mode]["slots"]["1"]
            self.assertEqual((one["low"], one["high"]), (low, 2))
            self.assertEqual((one["by_add_low"], one["by_add_high"]), (1, 2))
            all_ = groups[mode]["slots"]["10"]
            self.assertEqual((all_["low"], all_["high"]), (3, 3))

    def test_unchanged_offers_occupy_slots_only_in_full_listing(self):
        old = snapshot(a=offer("1"))
        cur = snapshot(a=offer("1"), b=offer("234"))
        groups = replay(old, cur)["digest"]
        self.assertEqual(groups["both"]["slots"]["1"]["low"], 3)
        self.assertEqual(groups["all_active"]["slots"]["1"]["low"], 0)
        self.assertEqual(groups["all_active"]["slots"]["1"]["by_add_low"], 3)

    def test_bounds_match_all_selections_at_capacity(self):
        small = [
            (1, 0),
            (1, 1),
            (2, 2),
            (2, 0),
            (2, 1),
            (3, 1),
            (3, 3),
            (3, 3),
            (4, 3),
            (5, 5),
            (6, 6),
            (7, 0),
        ]
        row = [len(small), [["first", 0, a, a, 0, 1, s, 1] for a, s in small]]
        measured = b.limits([row], "both")["slots"]["10"]
        choices = list(combinations(small, 10))
        free = [sum(y for _, y in c) for c in choices]
        cutoff = sorted(a for a, _ in small)[-10:]
        fixed = [
            sum(y for _, y in c) for c in choices if sorted(x for x, _ in c) == cutoff
        ]
        self.assertEqual((measured["low"], measured["high"]), (min(free), max(free)))
        self.assertEqual(
            (measured["by_add_low"], measured["by_add_high"]), (min(fixed), max(fixed))
        )

    def test_pinned_summary_and_sensitivity(self):
        d = b.load()
        result = d["summary"]["all"]
        self.assertEqual(result["windows"], 429)
        self.assertEqual(result["totals"]["own"], 18587)
        self.assertEqual(result["actions"]["revise"]["added"], 4826)
        self.assertEqual(result["limited"]["442"]["uniform_single_active_added"], 6572)
        self.assertEqual(d["summary"]["large"]["totals"]["own"], 50)
        slots = result["digest"]["both"]["slots"]
        self.assertEqual((slots["100"]["low"], slots["100"]["high"]), (6347, 6538))
        self.assertEqual((slots["all"]["writes"], slots["all"]["high"]), (5010, 6570))
        slots["all"]["high"] += 1
        with self.assertRaises(ValueError):
            b.check(d)


if __name__ == "__main__":
    unittest.main()
