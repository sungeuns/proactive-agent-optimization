"""October replays and deterministic small fixtures."""

import json
import unittest

from optional import directory_transfer as d


class NewPanel(unittest.TestCase):
    def test_two_months(self):
        data = json.loads(d.REPORT.read_bytes())
        self.assertEqual(
            d.lab.digest(d.REPORT.read_bytes()),
            "48b23c1abb0b1825d7736c3c5a7582bd2be168dd27688015e6baef3c368e2ad3",
        )
        d.verify(data)
        self.assertEqual(sum(sum(p["daily_rows"]) for p in data.values()), 3181994)
        self.assertEqual(data["2026-10"]["daily_rows"][:9], [0] * 9)
        for month, hits in [
            ("2025-10", [2303, 2648, 4738, 5636, 1634]),
            ("2026-10", [2126, 2628.25, 5424, 6449, 1829]),
        ]:
            case = data[month]["full"]
            self.assertEqual(
                [
                    sum(case["arms"][name]["hits"]) / 4
                    for name in ("direct", "large", "counts", "prices", "late")
                ],
                hits,
            )
        data["2025-10"]["full"]["arms"]["prices"]["reads"][0] -= 1
        with self.assertRaises(ValueError):
            d.verify(data)

    def test_no_interpolation(self):
        old = {1: {1: 100, 2: 100, 3: 100}, 2: {1: 100}}
        current = {1: {1: 90, 2: 99, 3: 101, 4: 80}, 3: {5: 60}}
        rows = d.public(old, current)
        self.assertEqual(rows["prices"], [(1, 1, 90), (1, 2, 99)])
        self.assertEqual(rows["counts"], [(1, 1, 2)])
        self.assertIn((2, 1, 0), rows["delta"])
        self.assertIn((3, 5, 60), rows["delta"])

    def test_paid_bulletin_recheck_and_lag(self):
        local = {s: {1: 100} for s in range(20)}
        current = local | {17: {1: 90}}
        board = d.public(local, current)
        reader = d.lab.ActiveReader(local, dict.fromkeys(local, 1.0))
        order = list(local)
        for k in ("prices", "only", "counts", "delta"):
            self.assertEqual(d.rank(reader, local, k, order, 1, board, []), set())
            self.assertEqual(d.rank(reader, local, k, order, 2, board, []), {17})
        self.assertEqual(d.rank(reader, local, "late", order, 2, board, []), {0})
        reader.observe({17}, {17: {1}})
        self.assertEqual(d.rank(reader, local, "only", order, 2, board, []), set())
