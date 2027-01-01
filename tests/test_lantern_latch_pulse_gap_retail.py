"""Independent, synthetic retail trajectories. The archived TSV is not needed."""

import shutil
import subprocess
import unittest
from tempfile import TemporaryDirectory

from optional import lantern_latch_pulse_gap_retail as r


class RetailTest(unittest.TestCase):
    def test_primary_and_bracketed_windows(self):
        spans = [
            (True, (0, 3600, 10800, 10900)),  # inclusive conservative boundary
            (False, (0, 3600, 10799, 10900)),  # unconfirmed at the check
            (True, (-1, 0, 10801, 10900)),  # 3 h since entry only
            (False, (-2, 0, 1080, 10800)),  # expired at the check
            (True, (0, 1, 12000, 13000)),
            (False, (r.WEEK - 60, r.WEEK - 5, r.WEEK - 1, r.WEEK + 1)),
        ]
        self.assertEqual(
            r.score(spans, (10800, r.WEEK)),
            {
                "found": 5,
                "within3h": 5,
                "bracketed3h": 2,
                "complete_found": 3,
                "complete_within3h": 3,
                "complete_bracketed3h": 2,
            },
        )
        later = r.score(spans, (10900, r.WEEK))
        self.assertEqual((later["found"], later["within3h"]), (2, 1))

    def test_selection_uses_only_prior_and_keeps_missing_watches(self):
        one = ([r.DAY + 3601, 4800, 4950], 168, [])
        missing = ([], 168, [])
        shop = {0: [one] + [missing] * 20, 1: [missing]}
        counts, rows = r.panel(shop)
        self.assertEqual(counts["catalogs"], 3)
        self.assertEqual(counts["public_samples"], 3)
        self.assertEqual(counts["private_samples"], 1)
        self.assertEqual(counts["private_empty"], 2)
        shop[0][0] = (one[0], 0, [(0, 1, 25000, 26000)])
        after_counts, after = r.panel(shop)
        for k in r.BUDGETS:
            row = rows[str(k)]
            self.assertEqual(row["phase_counts"], after[str(k)]["phase_counts"])
            self.assertEqual(row["requests"], 3 * (7 * k + 1))
            self.assertEqual(row["phase_counts"]["private"][12 // k], 2)
            self.assertEqual(row["phase_counts"]["private"][1], 1)
        total = r.totals({"counts": after_counts, "rows": after})
        self.assertEqual(total["arms"]["hindsight"]["phase_counts"][0], 3)
        self.assertEqual(total["arms"]["private"]["within3h"], 1)
        self.assertEqual(total["arms"]["mid"]["found"], 0)

    @unittest.skipUnless(shutil.which("g++"), "optional source replay needs g++")
    def test_real_parser_missing_conflict_flags_shipping_and_close(self):
        base = (16377 * 24 - 1) * 3600
        rows = []

        def add(hour, shipping="1.00", prime="no", second=123):
            stamp = base + hour * 3600 + second
            rows.append(
                "\t".join(
                    [
                        "item",
                        str(stamp),
                        "seller",
                        "9.00",
                        "-",
                        "-",
                        "-",
                        shipping,
                        "-",
                        "-",
                        "-",
                        "-",
                        "yes",
                        prime,
                    ]
                )
                + "\n"
            )

        for i in range(841):
            if i == 675:
                continue
            low = i in (1, 673, 674, 676, 678, 680, 840)
            add(i, "0" if low else "1.00", "yes" if i == 679 else "no")
            if i == 677:
                add(i, "0")  # inconsistent duplicate
            if i == 674:
                add(i, "9.00", second=200)  # later in the same hour
        with TemporaryDirectory() as tmp:
            binary = r.compile_reducer(tmp)
            out = subprocess.check_output([binary], input="".join(rows), text=True)
            for n, registered in ((504, 1), (503, 0)):
                # Last training hour remains present, with no valid neighbor.
                probe = rows[: n + 1] + rows[672:673]
                reduced = subprocess.check_output(
                    [binary], input="".join(probe), text=True
                )
                self.assertEqual(r.parse(reduced)[0]["registered"], registered)
        counts, bins, shops = r.parse(out)
        self.assertEqual(counts["missing"], 3)
        self.assertEqual(sum(bins["train_pairs"]), 672)
        self.assertEqual(bins["public_samples"][0], 1)
        self.assertEqual(bins["episodes"][0], 1)
        [(drops, gaps, episodes)] = shops[0]
        self.assertEqual((drops, gaps), ([r.DAY + 123], 3))
        self.assertEqual(
            episodes,
            [
                (-3477, 123, 3723, 7200),
                (
                    r.WEEK - 7200 + 123,
                    r.WEEK - 3600 + 123,
                    r.WEEK - 3600 + 123,
                    r.WEEK + 1,
                ),
            ],
        )

    def test_pinned_counts_and_schedule_costs(self):
        doc = r.read()
        for k in r.BUDGETS:
            total = r.totals(doc, k)
            self.assertEqual(total["requests"], total["catalogs"] * (7 * k + 1))
            arms = total["arms"]
            for name in ("first", "mid"):
                self.assertGreaterEqual(
                    arms["hindsight"]["within3h"], arms[name]["within3h"]
                )
        doc["counts"]["episodes"] += 1
        with self.assertRaises(ValueError):
            r.check(doc)
