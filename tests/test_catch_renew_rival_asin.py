"""Independent pair eligibility oracle and censorship tests with synthetic prices."""

import json
import unittest
from hashlib import sha256
from itertools import product

from optional import catch_renew_rival_asin as trial


class RivalAsin(unittest.TestCase):
    def test_archive_totals(self):
        raw = trial.OUT.read_bytes()
        self.assertEqual(sha256(raw).hexdigest(), trial.PIN)
        trial.validate(json.loads(raw))

    def test_same_shipping_class_and_delivered_price(self):
        board = {
            "x": (700, 0, True, False),
            "y": (500, 100, False, True),
            "z": (150, 900, False, True),
            "a": (100, 20, False, False),
            "p": (700, 50, False, True),
            "q": (10, 40, True, True),
            "n": "noFee",
        }
        self.assertEqual(trial.pair(board), ("y", "p"))
        self.assertEqual(trial.pair(dict(reversed(list(board.items())))), ("y", "p"))
        self.assertIsNone(trial.pair({k: board[k] for k in ("x", "y", "a", "q", "n")}))

    def test_ties_and_no_substitution(self):
        board = {k: (80, 20, False, True) for k in ("b", "a", "c")}
        slots = {i: (i * 3600 + 45, dict(board)) for i in range(8)}
        slots[2][1]["c"] = (1, 2, False, True)
        occupants = trial.pair(slots[0][1])
        self.assertEqual(occupants, ("a", "b"))
        self.assertEqual(trial.follow(slots, 0, occupants), ([(100, 100)] * 8, "full"))
        self.assertEqual(
            trial.masks([(99, 99), (100, 80), (100, 101), (103, 99), (101, 103)], 100),
            (3, 3, 1, 2, 0),
        )

    def test_gaps_end_the_pair(self):
        board = {
            "L": (40, 2, True, False),
            "R": (41, 2, True, False),
            "C": (110, 20, True, False),
        }
        for k, quote in [
            ("invalid", "conflict"),
            ("scope", (1, 0, False, False)),
            ("scope", (1, 0, True, True)),
            ("absent", None),
            ("product", None),
        ]:
            slots = {i: (3600 * i + 29, dict(board)) for i in range(8)}
            if k == "absent":
                del slots[4][1]["L"]
            elif k == "product":
                del slots[4]
            else:
                slots[4][1]["L"] = quote
            self.assertEqual(
                trial.follow(slots, 0, trial.pair(board)), ([(42, 43)] * 4, k)
            )

    def test_hidden_recovery_and_crossed_peaks(self):
        valid = trial.resumed([3, 0, 1, 2, 3])
        self.assertEqual(
            (valid["target"], valid["newInside"], valid["lastOrEdges"]), (1, 1, 0)
        )
        fake = trial.resumed([3, 1, 2, 3])
        self.assertEqual((fake["target"], fake["peaksFalse"]), (0, 1))
        self.assertEqual(trial.resumed([3, 0, 2, 0])["target"], 0)
        self.assertEqual(trial.resumed([3, 0, 2, 3])["lastRunOrEdges"], 1)
        self.assertEqual(trial.resumed([3, 0, 3, 1, 2, 3])["lastRunOrEdges"], 0)

    def test_grouped_price_encoding(self):
        for n in range(1, 9):
            for vals in product((1, 100, 2**32 - 1), repeat=n):
                body = trial.pack(vals)
                self.assertEqual(trial.unpack(body), vals)
                self.assertEqual(
                    len(body),
                    5 * (1 + sum(vals[j] != vals[j - 1] for j in range(1, n))),
                )
        for invalid in [[], [0], [-1], [True], [1] * 9, [2**32]]:
            with self.assertRaises(ValueError):
                trial.pack(invalid)
        data = trial.pack((2, 3, 9))
        for bad in [
            b"",
            data[:-1],
            b"\0" + data[1:],
            data[:10] + data[5:10],
            data[:5] + b"\x03" + data[6:],
        ]:
            with self.assertRaises(ValueError):
                trial.unpack(bad)

    def test_independent_truth_table(self):
        # Exhaust all 4^5 availability histories, computing each claim by seller.
        for states in product(range(4), repeat=5):
            boards = [tuple(k for k in (1, 2) if state & k) for state in states]
            totals = trial.adjacent(states)
            calls = [
                (i, k) for i in range(1, 5) for k in boards[i] if k not in boards[i - 1]
            ]
            rebounds = [i for i in range(1, 5) if not boards[i - 1] and boards[i]]
            self.assertEqual(totals["seller"], len(calls))
            self.assertEqual(totals["group"], len(rebounds))
            stable = sum(all(3 - k in row for row in boards[: i + 1]) for i, k in calls)
            self.assertEqual(totals["neverLeft"], stable)
            self.assertEqual(
                totals["swap"],
                sum(
                    3 - k in boards[i - 1] and 3 - k not in boards[i] for i, k in calls
                ),
            )
            self.assertEqual(
                totals["stayed"],
                sum(3 - k in boards[i - 1] and 3 - k in boards[i] for i, k in calls),
            )
            self.assertEqual(
                totals["extraSimultaneous"], sum(len(boards[i]) == 2 for i in rebounds)
            )
            final = trial.resumed(states)
            real = int(bool(boards[-1]) and bool(rebounds))
            self.assertEqual(final["target"], real)
            self.assertEqual(
                final["newInside"], int(real and bool(boards[0]) and bool(boards[-2]))
            )
            self.assertEqual(
                final["peaksFalse"],
                int(
                    not real
                    and bool(boards[-1])
                    and all(any(k not in row for row in boards[:-1]) for k in (1, 2))
                ),
            )
            self.assertLessEqual(final["lastOrEdges"], real)
            self.assertLessEqual(final["lastRunOrEdges"], real)

    def test_nonoverlap_windows(self):
        report = trial.summarize({(3, 0, 2, 1, 1, 0, 1, 2): 3, (3, 0, 3): 1})
        self.assertEqual(report["steps"]["edges"], 23)
        self.assertEqual(
            [report["resume"][str(s)]["windows"] for s in trial.WINDOWS], [10, 6, 3]
        )
        self.assertEqual(report["resume"]["3"]["target"], 6)

    def test_evidence_damage(self):
        for route in [
            ("population", "missingStart"),
            ("censor", "full"),
            ("comparisons", "higher", "steps", "stayed"),
            ("comparisons", "lower", "resume", "3", "newInside"),
            ("comparisons", "premium", "resume", "7", "peaksFalse"),
        ]:
            data = json.loads(trial.OUT.read_bytes())
            ref = data
            for k in route[:-1]:
                ref = ref[k]
            ref[route[-1]] += 1
            with self.assertRaises(ValueError):
                trial.validate(data)


if __name__ == "__main__":
    unittest.main()
