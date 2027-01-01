import hashlib
import json
import unittest
from collections import Counter
from unittest.mock import patch

from optional import when_panel as p
from tools.sale_times import Invalid


class WhenPanel(unittest.TestCase):
    def test_missing_rebound_and_delayed_signals(self):
        observed = [110, None, 99, 99, None, 99, 100, 95] + [100] * 6
        lower, missing, change = p.series(100, observed)
        self.assertEqual(lower, 0b10101100)
        self.assertEqual(missing, 0b00010010)
        self.assertEqual(change, 0b111000101)
        run = p.first_run(lower)
        self.assertEqual(run, 0b1100)
        self.assertEqual(
            p.score(0b100010, lower, run, missing), (False, False, True, 2, 1)
        )
        self.assertEqual(
            p.score(0b111000, lower, run, missing), (False, True, True, 1, 0)
        )
        self.assertEqual(p.score(0b111, lower, run, missing), (True, True, True, 3, 1))
        self.assertEqual(
            p.score(0b11, lower, run, missing), (False, False, False, 2, 1)
        )
        self.assertEqual(p.slots(change), [1, 5, 197, 453, 453])
        self.assertEqual(p.slots(1 << 14 & p.FULL), [0] * 5)
        self.assertEqual(p.slots(1 << 13), [1 << 13] * 5)
        with self.assertRaises(Invalid):
            p.series(100, observed[:-1])

    def test_run_and_calendar_intersection(self):
        histories = Counter(
            {0: 9, 1: 17, 12: 8, 8: 1, 16: 5, 2**13: 4, 21: 7, 76: 11, p.FULL: 2}
        )
        counts = p.coverage(histories)
        for mask, value in enumerate(counts):
            self.assertEqual(value, sum(n for m, n in histories.items() if m & mask))
            emitted = 0
            for bit in p.BITS:
                if bit & mask:
                    emitted |= bit
                elif emitted:
                    break
            self.assertEqual(p.first_run(mask), emitted)
        expected = p.oracle(histories)
        for n in p.BUDGETS:
            self.assertEqual(
                expected["ever"][str(n)],
                max(v for i, v in enumerate(counts) if i.bit_count() == n),
            )
            for mask in p.fixed(n):
                self.assertEqual(mask.bit_count(), n)
                self.assertLessEqual(mask, p.FULL)
        self.assertEqual(p.fixed(1), (1, 128))

    def test_history_prefix_never_consults_future(self):
        catalog = {1: (1, 7), 2: (2, 8)}
        past = [{1: 100, 2: 100} for _ in range(15)]
        past[2][1] = 70
        past[5][2] = 90
        market, stores = p.train(catalog, past)
        self.assertEqual(market[:2], (2, 16))
        self.assertEqual(stores[2][0], 16)
        with self.assertRaises(Invalid):
            p.train(catalog, past + [{}])
        for offset in [1, 5]:
            future = [{1: 100, 2: 100} for _ in p.BITS]
            future[offset] = {1: 50, 2: 50}
            r = p.replay(catalog, [{}] + past + future)
            self.assertEqual(r["marketOrder"][:2], [17, 20])
            v = r["all"]["scores"]["1"]
            self.assertEqual(v["market"]["ever"], 2 if offset == 1 else 0)
            self.assertEqual(v["itemChange"]["ever"], 2)

    def test_group_costs_include_non_target_changes(self):
        records = [(9, 0, 0, 1), (9, 2, 0, 2), (10, 2, 0, 2)]
        ids = [(i, h) for i, h in enumerate((0, 1 << 31, 0))]
        store = p.sensitivity(records, ids, "1")
        separate = p.sensitivity(records, ids, "4")
        self.assertEqual(store["sent"], 3)
        self.assertEqual(store["scores"]["1"]["first"], 1)
        self.assertEqual(separate["scores"]["1"]["first"], 2)
        self.assertEqual(store["singletonSent"], 1)
        self.assertEqual(separate["singletonSent"], 3)
        self.assertEqual(store["completeChecks14"], 5)
        self.assertEqual(separate["completeChecks14"], 3)

    def test_offline_and_tampering(self):
        raw = p.OUT.read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(), p.PIN)
        with patch.object(p.panel, "load", side_effect=AssertionError):
            d = p.verify(json.loads(raw))
        self.assertEqual(d["total"]["all"]["eligible"], 45106)
        self.assertEqual(d["total"]["all"]["scores"]["1"]["itemChange"]["first"], 37179)
        d["months"]["2025-07"]["grouped"]["item"]["scores"]["1"]["checks"] += 1
        d["total"] = p.totals(d["months"])
        with self.assertRaises(Invalid):
            p.verify(d)
