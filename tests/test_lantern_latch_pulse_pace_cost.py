import unittest
from unittest.mock import patch

from optional import lantern_latch_pulse_pace_cost as cost


def replay(prices):
    result = cost.blank()
    rows = [prices] + [[100] * 25 for _ in range(9)]
    cost.assess(result, 1000000, range(1, 26), rows)
    return result


class CostTest(unittest.TestCase):
    def test_delta_includes_rises_and_multibyte_indices(self):
        old = (100,) * 130
        new = (99,) + (100,) * 128 + (30000,)
        self.assertEqual(cost.delta(6, old, old), b"")
        encoded = cost.delta(6, old, new)
        self.assertEqual(cost.apply_delta(6, old, encoded), new)
        for bad in (encoded[:-1], encoded + b"X", b"D\x06\x02\x00\x09\x00\x08"):
            with self.assertRaises(ValueError):
                cost.apply_delta(6, old, bad)
        with self.assertRaises(ValueError):
            cost.apply_delta(7, old, encoded)

    def test_zero_frames_at_constant_prices_and_rise_only(self):
        static = replay([100] * 25)
        full = static["arms"]["full"]
        self.assertEqual(full["frames"], 20)
        self.assertEqual(full["bytes"], 20 * (16 + 2 + 10))
        self.assertEqual(full["with64"], full["bytes"] + 20 * 64)
        for name in ("changed", "delta", "direct"):
            self.assertEqual(static["arms"][name]["bytes"], 0)
        rise = replay([100] * 5 + [101] * 20)
        self.assertEqual(rise["arms"]["delta"]["bytes"], 16 + 3 + 2)
        self.assertEqual(rise["arms"]["direct"]["frames"], 0)

    def test_delay_requires_same_price_and_next_observation(self):
        result = replay([100] * 5 + [95, 95, 100, 94, 93] + [100] * 14 + [95])
        self.assertEqual(result["episodes"], 3)
        for name in ("full", "changed", "delta", "direct"):
            self.assertEqual(result["arms"][name]["found"], 3)
        self.assertEqual(result["arms"]["late"]["found"], 1)
        self.assertEqual(result["arms"]["late"]["missed"], 2)

    def test_loss_counts_nonmatching_frames_and_resets_by_group(self):
        # Nine nonmatching falls then a single crossing in the tenth frame.
        row = [100] * 5 + [99, 100] * 9 + [95, 95]
        result = replay(row)
        self.assertEqual(result["episodes"], 1)
        self.assertEqual(result["arms"]["direct"]["frames"], 10)
        self.assertEqual(result["arms"]["lost"]["found"], 0)
        self.assertEqual(
            result["arms"]["lost"]["bytes"], result["arms"]["direct"]["bytes"]
        )
        self.assertEqual(result["arms"]["late"]["found"], 1)
        rows = [[100] * 5 + [99, 100] * 8 + [95] * 4] + [[100] * 25] * 9
        separate = cost.blank()
        cost.assess(separate, 1000000, range(1, 26), rows)
        rows[0] = [100] * 5 + [95] * 20
        cost.assess(separate, 1000000, range(1, 26), rows)
        self.assertEqual(separate["arms"]["lost"]["found"], 2)

    def test_pinned_report_needs_no_raw_prices(self):
        with patch.object(cost.calendar, "groups", side_effect=AssertionError):
            saved = cost.read()
            all_months = cost.totals(saved)
        self.assertEqual((all_months["groups"], all_months["episodes"]), (9357, 46988))
        self.assertEqual(all_months["arms"]["direct"]["with64"], 6235872)
        saved["panels"]["mar"]["arms"]["direct"]["frames"] += 1
        with self.assertRaises(ValueError):
            cost.check(saved)
