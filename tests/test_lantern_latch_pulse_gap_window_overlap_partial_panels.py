"""Compare the packed 168-hour calculation to direct per-hour loops."""

import itertools
import random
import unittest
from copy import deepcopy
from unittest.mock import patch

from optional import lantern_latch_pulse_gap_window_overlap_partial as audit
from optional import lantern_latch_pulse_gap_window_overlap_partial_join_run as follow
from optional import lantern_latch_pulse_gap_window_overlap_partial_run as run


def direct(shops, k, n):
    counts = dict.fromkeys(
        [
            "watched",
            "sections",
            "no_visible",
            "target",
            "partial",
            "absent_loss",
            "return_loss",
        ],
        0,
    )
    group = dict.fromkeys(["groups", "incomplete", "strict"], 0)
    for shop in shops:
        watches = [r for r in shop if r[0] != "-" and r[1] != "-"]
        counts["watched"] += len(watches)
        for i in range(0, len(watches), 500):
            part = watches[i : i + 500]
            counts["sections"] += 1
            size = len(part)
            group["groups"] += (size + n - 1) // n
            before = [True] * size
            for hour in range(2, 168):
                current = [
                    all(c in "HL" for c in row[max(0, hour - k + 1) : hour + 1])
                    for row in part
                ]
                counts["no_visible"] += not any(current)
                for j in range(0, size, n):
                    complete = all(current[j : j + n])
                    group["incomplete"] += not complete
                    whole = complete and all(before[j : j + n])
                    for index in range(j, min(j + n, size)):
                        if part[index][hour - 1 : hour + 1] != "HL":
                            continue
                        counts["target"] += 1
                        if not current[index]:
                            counts["absent_loss"] += 1
                        elif not before[index]:
                            counts["return_loss"] += 1
                        else:
                            counts["partial"] += 1
                            group["strict"] += whole
                before = current
    group["gained"] = counts["partial"] - group["strict"]
    return counts, group


class Weekly(unittest.TestCase):
    def test_against_independent_hourly_loop(self):
        rng = random.Random(210)
        shops = [
            [
                "HH" + "".join(rng.choices("HL-", weights=(10, 12, 1), k=166))
                for _ in range(501)
            ],
            ["LHL" * 56, "-" * 168],
            ["H-" * 84],
        ]
        totals = run.data._counts(shops)
        stats = run.panel(totals, shops)["windows"]
        for k, n in itertools.product(run.LENGTHS, run.SIZES):
            counts, group = direct(shops, k, n)
            row = stats[str(k)]
            self.assertEqual(counts, {key: row[key] for key in counts})
            self.assertEqual(group, row["groups"][str(n)])

    def test_every_six_hour_prefix(self):
        for word in itertools.product("HL-", repeat=6):
            row = "".join(word) + "-" * 162
            event, gaps = run.masks(row)
            self.assertEqual(
                {i for i in range(168) if event >> i & 1},
                {t for t in range(2, 6) if word[t - 1 : t + 1] == ("H", "L")},
            )
            for k in run.LENGTHS:
                pub = run.visible(gaps, k)
                self.assertEqual(
                    pub,
                    sum(
                        1 << i
                        for i in range(6)
                        if "-" not in word[max(i - k + 1, 0) : i + 1]
                    ),
                )

    def test_observed_counts_and_rejection(self):
        doc = audit.read()
        for name, values in (
            ("retail", (74, 18, 33)),
            ("diesel", (22716, 19304, 22713)),
        ):
            row = doc[name]["windows"]["8"]
            self.assertEqual(
                (row["target"], row["groups"]["100"]["strict"], row["partial"]), values
            )
        changed = deepcopy(doc)
        changed["retail"]["windows"]["2"]["groups"]["100"]["gained"] += 1
        with self.assertRaises(ValueError):
            audit.check(changed)
        with patch.object(audit, "PIN", "0" * 64), self.assertRaises(ValueError):
            audit.read()

    def test_real_reader_and_oracle_agree_on_broken_timeline(self):
        rows = [
            s.ljust(168, "-")
            for s in [
                "HHLHH-LHHL",
                "LLHHLLL-HH",
                "----HHLHHL",
                "-" * 21 + "H" * 13 + "L",
            ]
        ]
        for k, continuous, wait in itertools.product(
            (2, 8), (False, True), (False, True)
        ):
            expected = follow.simulate(rows, k, continuous, wait)
            self.assertEqual(follow.db.replay(rows, k, continuous, wait), expected)
            starts, closed, found = expected
            self.assertTrue(found <= follow.crossings(rows))
            self.assertEqual(3 in starts, wait)
            self.assertEqual(0 in closed, not continuous)
            self.assertEqual((3, 34) in found, wait)

    def test_counts_reject_malformed_rows(self):
        for bad in (["L" * 167], ["X" * 168], []):
            with self.assertRaises(ValueError):
                run.data._counts([bad])
