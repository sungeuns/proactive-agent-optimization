"""The private decision, reconstructed episodes and measured summaries agree."""

import itertools
import unittest
from copy import deepcopy
from unittest.mock import patch

from optional import lantern_latch_pulse_gap_window_overlap_run as audit
from optional import lantern_latch_pulse_gap_window_overlap_run_page as page
from optional import lantern_latch_pulse_gap_window_overlap_run_trial as run


def oracle(row, d):
    visits = range(1, len(row), d)
    events = {t for t in range(2, len(row)) if row[t - 1 : t + 1] == "HL"}
    reachable = set()
    for i in events:
        v = next((t for t in visits if t >= i), None)
        if v and all(x == "L" for x in row[i : v + 1]):
            reachable.add(v)
    pairs = {t for t in visits if t > 1 and row[t] == "L" and row[t - d] != "-"}
    methods = {}
    for name, (mode, wait) in run.METHODS.items():
        enrolled = any(row[t] != "-" for t in visits if wait or t == 1)
        candidates = {
            t
            for t in pairs
            if enrolled and (row[t - d] == "H" if mode != "run" else t in reachable)
        }
        methods[name] = (enrolled, bits(candidates), bits(candidates & reachable))
    return bits(events), bits(reachable), methods


def bits(indices):
    return sum(1 << i for i in indices)


class Crossed(unittest.TestCase):
    def test_full_eight_hour_oracle(self):
        for seq in itertools.product("HL-", repeat=8):
            row = "".join(seq)
            for d in run.DELAYS:
                self.assertEqual(run.score(row, d), oracle(row, d))

    def test_first_price_is_never_a_review(self):
        for row in ("HL--", "H-HL", "-LLL"):
            _, _, arms = run.score(row, 1)
            for _, reviews, _ in arms.values():
                self.assertEqual(reviews & 3, 0)
            run.audit_path(row, 1, arms)

    def test_missing_and_hidden_on_same_ledger(self):
        row = "H-HLLHLH-LHLHLHH"
        for d in run.DELAYS:
            expected = oracle(row, d)[2]
            totals = run.audit_path(row, d, expected)
            self.assertEqual(totals["visits"], 6 * len(range(1, len(row), d)))
            self.assertEqual(
                totals["reviews"], sum(r.bit_count() for _, r, _ in expected.values())
            )

    def test_control_and_summary_tampering(self):
        data = audit.read()
        for field in ("valid", "reviews", "sellers", "enrolled", "unproven"):
            altered = deepcopy(data)
            altered["panels"]["2014"]["delays"]["2"]["methods"]["json_waiting"][
                field
            ] += 1
            with self.assertRaises(ValueError):
                audit.check(altered)
        with patch.object(audit, "PIN", "0" * 64), self.assertRaises(ValueError):
            audit.read()

    def test_page_from_verified_inputs(self):
        self.assertEqual(page.PAGE.read_bytes(), page.render())
        text = page.PAGE.read_text()
        self.assertNotIn("__PANELS__", text)
        self.assertIn("OfferWatch-Run.zip", text)
        self.assertIn("connect-src 'none'", text)
