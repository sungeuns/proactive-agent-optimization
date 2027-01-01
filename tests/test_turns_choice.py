"""Offline regression for observed demand, the preview allocator and HTTP accounting."""

import hashlib
import json
import unittest
from itertools import product

from optional import turns_choice as trial
from optional import turns_http as calls
from optional import turns_interest as source
from tools.turns_queue import MODES


class TurnsChoice(unittest.TestCase):
    def test_strict_history(self):
        raw = trial.RESULT.read_bytes()
        self.assertEqual(
            hashlib.sha256(raw).hexdigest(),
            "52f3d80a95806596a88e8a91d843e84c15a27a9cf4266c1925cd8aa6017ba920",
        )
        rows = json.loads(raw)
        trial.verify(rows)
        groups = [
            r
            for month in rows.values()
            for sample in month.values()
            for case in sample.values()
            for r in case.values()
        ]
        self.assertEqual(len(groups), 168)
        self.assertEqual(
            sum(
                row["fresh"]["never_served"] < row["arrival"]["never_served"]
                for row in groups
            ),
            77,
        )
        self.assertEqual(
            sum(
                row["fresh"]["never_served"] > row["arrival"]["never_served"]
                for row in groups
            ),
            3,
        )
        self.assertEqual(
            sum(row["fresh"]["first"] > row["rotate"]["first"] for row in groups), 71
        )
        rows["2019-Nov"]["main"]["open"]["500"]["fresh"]["first"] -= 1
        with self.assertRaises(ValueError):
            trial.verify(rows)

    def test_measured_request_weights(self):
        self.assertEqual(calls.units(), [2, 4])
        raw = calls.RESULT.read_bytes()
        self.assertEqual(
            hashlib.sha256(raw).hexdigest(),
            "2b6321071b795b8b12c286bd3df44ef76d8212bfc3d0bffe608f81304e60d8dd",
        )
        all_rows = json.loads(raw)
        calls.verify(all_rows)
        observed = all_rows.pop("2019-Nov")
        for month in all_rows.values():
            self.assertTrue(all(row["absent"] == 0 for row in month.values()))
        self.assertEqual(
            [
                observed[f"open-1000-{n}-{m}"]["never_served"]
                for n, m in product((4, 2), ("arrival", "fresh"))
            ],
            [334, 46, 28, 3],
        )
        self.assertEqual(
            [
                observed[f"open-1000-2-{m}"]["first"]
                for m in ("arrival", "rotate", "fresh")
            ],
            [1047, 1025, 1088],
        )
        before = observed["open-1000-4-arrival"]
        after = observed["open-1000-2-fresh"]
        self.assertEqual((before["people"], after["people"]), (1280, 1280))
        self.assertEqual((before["http"], after["http"]), (6316, 4452))

    def test_equivalence_on_unseen_orders(self):
        watches = [(10, 1), (20, 2), (10, 3), (10, 4), (30, 1)]
        order = {w: i for i, w in enumerate(watches)}
        public = [watches[:3], watches, watches[1:], watches[::-1]]
        owners, groups, index = trial.project(order, public)
        self.assertEqual(owners, [1, 2, 1, 1, 3])
        for mode, cap, blocked in product(trial.NAMES, range(1, 5), range(1, 6)):

            def ok(w, d, block=blocked):
                return index[w] != block and d != 1

            valid = {
                index[w]: [day for day, r in enumerate(public) if w in r and ok(w, day)]
                for w in order
                if index[w] != blocked
            }
            row = trial.play(owners, groups, valid, cap, mode)
            win, charged, _, _ = source.replay(
                public, order, trial.NAMES[mode], cap, False, ok
            )
            self.assertEqual(row["absent"], len(valid) - len(win))
            self.assertEqual(
                row["first"], sum(d == valid[index[w]][0] for w, d in win.items())
            )
            self.assertEqual(row["checks"], sum(charged.values()))

    def test_empty_observations_do_not_consume_capacity(self):
        for mode in MODES:
            row = trial.play([1, 2], [[], [2], [], [1, 2]], {1: [3], 2: [1]}, 1, mode)
            self.assertEqual(
                (row["checks"], row["first"], row["never_served"]), (2, 2, 0)
            )
