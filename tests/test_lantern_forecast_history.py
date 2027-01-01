"""Cross-check active ranges, reappearance and independent read counts."""

import itertools
import json
import sqlite3
import unittest
from contextlib import closing
from copy import deepcopy
from datetime import date

from optional import lantern_forecast_history as h


class Announcement(unittest.TestCase):
    def test_current_only(self):
        day = date(2026, 10, 5)
        index = ("1", "2", "3")
        item = index[:2], "B"
        offer = h.agenda.promos.c.Offer
        for start, end, current in ((4, 5, False), (5, 6, True), (6, 7, False)):
            rule = offer(day.replace(day=start), day.replace(day=end), b"one")
            p = h.notice.page(day, {index: rule}, {(index, item[1]): (40, "item")})
            self.assertEqual(h.current(p).get(item, set()), {40} if current else set())
        self.assertEqual(h.relation([30, 40], 40), "multiple")
        self.assertEqual(h.relation([], 40), "absent")
        self.assertEqual(h.relation([30, 30], 40), "lower")
        self.assertEqual(h.relation([50], 40), "higher")

    def test_no_revocation_from_absence(self):
        day = date(2026, 10, 1)
        key = ("1", "2", "3")
        rule = h.agenda.promos.c.Offer(day.replace(day=3), day.replace(day=7), b"one")
        group = key[:2], "B", rule.start
        pages = []
        for d in range(1, 7):
            prices = {} if d == 2 else {group: {key: 40}}
            pages.append(
                h.notice.Page(day.replace(day=d), {key: rule}, {key[:2]}, prices)
            )
        result = h.promo_audit(h.promotional(pages))
        self.assertEqual(result["last_prior"], {"absent": 1})
        self.assertEqual(result["current_at_enrollment"], {"absent": 1})
        self.assertEqual(result["first_due"], {"same": 1})
        self.assertEqual(result["decisions"]["match_after_absence"], 1)


class PriceRecovery(unittest.TestCase):
    def test_complete_ternary_paths(self):
        for readings in itertools.product((None, 80, 81), repeat=5):
            for later in (None, 78, 79, 80, 81):
                change, out, gap = h.path(79, readings, later, 80)
                self.assertEqual(
                    change,
                    {
                        None: "unknown",
                        78: "lower",
                        79: "same",
                        80: "higher",
                        81: "above",
                    }[later],
                )
                self.assertEqual(out.bit_count(), readings.count(81))
                self.assertEqual(gap.bit_count(), readings.count(None))
                rows = [["autumn", 20, "us", "in", change, out, gap, 1]]
                counts = h.season_audit(rows)["autumn"]["20"]["us"]
                checks = [readings[i] for i in (0, 1, 4)]
                total = checks.index(81) + 1 if 81 in checks else 3
                self.assertEqual(counts["reads_1_then_2_then_5"], total)
                self.assertEqual(
                    counts["reads_2_then_5"], 1 if readings[1] == 81 else 2
                )
                self.assertEqual(
                    counts["reads_1_then_5"], 1 if readings[0] == 81 else 2
                )
                if later in (78, 79, 80):
                    self.assertEqual(counts["all_combined"], 81 in checks)
                    self.assertEqual(
                        counts["all_lost"],
                        readings[0] == 81 and 81 not in (readings[1], readings[4]),
                    )
                    self.assertEqual(
                        counts["all_gained"],
                        readings[1] == 81 and 81 not in (readings[0], readings[4]),
                    )
                    self.assertEqual(counts["all_exit"], 81 in readings)
                    self.assertEqual(
                        counts["all_missing_no_exit"],
                        81 not in readings and None in readings,
                    )
                    self.assertEqual(
                        counts["all_either"], 81 in (readings[0], readings[4])
                    )
                    self.assertEqual(
                        counts["all_second_or_last"], 81 in (readings[1], readings[4])
                    )
                    self.assertEqual(counts["all_adaptive"], readings[4] == 81)

    def test_offline_grouped_totals(self):
        self.assertEqual(h.digest(h.OUT), h.PIN)
        data = h.verify(json.loads(h.OUT.read_bytes()))
        with closing(sqlite3.connect(":memory:")) as db:
            db.execute(
                "create table evidence (event,cut,place,pre,change,exit_mask,gap,n)"
            )
            db.executemany(
                "insert into evidence values(?,?,?,?,?,?,?,?)", data["prices"]
            )
            for event, cut, tail, repeat, early, late, both, cost in db.execute(
                """select event,cut,sum(n),
                sum(n*(change='same' and exit_mask>0)),
                sum(n*(change='same' and exit_mask%2=1)),
                sum(n*(change='same' and exit_mask>=16)),
                sum(n*(change='same' and (exit_mask%4>=2 or exit_mask>=16))),
                sum(n*(1+(exit_mask%4<2)))
                from evidence group by event,cut"""
            ):
                counts = data["market_summary"][event][str(cut)]["all"]
                fields = (
                    "tail",
                    "same_exit",
                    "same_first",
                    "same_last",
                    "same_second_or_last",
                    "reads_2_then_5",
                )
                self.assertEqual(
                    tuple(counts[s] for s in fields),
                    (tail, repeat, early, late, both, cost),
                )

    def test_proof_edits(self):
        data = json.loads(h.OUT.read_bytes())
        for section in ("notices", "prices"):
            doc = deepcopy(data)
            doc[section][0][-1] += 1
            with self.assertRaises(ValueError):
                h.verify(doc)
        with self.assertRaises(ValueError):
            h.season_audit([["autumn", 20, "us", "in", "same", 1, 1, 1]])
