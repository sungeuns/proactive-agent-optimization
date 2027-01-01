"""Local integrity checks for full offer snapshots and lighter index updates."""

import gzip
import json
import unittest
from copy import deepcopy

from optional import lantern_window_edges as e


def notice(items, limit="three", outer=False):
    payload = {"item": [{"itemcode": s} for s in items], "constraint": limit}
    if outer:
        payload = {"group": {"promotionitems": payload}}
    return ["2026-10-01", "2026-12-31", {"groups": json.dumps(payload), "terms": limit}]


def index(head, products):
    return {"p": head}, {"p": set(products)}, {}


class OfferLedger(unittest.TestCase):
    def test_same_members_changed_global(self):
        before = index("old", "ABC")
        after = index("new", "ABC")
        rows, links = e.shared(before, after)
        self.assertEqual(links, [[["p", "new"]], []])
        self.assertEqual(e.apply_shared(before, links), (*after[:2], set("ABC")))
        self.assertEqual(e.replace(before, rows), after[:2])

    def test_invalidation_is_union(self):
        before = index("old", "ABC")
        after = index("new", "BCD")
        _, links = e.shared(before, after)
        self.assertEqual(links[1], [["p", "A", 0], ["p", "D", 1]])
        self.assertEqual(e.apply_shared(before, links), (*after[:2], set("ABCD")))
        self.assertEqual(before, index("old", "ABC"))
        with self.assertRaises(ValueError):
            e.shared(before, index("old", "BC"))

    def test_membership_dropped(self):
        before = index("old", "ABC")
        after = ({}, {}, {})
        _, links = e.shared(before, after)
        self.assertEqual(links, [[["p", None]], []])
        self.assertEqual(e.apply_shared(before, links), ({}, {}, set("ABC")))
        _, links = e.shared(after, before)
        self.assertEqual(e.apply_shared(after, links), (*before[:2], set("ABC")))

    def test_overlapping_members_and_expiry(self):
        before = ({"p": "old", "q": "kept"}, {"p": {"A", "B"}, "q": {"A"}}, {})
        after = ({"q": "kept"}, {"q": {"A"}}, {})
        _, links = e.shared(before, after)
        self.assertEqual(e.apply_shared(before, links), (*after[:2], {"A", "B"}))
        sku = e.invert(*before[:2])
        self.assertEqual(
            e.apply_items(sku, [["B", []], ["A", [["q", "kept"]]]]),
            e.invert(*after[:2]),
        )

    def test_invalid_transactions(self):
        before = index("old", "AB")
        for invalid in (
            [["p", "A", 1]],
            [["p", "A", 0], ["p", "A", 1]],
            [["q", "A", 0]],
            [["p", "A", True]],
            [["p", "A", 0], ["p", "B", 0]],
        ):
            with self.assertRaises(ValueError):
                e.apply_shared(before, [[["p", "new"]], invalid])
        self.assertEqual(before, index("old", "AB"))

    def test_exact_reordering_and_repeated_codes(self):
        for outer in (False, True):
            before = {"p": notice("ABCA", outer=outer), "old": notice("YZ")}
            after = {"p": notice("BCAAAX", "two", outer=outer), "other": notice("A")}
            _, packet, copied, literal = e.full_packets(before, after)
            self.assertEqual((copied, literal), (5, 1))
            saved = deepcopy(packet)
            self.assertEqual(e.apply_full(before, packet), after)
            self.assertEqual(saved, packet)

    def test_noncanonical_json_and_single_item(self):
        before = {"p": notice("ABC")}
        for text in ('{"item": [{"itemcode":"X"}]}', '{"item": {"itemcode": "X"}}'):
            after = {"p": ["a", "b", {"promotionitems": text}]}
            entire, patch, _, _ = e.full_packets(before, after)
            self.assertEqual(entire, patch)
            self.assertEqual(e.apply_full(before, patch), after)

    def test_bounds_and_stale_envelopes(self):
        before = {"p": notice("ABC")}
        after = {"p": notice("AB")}
        _, runs, _, _ = e.full_packets(before, after)
        runs[0][-1] = [[1, 3]]
        with self.assertRaises(ValueError):
            e.apply_full(before, runs)
        info = ["chain", "branch", "old", "new"]
        compressed = gzip.compress(e.compact([info, []]))
        self.assertEqual(e.receive(compressed, info), [])
        for j in range(4):
            stale = info.copy()
            stale[j] = "wrong"
            with self.assertRaises(ValueError):
                e.receive(compressed, stale)

    def test_measured_and_concentration(self):
        d = e.load()
        self.assertEqual(d["summary"]["windows"], 429)
        total = d["summary"]["totals"]
        self.assertEqual(total["changed"], total["invalidated"])
        self.assertEqual(total["changed"], 437111)
        self.assertEqual(total["headers"] + total["members"], 25339)
        self.assertEqual(total["initial_gzip"], 1484109)
        rows = [
            r for seller in d["sellers"].values() for r in e.flat(seller["windows"])
        ]
        for large, count, full, runs in [
            (True, 9, 2093045, 5813),
            (False, 420, 1148676, 829839),
        ]:
            cut = e.summarize([r for r in rows if (r[0] > 1000) == large])
            self.assertEqual(cut["windows"], count)
            self.assertEqual(
                (cut["totals"]["full_gzip"], cut["totals"]["runs_gzip"]), (full, runs)
            )
        corrupted = d["sellers"]["bareket"]["windows"]
        next(iter(corrupted.values()))[0][4] += 1
        with self.assertRaises(ValueError):
            e.check(d)


if __name__ == "__main__":
    unittest.main()
