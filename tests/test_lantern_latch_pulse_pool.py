"""Check bounded catalog retention against uncompressed observation histories."""

import json
import random
import unittest
from itertools import product

from tools.lantern_latch_pulse_pool import UNKNOWN, Book


def truth(path, cap, anchor):
    """Track a candidate from each observed transition, clearing it on exit."""
    origin = None
    for pos in range(anchor, len(path)):
        if path[pos] > cap:
            origin = None
        elif path[pos - 1] > cap:
            origin = pos + 1
    return origin


def retained(path, cut):
    """Find witnesses by scanning from the end, independently of push/eviction."""
    highest = 0
    keep = []
    for t in range(len(path), cut, -1):
        if path[t - 1] > highest:
            highest = path[t - 1]
            keep.append((highest, t))
    return keep[::-1]


def books(width, slots):
    return [Book(width, slots, policy) for policy in ("fixed", "shared", "oldest")]


def restart(book, prices):
    wire = json.loads(json.dumps(book.records()))
    return Book.restore(book.seq, book.slots, book.policy, wire, prices)


class Pool(unittest.TestCase):
    def check_invariants(self, group, paths):
        fixed, shared, _ = group
        for book in group:
            self.assertEqual(book.seq, len(paths[0]))
            self.assertLessEqual(sum(map(len, book.pairs)), book.width * book.slots)
            for i, row in enumerate(book.pairs):
                self.assertEqual(list(row), retained(paths[i], book.cut[i]))
        for i, row in enumerate(fixed.pairs):
            self.assertLessEqual(len(row), fixed.slots)
            self.assertEqual(list(shared.pairs[i])[-len(row) :], list(row))
            self.assertLessEqual(shared.cut[i], fixed.cut[i])

    def check_answer(self, group, i, path, cap, anchor):
        correct = truth(path, cap, anchor)
        fixed, shared, oldest = group
        left = fixed.query(i, cap, anchor)
        right = shared.query(i, cap, anchor)
        if left != UNKNOWN:
            self.assertEqual(right, left)
        for book, result in (
            (fixed, left),
            (shared, right),
            (oldest, oldest.query(i, cap, anchor)),
        ):
            if result == UNKNOWN:
                self.assertGreaterEqual(book.cut[i], anchor)
                self.assertLessEqual(path[-1], cap)
                self.assertLessEqual(max(path[book.cut[i] :]), cap)
            else:
                self.assertEqual(result, correct)

    def test_all_short_two_product_panels_all_anchors(self):
        # 9 + 81 + 729 + 6561 panels. Repeated prices, ties, full and slack pools.
        rounds = list(product((2, 3, 4), repeat=2))
        for length in range(1, 5):
            for panel in product(rounds, repeat=length):
                group = books(2, 2)
                for values in panel:
                    for book in group:
                        book.push(values)
                paths = list(zip(*panel, strict=True))
                self.check_invariants(group, paths)
                for i, cap, anchor in product(
                    range(2), range(1, 5), range(1, length + 1)
                ):
                    self.check_answer(group, i, paths[i], cap, anchor)

    def test_unrestricted_policy_sacrifices_one_product_for_another(self):
        fixed, shared, oldest = group = books(2, 2)
        paths = ([5, 10, 5, 5, 5], [1, 1, 9, 8, 7])
        for values in zip(*paths, strict=True):
            for book in group:
                book.push(values)
        self.check_invariants(group, paths)
        for book in (fixed, shared):
            self.assertEqual(book.query(0, 6, 1), 3)
            self.assertEqual(book.query(1, 8, 1), UNKNOWN)
        self.assertEqual(oldest.query(0, 6, 1), UNKNOWN)
        self.assertEqual(oldest.query(1, 8, 1), 4)

    def test_released_slots_are_available_in_same_round(self):
        # First product would overflow if processed before the second frees a slot.
        for order in ((0, 1), (1, 0)):
            fixed, shared, oldest = group = books(2, 2)
            for values in ((7, 7), (6, 6), (5, 8)):
                for book in group:
                    book.push([values[i] for i in order])
            self.assertEqual(fixed.query(order[0], 6, 1), UNKNOWN)
            for book in (shared, oldest):
                self.assertEqual(book.query(order[0], 6, 1), 2)
                self.assertEqual(book.cut, [0, 0])

    def test_oldest_ties_and_multiple_evictions_from_one_product(self):
        book = Book(3, 2)
        for x in (9, 8, 7):
            book.push([x, x, 20])
        self.assertEqual(book.cut, [1, 0, 0])
        book = Book(4, 2)
        for price in (10, 9, 8, 7, 6):
            book.push([price, 6, 6, 6])
        self.assertEqual(book.cut, [0] * 4)
        self.assertEqual(len(book.pairs[0]), 5)
        book = restart(book, [6] * 4)
        book.push([5] * 4)
        self.assertEqual(book.cut, [4, 0, 0, 0])
        self.assertEqual(list(map(len, book.pairs)), [2] * 4)
        self.assertEqual(book.query(0, 6, 4), UNKNOWN)
        self.assertIsNone(book.query(0, 6, 5))
        self.assertEqual(book.query(0, 5, 1), 6)

    def test_large_rounds_random_walks_monotone_and_json_continuation(self):
        rng = random.Random(652)
        width = 2000
        for slots in (2, 4, 8, 32):
            group = books(width, slots)
            paths = [[] for _ in range(width)]
            for t in range(1, 46):
                values = [
                    (100 - t, 50, 5 + t, rng.randrange(25, 80))[i % 4]
                    for i in range(width)
                ]
                for row, value in zip(paths, values, strict=True):
                    row.append(value)
                for book in group:
                    book.push(values)
                if t in (20, 45):
                    self.check_invariants(group, paths)
                    resumed = [restart(book, values) for book in group]
                    for before, after in zip(group, resumed, strict=True):
                        self.assertEqual(before.records(), after.records())
                    group = resumed
                    for i in range(width):
                        self.check_answer(
                            group, i, paths[i], rng.randint(1, 100), rng.randint(1, t)
                        )

    def test_invalid_push_and_queries_preserve_last_round(self):
        for args in (
            (True, 2),
            (0, 2),
            (2001, 2),
            (2, True),
            (2, 3),
            (2, 2, "invalid"),
        ):
            with self.assertRaises(ValueError):
                Book(*args)
        book = Book(2, 2)
        with self.assertRaises(ValueError):
            book.records()
        book.push([10, 8])
        before = book.records()
        for values in ([9], [9, 7, 1], [9, 0], [9, True], [9, 5.0], [9, 10**12]):
            with self.assertRaises(ValueError):
                book.push(values)
            self.assertEqual(book.records(), before)
            self.assertEqual(book.seq, 1)
        for args in (
            (-1, 4, 1),
            (2, 4, 1),
            (True, 4, 1),
            (0, 0, 1),
            (0, True, 1),
            (1, 4, 0),
            (1, 4, 2),
            (1, 4, True),
        ):
            with self.assertRaises(ValueError):
                book.query(*args)

    def test_malformed_or_overallocated_checkpoint_rejected(self):
        # At revision 5, row 1 borrowed one slot from row 2.
        first = [1, [[8, 2], [6, 3], [5, 5]]]
        second = [0, [[4, 5]]]
        valid = [first, second]
        self.assertEqual(Book.restore(5, 2, "shared", valid, [5, 4]).query(0, 6, 1), 3)
        for records in (
            None,
            [],
            [first],
            [first, second, second],
            [first, None],
            [first, [0, [[7, 1], [4, 5]]]],  # Total storage would exceed four.
            [first, [0, []]],
            [first, [False, [[4, 5]]]],
            [first, [-1, [[4, 5]]]],
            [first, [5, [[4, 5]]]],
            [first, [0, [[4, 4]]]],
            [first, [0, [[4, 6]]]],
            [first, [0, [[4, 5.0]]]],
            [first, [0, [[4, 5, 2]]]],
            [first, [0, [[7, 5]]]],
            [[2, first[1]], second],
            [[0, [[8, True], [5, 5]]], second],
            [[0, [[8, 1], [6, 1], [5, 5]]], second],
            [[0, [[8, 2], [6, 1], [5, 5]]], second],
            [[0, [[5, 1], [5, 5]]], second],
            [[0, [[4, 1], [5, 5]]], second],
            [[0, [[10**12, 1], [5, 5]]], second],
            [[0, [[True, 1], [5, 5]]], second],
        ):
            with self.subTest(records=records), self.assertRaises(ValueError):
                Book.restore(5, 2, "shared", records, [5, 4])
        with self.assertRaises(ValueError):
            Book.restore(5, 2, "fixed", valid, [5, 4])
        with self.assertRaises(ValueError):
            Book.restore(5, 2, "shared", valid, [5, 4.0])
