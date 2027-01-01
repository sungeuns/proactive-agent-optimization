"""Independent checks of the post-registration replay. Only use local anonymous ranks."""

import hashlib
import json
import unittest
from collections import Counter
from unittest.mock import patch

from optional import catch_seen_start as study


def pages_from_codes(group):
    """Decode the public candidate pool without calling history.ready or using future dates."""
    codes, seq = group
    caps = [codes[key][0] for key in seq[0]]
    for indices in seq:
        yield tuple(
            (i, *codes[key])
            for i, key in enumerate(indices)
            if key >= 0 and codes[key][0] <= caps[i]
        )


def independent(pages, limit, method):
    """Post hoc comparisons. Every method starts with the free registration snapshot."""
    initial = {sku: price for sku, price, _, _ in pages[0]}
    first = {}
    seen = set()
    last = -1
    count = Counter()
    known_ends = {(i, p, end) for i, p, _, end in pages[0]}
    known_starts = set()
    for t, page in enumerate(pages[1:], 1):
        count["reads"] += 1
        if method == "end":
            eligible = [r for r in page if (r[0], r[1], r[3]) not in known_ends]
        elif method == "start":
            eligible = [r for r in page if r[2] > 0 and r[:3] not in known_starts]
        else:
            eligible = [r for r in page if r[2] > 0 and r not in seen]
        if method in ("start", "both_rotate"):
            # Page order is ascending slot ID. Continue after the previous selection.
            ordered = [r for r in eligible if r[0] > last] + [
                r for r in eligible if r[0] <= last
            ]
        else:
            ordered = sorted(eligible, key=lambda r: (r[3], r[1], r[0]))
        for item in ordered[:limit]:
            i, p, start, end = item
            last = i
            count["checks"] += 1
            known_ends.add((i, p, end))
            known_starts.add(item[:3])
            if start > 0:
                seen.add(item)
                count["on_first_page"] += item not in first
                count["equal_price"] += initial[i] == p
        for item in page:
            if item[2] > 0:
                first.setdefault(item, t)
    count.update(
        targets=len(first),
        unique=len(seen),
        missed=len(set(first) - seen),
        operations=count["checks"] + count["reads"],
        available_equal=sum(initial[r[0]] == r[1] for r in first),
    )
    return count


def price_only(pages, days, method, limit):
    """Separate queue simulator. Read today's hidden conditions after choosing IDs."""
    base = {r[0]: r[1] for r in pages[0]}
    previous = base
    last = {r[0]: (r[1], r[3]) for r in pages[0]}
    waiting = set()
    order = list(range(len(base)))
    discovered = {}
    available = {}
    checks = 0
    for index in range(1, len(days)):
        page = pages[index]
        now = days[index] - days[0]
        prices = {r[0]: r[1] for r in page}
        for sku, price in prices.items():
            due_price = price != previous.get(sku)
            due_terms = price != last[sku][0] or last[sku][1] <= now
            if (
                method == "rotate"
                or (method in ("change", "combined") and due_price)
                or (method in ("expiration", "combined") and due_terms)
            ):
                waiting.add(sku)
        chosen = [sku for sku in order if sku in waiting and sku in prices][:limit]
        checks += len(chosen)
        waiting.difference_update(chosen)
        if chosen:
            split = order.index(chosen[-1]) + 1
            order = order[split:] + order[:split]
        previous = prices
        for row in page:
            sku, price, start, end = row
            if start > 0:
                available.setdefault(row, index)
            if sku in chosen:
                last[sku] = (price, end)
                if start > 0:
                    discovered.setdefault(row, index)
    return Counter(
        reads=len(days) - 1,
        checks=checks,
        operations=checks + len(days) - 1,
        targets=len(available),
        unique=len(discovered),
        missed=len(available) - len(discovered),
        on_first_page=sum(available[row] == day for row, day in discovered.items()),
        equal_price=sum(r[1] == base[r[0]] for r in discovered),
        available_equal=sum(r[1] == base[r[0]] for r in available),
    )


