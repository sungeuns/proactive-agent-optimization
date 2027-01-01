"""Independent price and calendar oracles for the seven-day summary."""

import json
import unittest
from copy import deepcopy
from itertools import product
from unittest.mock import patch

from optional import catch_renew_usual_history as study
from tools import offerwatch_renew_usual as device


def rows(totals):
    return {
        d: (86400 * d + 5, {b"seller": (amount - 100, 100, False, False)}, 1)
        for d, amount in enumerate(totals)
        if amount is not None
    }


def replay(raw, last=7):
    table = study.report()
    study.panel(table, raw, (0, last))
    for p in table["policies"].values():
        study.check_policy(p, table["calendar"])
    return table, table["policies"]["cap95drop5"]


class UsualHistory(unittest.TestCase):
    def test_private_terms_fixed_from_first_price(self):
        self.assertEqual(
            study.policies(9999),
            ((9499, 500), (9499, 100), (9499, 1000), (9999, 500), (5000, 200)),
        )
        self.assertEqual(study.policies(1)[0], (0, 1))

    def test_rank_counts_days_including_ties(self):
        for prior in product((99, 100, 101), repeat=7):
            rank = sorted(prior)[2]
            self.assertEqual(study.bounds(prior), (rank, rank))
            for floor in (100, 101):
                accept = sum(x >= floor for x in prior) >= 5
                flags = study.choices(prior, floor)
                self.assertEqual(flags["third"], accept)
                self.assertEqual(flags["all"], accept)
                self.assertEqual(flags["mean"], sum(prior) / 7 >= floor)
                self.assertEqual(
                    study.decide((rank, rank), floor), "yes" if accept else "no"
                )

    def test_sparse_dates_against_every_completion(self):
        for prior in product((None, 99, 100), repeat=7):
            known = sum(x == 100 for x in prior)
            choices = {
                known + sum(fill) >= 5
                for fill in product((0, 1), repeat=prior.count(None))
            }
            expected = {frozenset({True}): "yes", frozenset({False}): "no"}.get(
                frozenset(choices), "unknown"
            )
            self.assertEqual(study.decide(study.bounds(prior), 100), expected)
            self.assertEqual(study.assess(prior, 100), expected)

    def test_device_and_history_agree_with_incomplete_observations(self):
        for first in product((None, 99, 100), repeat=6):
            for yesterday in (99, 100):
                prior = first + (yesterday,)
                expected = {"yes": "candidate", "no": "skip", "unknown": "hold"}[
                    study.assess(prior, 100)
                ]
                for method in ("week", "third"):
                    facts = device.evidence(list(prior), method)
                    self.assertEqual(
                        device.evaluate(yesterday, 95, method, facts, 95, 5), expected
                    )

    def test_malformed_evidence(self):
        for bad in ((100,) * 6, (100,) * 8, (0,) * 7, (True,) * 7, (1.0,) * 7):
            with self.assertRaises(ValueError):
                study.bounds(bad)
        for bad in ((101, 100), (0, None), (True, 100)):
            with self.assertRaises(ValueError):
                study.decide(bad, 100)

    def test_recent_drop_alone_is_a_false_alarm(self):
        _, p = replay(rows([10000] + [9400] * 5 + [10000, 9500]))
        self.assertEqual(
            p["counts"],
            {
                "entered": 1,
                "qualified": 0,
                "previousFalse": 1,
                "previousMiss": 0,
                "reversal": 1,
            },
        )
        self.assertEqual(p["rules"]["previous"]["fp"], 1)
        self.assertEqual(p["rules"]["third"]["tn"], 1)
        self.assertEqual(p["oneHidden"]["no"], 6)

    def test_recent_small_drop_can_also_amend_a_miss(self):
        _, p = replay(rows([10000] * 5 + [9250, 9600, 9500]))
        self.assertEqual(p["counts"]["previousMiss"], 1)
        self.assertEqual(p["counts"]["qualified"], 1)
        self.assertEqual(p["oneHidden"]["yes"], 1)
        self.assertEqual(p["oneHidden"]["unknownTrue"], 5)

    def test_shadow_vs_median_and_zero_crossings(self):
        _, p = replay(rows([10000] * 3 + [9000] * 3 + [10200, 9500]))
        self.assertEqual(p["rules"]["median"]["fp"], 1)
        self.assertEqual(p["rules"]["third"]["tn"], 1)
        self.assertEqual(p["oneHidden"]["unknownFalse"], 3)
        for prev, now in ((9500, 9400), (9400, 9500), (10000, 9501)):
            _, p = replay(rows([10000] * 6 + [prev, now]))
            self.assertEqual(p["counts"]["entered"], 0)

    def test_no_backfill_across_sellers_status_or_time(self):
        for reason in ("absent", "differentSeller", "scope", "conflict", "offHour"):
            raw = rows([10000] * 7 + [9500])
            if reason == "absent":
                del raw[2]
            elif reason == "differentSeller":
                raw[2][1][b"other"] = raw[2][1].pop(b"seller")
            elif reason == "scope":
                raw[2][1][b"seller"] = (9900, 100, True, False)
            elif reason == "conflict":
                raw[2][1][b"seller"] = "conflict"
            else:
                raw[2] = (2 * 86400 + 3600, raw[2][1], 1)
            table, p = replay(raw)
            self.assertEqual(table["calendar"]["gaps"], 1)
            self.assertEqual(table["calendar"]["complete"], 0)
            self.assertEqual(p["missing"]["yes"], 1)
            self.assertEqual(p["counts"]["entered"], 0)

    def test_a_missing_previous_day_precludes_reentry(self):
        table, p = replay(rows([10000] * 6 + [None, 9500]))
        self.assertEqual(table["calendar"]["noPrevious"], 1)
        self.assertFalse(any(p["missing"].values()))
        self.assertEqual(p["counts"]["entered"], 0)

    def test_no_posthoc_budget(self):
        table, p = replay(rows([9000] + [11000] * 7 + [9500]), 8)
        self.assertEqual(table["calendar"]["complete"], 2)
        self.assertEqual(table["calendar"]["contiguous"], 1)
        self.assertEqual(p["counts"]["entered"], 0)

    def test_shipping_included(self):
        raw = rows([10000] * 7 + [9500])
        for d in range(7):
            raw[d][1][b"seller"] = (9400, 600, False, False)
        table, p = replay(raw)
        self.assertEqual(p["counts"]["qualified"], 1)
        self.assertEqual(table["calendar"]["watches"], 1)

    def test_compact_json_length(self):
        for prior in ((9, 10, 1, 1000, 100, 1200, 12), (1,) * 7):
            today = 732
            arrays = (
                [prior[-1], today],
                [prior[-1], today, sorted(prior)[2]],
                [*prior, today],
                [today],
            )
            lengths = tuple(
                len(json.dumps(a, separators=(",", ":")).encode()) for a in arrays
            )
            self.assertEqual(study.payload(prior, today), lengths)

    def test_no_original_archive_needed(self):
        with patch.object(study.source, "SOURCE", study.OUT.with_suffix(".absent")):
            data = json.loads(study.OUT.read_bytes())
            study.validate(data)
            self.assertEqual(study.source.digest(study.OUT), study.PIN)
            self.assertEqual(
                sum(p["calendar"]["complete"] for p in data["panels"].values()), 1550900
            )
            for label in ("1", "2"):
                for subtype, key in (
                    ("counts", "previousFalse"),
                    ("oneHidden", "no"),
                    ("products", "entered"),
                ):
                    bad = deepcopy(data)
                    bad["panels"][label]["policies"]["cap95drop5"][subtype][key] = -1
                    with self.assertRaises(ValueError):
                        study.validate(bad)
                bad = deepcopy(data)
                bad["panels"][label]["policies"]["cap95drop5"]["rules"]["third"][
                    "fn"
                ] = 1
                with self.assertRaises(ValueError):
                    study.validate(bad)
