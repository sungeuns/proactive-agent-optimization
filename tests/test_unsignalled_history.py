import copy
import itertools
import json
import unittest
from collections import Counter
from contextlib import redirect_stdout
from datetime import UTC, datetime
from io import BytesIO, StringIO
from unittest.mock import patch

from optional import unsignalled_history as u


def run(rows, days, times=None, budget="one", limited=False):
    series = u.features(rows, days, limited)
    checks, hits = u.observe(
        series, times if times is not None else range(1, len(days)), budget
    )
    return dict(zip(u.POLICIES, zip(checks, hits, strict=True), strict=True))


class UnsignalledHistoryTest(unittest.TestCase):
    def test_shipping_rule_exact_total_and_boundary(self):
        self.assertEqual(u.amount(1999, 0), 2249)
        self.assertEqual(u.amount(2000, 0), 2000)
        self.assertEqual(u.amount(0, 50), 0)
        for price in [0, 1599, 1999, 2000, 2001]:
            for discount in (0, 50, 250):
                values = u.quotes(
                    2100, 2100, price, u.amount(price, discount), 0, 0, discount
                )
                self.assertEqual(values[3], values[4])

    def test_missing_and_inconsistent_slots_break_reference_window(self):
        row = {}
        for price in (135, 140, 135):
            u.merge(row, 7, price)
        self.assertEqual(row, {7: 0})
        self.assertEqual(u.classify([100, 99, 90, 0, 80], 90), (2, 3))
        self.assertEqual(u.classify([100, 90, 90, 91, 90], 90), (1, 3))
        self.assertIsNone(u.classify([100, 0, 110, 120], 90))

    def test_fresh_vs_previous_opposite_direction(self):
        row = [(1000, 1100, [1000] * 4, True)]
        results = run(row, [0, 0, 250, 0])
        self.assertEqual(results["unit"], (1, {}))
        self.assertEqual(results["exact"], (1, {0: True}))
        self.assertEqual(results["lag"], (1, {}))
        self.assertEqual(results["fixed"], (0, {}))
        self.assertEqual(results["drop"], (0, {}))
        self.assertEqual(run(row, [0, 0, 250, 0], limited=True), results)
        self.assertEqual(
            run([(1000, 1100, [1000] * 4, False)], [0, 0, 250, 0], limited=True)[
                "exact"
            ],
            (0, {}),
        )

    def test_confirmation_does_not_impute_unobserved_price(self):
        row = [(1000, 1100, [1000, 0, 1000, 0], True)]
        result = run(row, [250, 250, 250, 0])
        self.assertEqual(result["lag"], (1, {}))
        self.assertEqual(result["rank"], (1, {0: True}))

    def test_current_unit_and_old_fee_fallback(self):
        row = [(1000, 1100, [0, 800], True)]
        result = run(row, [0, 0])
        self.assertEqual(result["lag_fee"], (0, {}))
        self.assertEqual(result["repair"], (1, {0: True}))

    def test_personal_check_budget_and_late_success(self):
        row = [
            (1100, 1100, [1150, 750, 1100, 750], True),
            (1100, 1100, [1150, 800, 1100, 800], True),
        ]
        daily = run(row, [0] * 4, budget="visit")
        self.assertEqual(daily["exact"], (2, {0: True, 1: False}))
        self.assertEqual(run(row, [0] * 4, budget="one")["exact"], (1, {0: True}))
        self.assertEqual(
            run(row, [0] * 4, budget="all")["unit"], (2, {0: True, 1: True})
        )

    def test_no_lookahead_in_spending_first_check(self):
        for end in [0, 800, 2500]:
            rows = [(1100, 1100, [1250, 1100, end], True)]
            result = run(rows, [0, 0, 0])
            self.assertEqual(result["unit"], (1, {}))
            self.assertEqual(result["rank"], (1, {}))

    def test_exhaustive_equal_unlimited_access(self):
        for path in itertools.product((0, 800, 1000, 1500), repeat=4):
            rows = [(1000, 1100, [1000, *path], True)]
            observed = run(rows, [0, 250, 0, 0, 250], budget="all")
            self.assertEqual(observed["exact"], observed["rule"])
            self.assertEqual(observed["unit"][1], observed["exact"][1])
            self.assertEqual(observed["rank"][1], observed["exact"][1])

    def test_assignment_and_clock_denominator(self):
        row = (1000, 1100, (1000, 800, *([1000] * (u.N - 1))), False)
        people = Counter(people=9, pairs=9, known=9 * u.N, empty_3=1)
        users = Counter({(i, (row,)): 1 for i in range(8)})
        d = u.evaluate(people, users, 2, -1, 4, None, "one")
        self.assertEqual(d["counts"]["visits"], 9 * 17)
        self.assertEqual(d["counts"]["reachable"], 2)
        self.assertEqual(d["policies"]["exact"]["first"], 2)
        for phase in range(4):
            trial = u.evaluate(people, users, 2, -1, 4, phase, "one")
            self.assertEqual(trial["counts"]["reachable"], 8 if phase == 0 else 0)

    def test_disjoint_other_buyer_pairs_and_both_errors(self):
        def sale(hour, fee, key=(1, 1)):
            return u.parcel.Sale(
                key, datetime(2018, 6, 15, hour, tzinfo=UTC), 9000, fee, 9000 + fee
            )

        rows = [
            sale(1, 1000),
            sale(2, 1500),
            sale(3, 1500),
            sale(4, 1000),
            sale(5, 700),
            sale(5, 800),
            sale(6, 300),
            sale(7, 999, (1, 2)),
        ]
        pairs = u.matches(rows[::-1])
        self.assertEqual(len(pairs), 2)
        self.assertEqual(
            u.shipping(pairs)["budgets"]["100"],
            {"unit": 2, "actual": 1, "copied": 1, "wrong_yes": 1, "wrong_no": 1},
        )

    def test_mutated_counts(self):
        panel = json.loads(u.REPORT.read_bytes())
        u.validate_panel(panel, u.variants())
        for path in (
            ("counts", "known"),
            ("counts", "first"),
            ("changes", "unit_exact", "lost"),
            ("policies", "exact", "first"),
        ):
            data = copy.deepcopy(panel)
            node = data["2019-Oct"]["main"]
            for key in path[:-1]:
                node = node[key]
            node[path[-1]] += 1
            with self.assertRaises(ValueError):
                u.validate_panel(data, u.variants())
        freight = json.loads(u.FREIGHT.read_bytes())
        freight["all"]["budgets"]["100"]["wrong_yes"] += 1
        with self.assertRaises(ValueError):
            u.validate_freight(freight)

    def test_enrollment_and_six_hour_boundaries(self):
        lines = [u.lead.pool.HEADER]

        def append(day, hour, price, owner, event="view"):
            stamp = f"2019-10-{day:02} {hour:02}:00:00 UTC"
            lines.append(f"{stamp},{event},109,0,x,x,{price},{owner},x")

        for owner in (1, 2):
            append(1, 0, 10, owner)
            append(10, 18, 10, owner)
        append(10, 19, 10, 2, "purchase")
        append(11, 5, 8, 3)
        append(11, 6, 9, 3)
        append(11, 7, 8, 3)
        append(11, 12, 11, 3)
        append(27, 23, 13, 3)
        append(28, 0, 14, 3)
        raw = "\n".join(lines)
        with (
            patch.object(u.Path, "open", return_value=BytesIO(raw.encode())),
            patch.object(u.gzip, "open", return_value=StringIO(raw)),
            patch.dict(
                u.lead.board.MONTHS,
                {"2019-Oct": u.hashlib.sha256(raw.encode()).hexdigest()},
            ),
        ):
            counts, users = u.read_panel(u.Path("."), "2019-Oct")
        self.assertEqual(counts["people"], 1)
        phase, basket = next(iter(users))
        self.assertEqual(phase, u.lead.pool.assignment("unsignalled", 1)[1])
        base, cap, series, _ = basket[0]
        self.assertEqual((base, cap), (1000, 1187))
        self.assertEqual(series[:4], (1000, 800, 0, 1100))
        self.assertEqual(series[-1], 1300)
        self.assertEqual(counts["known"], 3)

    def test_cli(self):
        with (
            patch("sys.argv", ["unsignalled_history"]),
            redirect_stdout(StringIO()) as out,
        ):
            u.main()
        self.assertIn("five_percent", out.getvalue())
        self.assertIn("main", out.getvalue())