class SavedTotals(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.saved = json.loads(study.FILE.read_bytes())
        cls.source = json.loads(study.history.FILE.read_bytes())
        cls.groups = {
            block: [list(pages_from_codes(g)) for g in rows["groups"]]
            for block, rows in cls.source["blocks"].items()
        }

    def test_pinned_result_and_inputs(self):
        self.assertEqual(
            self.saved["input"], hashlib.sha256(study.encode(self.source)).hexdigest()
        )
        self.assertEqual(study.FILE.read_bytes(), study.encode(study.report()) + b"\n")

    def test_registration_and_targets_by_direct_sets(self):
        groups = [pages for block in self.groups.values() for pages in block]
        self.assertEqual(len(groups), 543)
        self.assertEqual(sum(len(row[0]) for row in groups), 10841)
        self.assertEqual(sum(len(row) - 1 for row in groups), 7673)
        self.assertEqual(sum(len(page) for row in groups for page in row[1:]), 98290)
        targets = set()
        for index, pages in enumerate(groups):
            for page in pages[1:]:
                for sku, price, start, end in page:
                    if start > 0:
                        targets.add((index, sku, price, start, end))
        same = sum(groups[g][0][i][1] == p for g, i, p, _, _ in targets)
        self.assertEqual((len(targets), same), (755, 508))
        all_items = self.saved["limits"]["20"]["total"]
        self.assertEqual(all_items["rotate"]["checks"], 98290)
        self.assertEqual(all_items["dated"]["checks"], 755)
        self.assertEqual(all_items["dated"]["operations"], 8428)
        self.assertEqual(all_items["rotate"]["operations"], 105963)

    def test_all_methods_block_sums_and_cost_identity(self):
        for key, result in self.saved["limits"].items():
            limit = int(key)
            for method, totals in result["total"].items():
                combined = Counter()
                for block, table in result["blocks"].items():
                    combined.update(table[method])
                    bound = sum(
                        min(limit, len(page))
                        for pages in self.groups[block]
                        for page in pages[1:]
                    )
                    self.assertLessEqual(table[method]["checks"], bound)
                    if method == "rotate":
                        self.assertEqual(table[method]["checks"], bound)
                self.assertEqual(dict(combined), totals)
                self.assertEqual(totals["unique"] + totals["missed"], 755)
                self.assertEqual(totals["operations"], 7673 + totals["checks"])
                self.assertLessEqual(totals["on_first_page"], totals["unique"])
                self.assertLessEqual(totals["unique"], totals["checks"])
                self.assertLessEqual(totals["equal_price"], 508)

    def test_independent_dated_ranking_and_html(self):
        for key, result in self.saved["limits"].items():
            for block, pages in self.groups.items():
                expected = Counter()
                for group in pages:
                    expected.update(independent(group, int(key), "dated"))
                self.assertEqual(expected, Counter(result["blocks"][block]["dated"]))
                self.assertEqual(expected, Counter(result["blocks"][block]["html"]))

    def test_price_only_controls_reconstructed_without_hidden_dates(self):
        for key, result in self.saved["limits"].items():
            for block, pages in self.groups.items():
                for method in ("rotate", "change", "expiration", "combined"):
                    expected = Counter()
                    for group in pages:
                        expected.update(
                            price_only(
                                group, self.saved["days"][block], method, int(key)
                            )
                        )
                    self.assertEqual(expected, Counter(result["blocks"][block][method]))

    def test_post_hoc_start_and_end_ablation(self):
        # One change at a time: rotate instead of EDF, then hide the deadline.
        expected = {
            1: ((668, 668, 489), (744, 640, 467)),
            3: ((754, 754, 717), (826, 720, 687)),
            20: ((755, 755, 755), (831, 725, 725)),
        }
        for limit, (rotation, ending) in expected.items():
            for method in ("both_rotate", "start", "end"):
                scores = Counter()
                for block in self.groups.values():
                    for group in block:
                        scores.update(independent(group, limit, method))
                self.assertEqual(
                    tuple(scores[k] for k in ("checks", "unique", "on_first_page")),
                    ending if method == "end" else rotation,
                )


class ReplayBoundaries(unittest.TestCase):
    def run_pages(self, pages, method="dated", limit=1, offsets=None):
        if offsets is None:
            offsets = range(len(pages))
        return study.replay(pages, [20000 + d for d in offsets], method, limit)

    def test_registration_day_and_preexisting_sales_do_not_score(self):
        baseline = (0, 3, -1, 10)
        for method in study.METHODS:
            initial = self.run_pages([(baseline,)], method)
            self.assertEqual(
                (initial["reads"], initial["operations"], initial["targets"]), (0, 0, 0)
            )
            unchanged = self.run_pages(
                [(baseline,), ((0, 1, 0, 10),), ((0, 1, 0, 10),)], method
            )
            self.assertEqual(
                (unchanged["targets"], unchanged["unique"], unchanged["reads"]),
                (0, 0, 2),
            )

    def test_same_amount_new_start_or_new_end_and_return_to_previous_terms(self):
        base = (0, 2, 0, 9)
        first = (0, 2, 1, 9)
        revised = (0, 2, 1, 10)
        pages = [(base,), (first,), (revised,), (first,)]
        for method in ("dated", "html"):
            result = self.run_pages(pages, method)
            self.assertEqual(
                (result["unique"], result["equal_price"], result["checks"]), (2, 2, 2)
            )
            self.assertEqual(result["on_first_page"], 2)
        self.assertEqual(self.run_pages(pages, "change")["checks"], 0)
        self.assertEqual(self.run_pages(pages, "expiration")["checks"], 0)
        self.assertEqual(independent(pages, 1, "start")["unique"], 1)
        self.assertEqual(independent(pages, 1, "end")["unique"], 1)

    def test_different_skus_count_separately_and_deferred_visit_is_later(self):
        page = tuple((i, 2, 1, 10) for i in range(2))
        pages = [tuple((i, 2, 0, 10) for i in range(2)), page, page]
        result = self.run_pages(pages)
        self.assertEqual(
            (result["targets"], result["unique"], result["on_first_page"]), (2, 2, 1)
        )

    def test_last_known_expiry_uses_elapsed_calendar_days(self):
        pages = [((0, 2, 0, 5),), ((0, 2, 2, 8),)]
        self.assertEqual(
            self.run_pages(pages, "expiration", offsets=(0, 4))["checks"], 0
        )
        self.assertEqual(
            self.run_pages(pages, "expiration", offsets=(0, 5))["checks"], 1
        )
        self.assertEqual(self.run_pages(pages, offsets=(0, 4))["on_first_page"], 1)
        with self.assertRaises(ValueError):
            self.run_pages(pages, offsets=(0, 8))

    def test_missing_branch_missing_item_multiple_and_over_budget(self):
        group = [
            [[2, 0, 10], [3, 1, 12], [1, 5, 13]],
            [[0], [-1], [-2], [-3], [1], [2]],
        ]
        pages = study.history.ready(group)
        self.assertEqual(pages, list(pages_from_codes(group)))
        result = self.run_pages(pages, "change")
        self.assertEqual(
            (result["reads"], result["checks"], result["unique"]), (5, 1, 1)
        )
        self.assertEqual(result["equal_price"], 0)

    def test_price_only_controls_never_choose_by_hidden_end_or_start(self):
        # SKU 1 closes first. Its public list position cannot affect the cursor.
        initial = ((0, 3, 0, 10), (1, 3, 0, 10))
        follow = ((1, 1, 1, 2), (0, 1, 0, 9))
        for method in ("rotate", "change", "expiration", "combined"):
            with patch.object(
                study, "select_dated", side_effect=AssertionError("hidden dates")
            ):
                result = self.run_pages([initial, follow], method)
            self.assertEqual(
                (result["targets"], result["unique"], result["checks"]), (1, 0, 1)
            )
        self.assertEqual(self.run_pages([initial, follow])["unique"], 1)

    def test_future_price_ranks_do_not_change_earlier_selections(self):
        # The history codec ranks amounts using the whole block. A new cheap price
        # shifts old integer ranks. Relative order and every prefix score must survive.
        past = [
            [(20, 0, 9), (30, 0, 9)],
            [(20, 1, 7), (20, 1, 6)],
            [(10, 2, 7), (20, 1, 6)],
        ]
        tail = [[(1, 3, 8), (15, 3, 9)]]
        early = study.history.ready(study.history.normalize(past))
        changed = study.history.ready(study.history.normalize(past + tail))[: len(past)]
        self.assertNotEqual(early, changed)
        for method in study.METHODS:
            self.assertEqual(
                self.run_pages(early, method), self.run_pages(changed, method)
            )

    def test_future_availability_cannot_resolve_a_tie(self):
        base = tuple((i, 2, 0, 6) for i in range(2))
        now = tuple((i, 2, 1, 6) for i in range(2))
        for method in ("dated", "html"):
            # Both prefixes choose 0. If only 0 reappears, a clairvoyant choice
            # of 1 on the first page could display both. This policy cannot.
            loses = self.run_pages([base, now, (now[0],)], method)
            wins = self.run_pages([base, now, (now[1],)], method)
            self.assertEqual((loses["unique"], wins["unique"]), (1, 2))
