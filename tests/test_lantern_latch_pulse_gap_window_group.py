import unittest
from itertools import product

from optional import lantern_latch_pulse_gap_window_group as group


def trial(edits, anchors=(100,) * 5):
    rows = {scope: group.blank() for scope in group.SCOPES}
    group.week(rows, edits, anchors)
    return [group.summarize(row) for row in rows.values()]


class GroupJournal(unittest.TestCase):
    def test_distinct_caps_one_shared_release(self):
        all_items, sparse = trial([(1, 0, 100, 80)])
        self.assertEqual((all_items["target"], all_items["strict"]), (3, 3))
        self.assertEqual((all_items["sent"], all_items["deliveries"]), (1, 5))
        self.assertEqual(all_items["useful_deliveries"], 3)
        self.assertEqual(all_items["watched_deliveries"], 5)
        self.assertEqual(sparse["watched_deliveries"], 1)
        self.assertEqual(sparse["useful_deliveries"], 1)
        self.assertEqual(sparse["target"], 1)
        self.assertEqual(sparse["costs"], all_items["costs"])
        self.assertEqual(all_items["costs"]["full"], 12)
        self.assertEqual(all_items["costs"]["hourly_delivered"], 6 * 169)

    def test_exact_concurrency_and_charge_even_on_failure(self):
        # Price floor changed again in the four seconds before publication.
        full, sparse = trial([(1, 0, 100, 77), (2703, 0, 77, 100)])
        self.assertEqual(full["rechecks"], 5)
        self.assertEqual(full["shared_rechecks"], 1)
        self.assertEqual(full["strict"], 0)
        self.assertEqual(full["costs"]["shared"], 3)
        self.assertEqual(full["costs"]["full"], 18)
        self.assertEqual(sparse["shared_rechecks"], 1)
        self.assertEqual(sparse["rechecks"], 1)
        # Shared work is still charged once per separate store.
        r = {scope: group.blank() for scope in group.SCOPES}
        for _ in range(2):
            group.week(r, [(1, 0, 100, 77), (2703, 0, 77, 100)], [100])
        self.assertEqual(r["all"]["shared_rechecks"], 2)

    def test_publications_reach_uninterested_devices(self):
        full, sparse = trial(
            [(1, 0, 100, 77), (5, 0, 77, 95), (group.WEEK - 5, 0, 95, 77)], (100,)
        )
        for row in (full, sparse):
            self.assertEqual(row["deliveries"], 10)
            self.assertEqual(row["useful_deliveries"], 0)
            self.assertEqual(row["requests"], 5)
        self.assertEqual(sparse["watched_deliveries"], 2)
        self.assertEqual(full["watched_deliveries"], 10)
        self.assertEqual(sparse["agents"]["22"]["watched"], 0)

    def test_independent_single_agent_replay_for_all_thresholds(self):
        edits = [
            (2, 0, 97, 82),
            (3, 1, 91, 78),
            (5, 0, 82, 94),
            (9, 0, 94, 77),
            (2000, 2, 99, 80),
            (2704, 2, 80, 79),
            (8030, 0, 77, 110),
            (10000, 0, 110, 78),
        ]
        full, _ = trial(edits, (100,) * 3)
        for level in group.LIMITS:
            caps = [100 - level] * 3
            paths, spans, reads, _ = group.grid.inputs(edits, [(78, 82)] * 3, caps)
            public = group.p.core.publish(edits, [(78, 82)] * 3)
            packets = group.prior.batches(public, paths, spans, caps, 45)
            for key, field in (("hourly", "strict"), ("three", "three_strict")):
                target = group.p.core.grade(
                    [(s, e) for _, s, e in spans], group.p.core.fit.GRIDS[key]
                )[0]
                result = group.p.simulate(paths, spans, target, packets, 500, False)
                r = full["agents"][str(level)]
                self.assertEqual(r[field], result["strict"])
                for k in ("requests", "local", "fresh", "timely", "skipped"):
                    self.assertEqual(r[k], result[k])
            self.assertEqual(len(reads["hourly"]), full["agents"][str(level)]["target"])

    def test_ceiling_uses_actual_publications_and_mandatory_close(self):
        full, _ = trial([(1, 0, 100, 77)])
        self.assertEqual(full["ceiling"], {"hourly": 84, "three": 28})
        self.assertFalse(full["gates"]["full"]["hourly_100x"])
        self.assertTrue(full["gates"]["shared"]["three_10x"])
        quiet, _ = trial([])
        self.assertFalse(quiet["gates"]["full"]["hourly_10x"])

    def test_annual_results_do_not_hide_sparse_failure(self):
        doc = group.read()
        misses = []
        for scope, year in product(group.SCOPES, group.YEARS):
            r = group.totals(doc, selected=(year,), scope=scope)
            self.assertTrue(r["gates"]["shared"]["hourly_10x"])
            self.assertTrue(r["gates"]["full"]["hourly_10x"])
            for cap, a in r["agents"].items():
                if not a["hourly_95"]:
                    misses.append((scope, year, cap, a["strict"], a["target"]))
        self.assertEqual(misses, [("sparse", "2018", "22", 5, 6)])
        rows = [group.totals(doc, selected=group.YEARS, scope=s) for s in group.SCOPES]
        self.assertEqual([r["deliveries"] for r in rows], [101200, 101200])
        self.assertEqual([r["useful_deliveries"] for r in rows], [82214, 22286])
        self.assertEqual([r["watched_deliveries"] for r in rows], [101200, 28488])

    def test_pinned_accounting_and_independent_cutoffs(self):
        doc = group.read()
        for years, scope in product((group.MAIN, group.EXTRA), group.SCOPES):
            r = group.totals(doc, selected=years, scope=scope)
            self.assertEqual(r["deliveries"], 5 * r["sent"])
            self.assertEqual(
                r["watched"], r["item_weeks"] * (5 if scope == "all" else 1)
            )
            self.assertEqual(
                r["costs"]["full"],
                r["costs"]["shared"] + r["deliveries"] + r["requests"],
            )
            self.assertLessEqual(r["shared_rechecks"], r["rechecks"])
            for base in ("hourly", "three"):
                for mode, suffix in group.COMPARISONS.items():
                    c = r["costs"]
                    for scale in (10, 100):
                        expected = (
                            r[base + "_95"] and c[mode] * scale <= c[base + suffix]
                        )
                        self.assertEqual(r["gates"][mode][f"{base}_{scale}x"], expected)
            if scope == "all":
                self.assertEqual(
                    r["agents"]["20"]["target"], 22398 if years == group.MAIN else 2684
                )
