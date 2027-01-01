"""Check signup timing separately from offer discovery or availability."""

import unittest

from optional import signpost_window as study


class SignpostWindow(unittest.TestCase):
    def test_left_inclusive_view_and_exclusive_expiry(self):
        end = study.prior.SIGNUP
        row = study.count(
            [end - age for age in (1, 1800, 1801, 21600, 86400, 172800, 172801)]
        )
        self.assertEqual(row["within"], [2, 4, 5, 6])
        self.assertEqual(row["boundary"], [1, 1, 1, 1])
        for invalid in (end, end + 1, -1):
            with self.assertRaises(ValueError):
                study.count([invalid])

    def test_one_owner_despite_multiple_items_and_unrelated_last_page(self):
        daily = [{1: 1000, 2: 2000, 3: 1500}] * 10
        people = {1: {1: 3, 2: 3, 3: 512}, 2: {1: 1027}, 3: {1: 1}}
        views = {1: [study.prior.SIGNUP - 1, 400, 88888], 2: [800], 3: [500]}
        r = study.window((people, daily, []), views)["100"]
        self.assertEqual(r["owners"], 1)
        self.assertEqual(r["within"], [1, 1, 1, 1])

    def test_replay_totals_by_owner_period(self):
        data = study.load()
        for rate, owners, within in [
            (10, 505, [2, 17, 71, 133]),
            (100, 5107, [6, 185, 902, 1560]),
        ]:
            self.assertEqual(
                study.totals(data, rate),
                {"owners": owners, "within": within, "boundary": [0] * 4},
            )

    def test_reject_inconsistent_windows(self):
        data = study.load()
        first = next(iter(data["windows"].values()))
        first["10"]["within"][0] = first["10"]["owners"] + 1
        with self.assertRaises(ValueError):
            study.check(data)
