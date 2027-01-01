"""Edge cases and an independent enumeration of the delayed-check rule."""

import itertools
import unittest

from optional import catch_renew_margin_data as lab


def fixture(rows):
    shop = ("c", "s")
    key = shop + ("sku",)

    def day(i):
        return f"2026-11-{i:02}"

    out = []
    for i, row in enumerate(rows, 1):
        if row == "missing":
            out.append((day(i), set(), {}))
        elif row is None:
            out.append((day(i), {shop}, {}))
        else:
            choices = row if isinstance(row, list) else [row]
            out.append(
                (
                    day(i),
                    {shop},
                    {
                        key: {
                            (price, str(n), day(start), day(end))
                            for n, (price, start, end) in enumerate(choices)
                        }
                    },
                )
            )
    return lab.score(out)["cases"]


class MarginHistory(unittest.TestCase):
    def test_later_start_and_delayed_issue(self):
        sale = (95, 4, 10)
        x = fixture([(100, 1, 2), (95, 2, 3), None, sale, sale])["one"]
        self.assertEqual(x["first"]["unresolved"], 1)
        self.assertEqual(x["dated"]["later_start"], 1)
        self.assertEqual(x["dated"]["gain"], 1)
        self.assertEqual(x["plus3"]["hits"], 1)

    def test_near_expiry_margin_recovers_later_offer(self):
        later = (95, 4, 10)
        x = fixture([(100, 1, 2), (95, 2, 4), None, later, later])["one"]
        self.assertEqual(x["dated"]["unresolved"], 1)
        self.assertEqual(x["plus1"]["later_start"], 1)
        self.assertEqual(x["plus1"]["hits"], 1)

    def test_single_sale_held_too_long(self):
        sale = (99, 2, 4)
        x = fixture([(100, 1, 2), sale, sale])["one"]
        self.assertEqual(x["first"]["hits"], 1)
        self.assertEqual(x["dated"]["checks"], 1)
        self.assertEqual(x["plus1"]["loss"], 1)
        self.assertEqual(x["plus3"]["checks"], 0)

    def test_branch_gap_and_regenerated_price(self):
        x = fixture([(100, 1, 2), (95, 2, 3), "missing", (95, 4, 7)])["one"]
        self.assertEqual(x["gap_gt_1"], 1)
        self.assertEqual(x["expired"], 1)
        self.assertEqual(x["first"]["hits"], 1)
        self.assertEqual(x["dated"]["loss"], 1)

    def test_cutoff_equality_and_price_preference(self):
        sale = (100, 2, 3)
        x = fixture([(100, 1, 2), sale, sale])
        self.assertEqual(x["one"]["expired"], 1)
        self.assertEqual(x["one"]["first"]["hits"], 0)
        self.assertEqual(x["inclusive"]["dated"]["hits"], 1)
        self.assertEqual(x["cheaper"]["issued"], 0)
        self.assertEqual(x["three"]["delivered"], 0)

    def test_no_retroactive_inclusion(self):
        sale = (99, 2, 7)
        x = fixture([(100, 1, 2), (80, 1, 9), [sale, (97, 3, 8)], sale])["one"]
        self.assertEqual(x["issued"], 1)
        self.assertEqual(x["delivered"], 0)
        self.assertEqual(fixture([[sale, sale], sale])["one"]["watches"], 0)

    def test_exhaustive_small_histories(self):
        days = [10, 11, 12, 14, 17]
        for values in itertools.product((0, 1, 2, 4, 8), repeat=4):
            notices = {
                i: (d, d + values[i - 1])
                for i, d in enumerate(days)
                if i and values[i - 1]
            }
            for lag in range(4):
                observations = lab.trial(days, notices, notices, lag)
                possible = [j for j in range(1, len(days)) if j - lag in notices]
                if not possible:
                    self.assertFalse(observations)
                    continue
                self.assertEqual(
                    observations["reachable"], int(any(j in notices for j in possible))
                )
                for arm, extra in lab.ARMS.items():
                    choice = next(
                        (
                            j
                            for j in possible
                            if extra is None or notices[j - lag][1] - days[j] > extra
                        ),
                        None,
                    )
                    self.assertEqual(arm in observations, choice is not None)
                    if choice is not None:
                        self.assertEqual(
                            observations[arm]["hits"], int(choice in notices)
                        )
                        self.assertEqual(
                            observations[arm]["gain"],
                            int(choice in notices and possible[0] not in notices),
                        )

    def test_aggregate_reconciliation(self):
        data = lab.read()
        x = data["all"]["cases"]["one"]
        x["dated"]["hits"] += 1
        data["joined"]["city"]["cases"]["one"]["dated"]["hits"] += 1
        with self.assertRaises(ValueError):
            lab.validate(data)
