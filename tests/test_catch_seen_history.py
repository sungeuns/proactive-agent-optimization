"""Independent opportunity accounting and burst controls for seen-history replay."""

import unittest
from itertools import combinations, product

from optional import catch_seen_history as t

A = (0, 2, 0, 5)
B = (1, 0, -1, 9)
C = (2, 1, -1, 9)
A2 = (0, 2, 1, 5)


class HistoryRules(unittest.TestCase):
    def test_examining_a_page_is_not_a_display(self):
        pages = [(A, B), (A, B)]
        self.assertEqual(t.evaluate(pages, 2, "previous", 1)["unique"], 1)
        self.assertEqual(t.evaluate(pages, 2, "seen", 1)["unique"], 2)
        self.assertEqual(t.evaluate(pages, 2, "price", 1)["unique"], 1)

    def test_attempted_but_failed_is_eligible_for_retry(self):
        pages = [(A, B), (A, B), (B,)]
        phase = t.FAILURE[0][0]
        remembered = t.evaluate(pages, 2, "seen", 1, phase)
        attempted = t.evaluate(pages, 2, "attempts", 1, phase)
        self.assertEqual(
            (remembered["failed"], remembered["retry"], remembered["unique"]), (1, 1, 2)
        )
        self.assertEqual((attempted["repeat_checks"], attempted["unique"]), (1, 1))

    def test_a_b_a_reversion(self):
        pages = [(A, B), (A2, B), (A, B)]
        self.assertEqual(t.evaluate(pages, 2, "last_item", 1)["unique"], 2)
        result = t.evaluate(pages, 2, "seen", 1)
        self.assertEqual(
            (result["unique"], result["starts"], result["prices"], result["items"]),
            (3, 1, 2, 2),
        )
        self.assertEqual(t.evaluate(pages, 2, "seen_price", 1)["unique"], 2)

    def test_failed_repeat_cannot_overwrite_a_success(self):
        pages = [(A, B), (A, B), (A, B)]
        out = t.evaluate(pages, 2, "expiry", 1, t.FAILURE[1][0])
        self.assertEqual(out["unique"], 1)
        self.assertEqual(out["repeat_checks"], 2)
        self.assertEqual(out["repeat_success"], 1)

    def test_rotation_preserves_position_over_missing_day(self):
        picked = t.evaluate([(A, B), (), (A, B)], 2, "rotate", 1)
        self.assertEqual((picked["unique"], picked["checks"]), (2, 2))

    def test_rank_normalization_and_eligibility(self):
        rows = [
            [(8700, -4, 8), (9000, -2, 7)],
            [(8900, -4, 8), (7900, 1, 8)],
            [(-1,), (-3,)],
        ]
        data = t.normalize(rows)
        self.assertEqual(data[0], [[1, -4, 8], [3, -2, 7], [2, -4, 8], [0, 1, 8]])
        self.assertEqual(t.ready(data)[1], ((1, 0, 1, 8),))
        self.assertEqual(t.ready(data, "lower")[0], ())
        self.assertEqual(t.ready(data, "after")[2], ())

    def test_outcome_grid_is_independent_of_the_method(self):
        for day in range(24):
            for pos in range(20):
                self.assertEqual(sum(t.successful(day, (pos,), p) for p in t.PHASES), 4)

    def test_suppressing_repeats_saves_only_paid_lookups(self):
        pages = [(A, B, C), (A, B, C), (A2, C)]
        for offset in (*t.PHASES, None):
            full = t.evaluate(pages, 3, "seen", 2, offset)
            skip = t.evaluate(pages, 3, "skip", 2, offset)
            self.assertEqual(full["unique"], skip["unique"])
            self.assertEqual(full["repeat_checks"], full["checks"] - skip["checks"])

    def test_hindsight_bound_by_exhaustive_choices(self):
        for cap in (1, 2):
            for phase in (*t.PHASES, None):
                pages = [(A, B, C), (A2, B), (A, B, C)]
                choices = [
                    list(combinations(page, min(cap, len(page)))) for page in pages
                ]
                best = max(
                    len(
                        {
                            row
                            for day, picks in enumerate(plan)
                            for row in picks
                            if t.successful(day, row, phase)
                        }
                    )
                    for plan in product(*choices)
                )
                self.assertEqual(t.ceiling(pages, cap, phase), best)


class StoredCohorts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = t.json.loads(t.FILE.read_bytes())
        cls.result = t.verify(cls.doc)

    def test_pinned_values_and_reversible_state(self):
        rows = self.result["primary"]
        self.assertEqual(self.result["audit"]["unique"], 1343799)
        self.assertEqual(rows["price"]["unique"], 2865)
        self.assertEqual(rows["seen"]["unique"], 11217)
        self.assertEqual(rows["oracle"]["unique"], 11660)
        self.assertEqual(rows["seen"]["repeat_checks"], 9672)
        self.assertEqual(rows["skip"]["checks"], 11217)
        self.assertEqual(t.reversions(self.doc), 0)
        for k in ("unique", "first", "changed", "repeat_checks"):
            self.assertEqual(rows["last_item"][k], rows["seen"][k])

    def test_bad_mapping_and_mutated_audit(self):
        changed = t.json.loads(t.FILE.read_bytes())
        block = changed["blocks"]["good_nov"]
        block["audit"]["unique"] += 1
        with self.assertRaises(ValueError):
            t.verify(changed)
        block["groups"][0][0][0][2] = 0
        with self.assertRaises(ValueError):
            t.validate(changed)

    def test_explicit_queue_requires_new_entrants(self):
        rows = t.adjacent(self.doc)
        self.assertEqual(rows["queue_plus_new"], rows["seen"])
        self.assertEqual(rows["seen"]["fresh"], 37373)
        self.assertEqual(rows["failure_only"]["fresh"], 33816)
        self.assertEqual(rows["seen"]["checks"], rows["expiry"]["checks"])
        for entry in rows.values():
            self.assertEqual(entry["fresh"], entry["retry"] + entry["arrived"])
            self.assertEqual(entry["checks"], entry["fresh"] + entry["repeated"])

    def test_independent_rank_selection(self):
        for method in ("seen", "attempts", "last_item", "expiry", "previous"):
            seen_count = checks = 0
            for block in self.doc["blocks"].values():
                for codes, days in block["groups"]:
                    shown = set()
                    previous = set()
                    last = {}
                    for edition in days:
                        candidates = [
                            (*codes[code], i)
                            for i, code in enumerate(edition)
                            if code >= 0 and codes[code][0] <= codes[days[0][i]][0]
                        ]
                        if method == "previous":
                            low = previous
                        elif method == "last_item":
                            low = set(last.values())
                        elif method == "expiry":
                            low = set()
                        else:
                            low = shown
                        selected = sorted(
                            candidates, key=lambda x: (x in low, x[2], x[0], x[3])
                        )[:3]
                        for row in selected:
                            last[row[3]] = row
                        shown.update(selected)
                        previous = set(candidates)
                        checks += len(selected)
                    seen_count += len(shown)
            ref = self.result["primary"][method]
            self.assertEqual((seen_count, checks), (ref["unique"], ref["checks"]))
