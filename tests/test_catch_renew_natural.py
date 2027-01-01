"""Independent cap enumeration, removable observations and restricted public anchors."""

import itertools
import unittest
from collections import Counter

from optional import catch_renew_natural as n


class Natural(unittest.TestCase):
    def test_integer_budget_intervals(self):
        self.assertEqual(n.limits([100, 125, 75, 102, 110, 115]), (115, 125))
        for a, b in itertools.product(range(1, 5), repeat=2):
            for mid in itertools.product((None, 1, 2, 3, 4), repeat=4):
                p = (a, *mid, b)
                expected = Counter()
                for cap in range(1, 6):
                    if a > cap or b > cap:
                        continue
                    mask = sum(
                        2**j for j, v in enumerate(mid) if v is not None and v > cap
                    )
                    if mask:
                        expected[mask] += 1
                self.assertEqual(Counter(dict(n.widths(p))), expected)
                lo, stop = n.limits(p)
                self.assertEqual(stop - lo, sum(expected.values()))

    def test_shared_history_all_anchors(self):
        for mid in itertools.product((None, 1, 2, 3), repeat=5):
            for end in (1, 2, 3):
                p = (*mid, end)
                reduced = n.scoped(p)
                self.assertTrue(set(reduced) <= set(n.records(p)))
                for s in range(4):
                    if p[s] is None:
                        continue
                    full = n.offers(n.records(p), s)
                    for cap in range(max(end, p[s]), 5):
                        truth = any(v is not None and v > cap for v in p[s + 1 : 5])
                        for points in (n.records(p), reduced):
                            self.assertEqual(
                                any(t > s and v > cap for t, v in points), truth
                            )
                        self.assertEqual(full["all"] > cap, truth)
                        self.assertTrue(
                            truth
                            or max(full[k] for k in ("one", "two", "dated")) <= cap
                        )
                        self.assertTrue(not truth or full["undated"] > cap)

    def test_all_censoring_positions(self):
        for pat in range(1, 16):
            row = [0] * 16
            row[pat] = 1
            h = {"3": row}
            scores = n.compare(h, n.train(h))
            witness = {i for i in range(4) if pat & (1 << i)}
            for k in range(5):
                success = []
                consecutive = []
                for seen in itertools.combinations(range(4), k):
                    remaining = set(seen)
                    missing = sorted(set(range(4)) - remaining)
                    hit = bool(remaining & witness)
                    success.append(hit)
                    if not missing or max(missing) - min(missing) + 1 == len(missing):
                        consecutive.append(hit)
                    self.assertEqual(scores["subsets"][sum(1 << j for j in seen)], hit)
                arm = scores["retained"][k]
                self.assertEqual(
                    (arm["minimum"], arm["maximum"], arm["sum"]),
                    (min(success), max(success), sum(success)),
                )
                self.assertEqual(arm["arbitrary"], all(success))
                self.assertEqual(arm["consecutive"], all(consecutive))

    def test_multiple_earlier_peaks_and_changed_contract(self):
        p = [100, 400, 100, 300, 100, 100]
        self.assertEqual(n.scoped(p), [(3, 300), (1, 400)])
        early = n.offers(n.records(p), 0)
        self.assertLessEqual(early["one"], 350)
        self.assertGreater(early["all"], 350)
        late = n.offers(n.records(p), 2)
        self.assertEqual(late["dated"], 0)
        self.assertEqual(late["all"], 300)
        self.assertEqual(n.offers(n.records(p), 3)["undated"], 400)
        # A personal voucher at enrollment lowers the outlay from 400 to 100.
        p = [400, 300, 200, 100, 100, 100]
        self.assertFalse(n.scoped(p))
        self.assertGreater(n.offers(n.records(p), 0)["all"], 100)
        self.assertEqual(n.scoped([100, 300, 300, 300, 300, 100]), [(4, 300)])

    def test_unseen_weekday_and_missing_prices(self):
        tables = [{str(i): (100, 100 + t) for i in range(6)} for t in range(6)]
        tables[1]["1"] = (110, 101)
        tables[2]["2"] = (150, 99)
        del tables[3]["1"], tables[1]["3"], tables[5]["4"]
        tables[5]["5"] = (170, 105)
        data = n.batch([("2024-11-18", n.windows(tables, 0))])
        totals = data["counts"]
        self.assertEqual(
            totals,
            {"registered": 6, "clock": 1, "missing_last": 1, "complete": 2, "gap": 2},
        )
        r = data["observed"]["100"]
        self.assertEqual((r["gap_known"], r["gap_unknown"], r["outside"]), (1, 1, 1))
        self.assertEqual(n.at_cap(data["deltas"]["gap"], 109), 1)
        self.assertEqual(n.at_cap(data["deltas"]["gap"], 110), 0)
        with self.assertRaises(ValueError):
            n.at_cap([], True)
        earlier = {"5": [0] * 8 + [1] + [0] * 7}
        learned = n.train(earlier)
        self.assertEqual(learned["fixed"][1], 8)
        self.assertEqual(
            n.compare({"6": earlier["5"]}, learned)["retained"][1]["weekday"], 1
        )

    def test_packing(self):
        rows = [[128, 3, 25, 300], [3, 1, 1], [1, 15, 100, 128, 1000, 32768]]
        self.assertEqual(n.unpack(n.pack(rows)), rows)
        self.assertEqual(n.unpack(b""), [])
        for damaged in (
            b"\x81",
            b"\x02\x00",
            b"\x01\x02",
            b"\x01\x02\x00",
            b"\x81\x00\x02\x01",
        ):
            with self.assertRaises(ValueError):
                n.unpack(damaged)

    def test_saved_result_integrity(self):
        doc = n.verify()
        self.assertEqual(
            n.at_cap(doc["samples"]["interleaved"]["deltas"]["complete"], 500), 1488
        )
        doc["samples"]["test"]["observed"]["100"]["windows"] += 1
        with self.assertRaises(ValueError):
            n.validate(doc)
        doc = n.verify()
        doc["shipping"]["later"]["groups"]["partial"]["methods"]["scoped"][
            "units_missed"
        ] = 1
        with self.assertRaises(ValueError):
            n.validate(doc)


if __name__ == "__main__":
    unittest.main()
