"""Check the product panel independently of socket and archive access."""

import json
import unittest
from unittest.mock import patch

from optional import catch_renew_roster_history as r


class Subscription(unittest.TestCase):
    def test_distinct_coverage(self):
        for common in (0, 6, 12):
            sets = list(map(set, r.lists(common)))
            self.assertEqual(len(sets), 16)
            self.assertTrue(all(len(s) == 12 for s in sets))
            self.assertEqual(set.intersection(*sets), set(range(common)))
            self.assertEqual(len(set.union(*sets)), common + 16 * (12 - common))

    def test_symbol_roundtrip(self):
        tape = [10, 111, None, 20, 20, 10, None, None, 1, 2, 12]
        prices = [[v] * 192 for v in tape]
        dummy, above = r.substitute(r.evidence(prices))
        for i, p in enumerate(dummy):
            self.assertEqual(len(str(p[0])), len(str(tape[i])))
            self.assertEqual(above[i][0], tape[i] is not None and tape[i] > 10)
            if i:
                self.assertEqual(p[0] != dummy[i - 1][0], tape[i] != tape[i - 1])
        self.assertEqual(r.marks(dummy, above), r.candidates(prices))
        self.assertEqual(r.candidates(prices), [[k, 5] for k in r.ALL])

    def test_mutations_rejected(self):
        for prefix in ("-", "b", "d", "a-", "a-c", "abC", "ac"):
            syms = [code * 192 for code in prefix.ljust(11, "a")]
            if prefix == "a-":
                # Missing to present requires an explicit change.
                self.assertEqual(syms[2], "a" * 192)
            with self.subTest(prefix=prefix), self.assertRaises(ValueError):
                r.substitute(syms)

    def test_multiple_changes_one_plate(self):
        tape = [[99, 200], [None, 100]] + [[80, 100]] * 9
        for arm, count in (("multi", 3), ("batch", 2), ("full", 2), ("diff", 2)):
            raw = b"".join(
                b"id: " + k.encode() + b"\ndata: " + r.packet(v) + b"\n\n"
                for k, v in r.events(arm, tape)
            )
            self.assertEqual(r.replay(arm, tape[0], raw), (tape, count))
        one = b"id: 1\ndata: [[0,null]]\n\n"
        self.assertIsNone(r.replay("batch", tape[0], one)[0][1][0])
        for bad in (
            one + one,
            one[:-1],
            one.replace(b"0", b"2"),
            one.replace(b"id: 1", b"id: 0"),
        ):
            with self.assertRaises(ValueError):
                r.replay("batch", tape[0], bad)

    def test_private_and_public_routes(self):
        first = r.lists(0)[0]
        other = r.lists(0)[1]
        for arm in ("full", "diff"):
            self.assertEqual(
                r.channels(arm, "/x", first, 0), r.channels(arm, "/x", other, 1)
            )
        for arm in ("item", "multi", "batch", "saved"):
            self.assertNotEqual(
                r.channels(arm, "/x", first, 0), r.channels(arm, "/x", other, 1)
            )

    def test_subscriptions_can_remain_silent(self):
        days = ["2024-06-07"] * 11
        for arm in r.ARMS:
            bill = r.transfer(arm, "/x", days, [[9] * 192] * 11, r.lists(12), None)
            self.assertEqual(bill["events"], 0)
            self.assertEqual(bill["payload"], 0)
            self.assertEqual(bill["device"], bill["header"])
            self.assertGreater(bill["device"], 0)
            self.assertEqual(bill["requests"], {"item": 192, "saved": 160}.get(arm, 16))


class Panel(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with (
            patch.object(r, "Local", side_effect=AssertionError),
            patch.object(r, "study_data", side_effect=AssertionError),
        ):
            cls.data = r.verified()

    def test_recount_summary_without_substitution(self):
        for key in ("early", "late"):
            data = self.data[key]
            for group, row in zip(data["symbols"], data["rows"], strict=True):
                counts = [0] * 10
                for series in zip(*group, strict=True):
                    for i, c in enumerate(series[1:]):
                        counts[i] += (
                            int(series[i] != "-") if c == "-" else r.CODES.index(c) % 2
                        )
                self.assertEqual(row["public_changes"], counts)
                self.assertEqual(row["public_missing"], [s.count("-") for s in group])

    def test_cost_split(self):
        rows = self.data["late"]["rows"]
        self.assertEqual(sum(row["public_returns"] for row in rows), 209)
        for shared in (0, 6, 12):
            for arm in r.ARMS:
                bill = r.totals(rows, shared, arm)
                self.assertEqual(bill["header"] + bill["payload"], bill["device"])
                self.assertEqual(
                    bill["all_links"],
                    bill["device"] + (bill["origin"] if arm in r.SHARED else 0),
                )
                self.assertLessEqual(bill["merge_floor"], bill["origin"])
                if arm in ("full", "diff"):
                    self.assertEqual(bill["origin"] * 16, bill["device"])
            item, batch, public = [
                r.totals(rows, shared, k) for k in ("item", "batch", "diff")
            ]
            self.assertLess(batch["device"], item["device"])
            self.assertGreater(public["device"], item["device"])
            self.assertEqual(public["origin"] < item["origin"], shared != 12)

    def test_pinned_output(self):
        parsed = json.loads(r.OUT.read_bytes())
        parsed["source"] = "x"
        with self.assertRaises(ValueError):
            r.audit(parsed)
