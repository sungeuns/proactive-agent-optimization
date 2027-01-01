"""Short independent clocks, exhaustive small histories and saved aggregate checks."""

import itertools
import json
import unittest
from xml.etree import ElementTree

from optional import bell_history as b


def fixture(*prices, step=1800):
    times = tuple(step * i for i in range(len(prices) + 1))
    amounts = (110, *prices)
    pulses = tuple(
        b.Signal(times[i], p, p != amounts[i - 1], 99) for i, p in enumerate(prices, 1)
    )
    changed = [0] + [i for i, s in enumerate(pulses, 1) if s.changed]
    return b.Window(
        tuple(times[i] for i in changed), tuple(amounts[i] for i in changed), pulses
    )


def score(w, method="total", fault="instant", tape=None):
    if tape is None:
        tape = b.delivered(w, fault)
    result = b.replay(w, 100, b.episodes(w, 100), tape, method)
    return dict(zip(b.KEYS, result, strict=True))


class BellHistoryTests(unittest.TestCase):
    def test_all_short_instant_traces_with_downtime(self):
        for prices in itertools.product((0, 90, 100, 110), repeat=5):
            w = fixture(*prices, step=30)
            # Remove outages, then count distinct runs at or under the cap.
            runs = [k for k, _ in itertools.groupby(p <= 100 for p in prices if p)]
            n = runs.count(True)
            for method in ("total", "refresh"):
                row = score(w, method)
                self.assertEqual(row["alerts"], min(2, n))
                self.assertEqual(row["first"], int(n > 0))
                self.assertEqual(row["both"], int(n >= 2))
                self.assertLessEqual(row["carts"], 4)
                self.assertEqual(row["same"] + row["failed"], 0)

    def test_registration_recent_and_boundary(self):
        self.assertIsNone(b.build([-7 * b.DAY - 1], [-7 * b.DAY - 1], [110], 0, "a"))
        self.assertIsNone(b.build([0], [0], [0], 0, "a"))
        w = b.build(
            [-7 * b.DAY, 31, 34, b.END], [-7 * b.DAY, 34, b.END], [110, 90, 100], 0, "a"
        )
        self.assertEqual(w.times, (0, 34))
        self.assertEqual(
            [(s.time, s.changed) for s in w.pulses], [(31, False), (34, True)]
        )

    def test_overlapping_outages_close_and_mask_until_reopen(self):
        root = ElementTree.fromstring("""<pdv id="a">
        <prix id="1" maj="2025-02-03 00:00:00" valeur="1.1"/>
        <prix id="1" maj="2025-02-03 00:00:00" valeur="1.1"/>
        <prix id="1" maj="2025-02-03 03:00:00" valeur="0.95"/>
        <fermeture debut="2025-02-03 01:00:00" fin="2025-02-03 04:00:00"/>
        <rupture id="1" debut="2025-02-03 02:00:00" fin="2025-02-03 05:00:00"/>
        </pdv>""")
        status, rows = b.windows(root, "1")
        self.assertEqual(status, "included")
        self.assertEqual(rows[0].times, (0, 3600, 18000))
        self.assertEqual(rows[0].amounts, (1100, 0, 950))
        self.assertEqual(rows[0].pulses[1].amount, 0)
        self.assertEqual(b.windows(root, "5"), ("absent", []))
        root[1].set("valeur", "1.2")
        self.assertEqual(b.windows(root, "1"), ("conflict", []))

    def test_reposts_and_real_changes_can_exhaust_different_controls(self):
        w = fixture(110, 90, 101, 100)
        self.assertEqual(score(w, "every")["same"], 1)
        self.assertEqual(score(w, "every")["both"], 0)
        self.assertEqual(score(w, "material")["both"], 1)
        w = fixture(109, 90, 101, 100)
        self.assertEqual(score(w, "material")["both"], 0)
        self.assertEqual(score(w)["both"], 1)
        w = fixture(110, 110, 110, 90, 101, 100)
        self.assertEqual(score(w, "every")["early"], 1)
        self.assertEqual(score(w, "free")["both"], 1)
        self.assertEqual(score(w, "free")["carts"], 7)

    def test_no_new_alert_after_lost_exit_or_outage(self):
        w = fixture(90, 110, 90)
        w = w._replace(pulses=(w.pulses[0], w.pulses[1]._replace(draw=9), w.pulses[2]))
        self.assertEqual(score(w, fault="loss10")["alerts"], 1)
        self.assertEqual(score(w, fault="clean")["alerts"], 2)
        self.assertEqual(score(fixture(90, 0, 100, 90))["alerts"], 1)
        self.assertEqual(score(fixture(90, 0, 101, 90))["alerts"], 2)
        self.assertEqual(score(w, fault="week")["carts"], 1)

    def test_earliest_pair_and_later_success_distinguished(self):
        w = fixture(90, 110, 90, 110, 90)
        row = score(w, tape=b.delivered(w, "instant")[1:])
        self.assertEqual((row["first"], row["both"], row["two"]), (0, 0, 1))

    def test_stability_and_deadline_are_strict(self):
        w = fixture(90, 110, step=15)
        self.assertEqual(score(w)["failed"], 1)
        self.assertEqual(score(w)["alerts"], 0)
        self.assertEqual(score(fixture(90, step=b.END - 15))["failed"], 1)
        self.assertEqual(score(fixture(90, step=b.END - 16))["alerts"], 1)
        self.assertEqual(
            score(fixture(90, step=b.END - 600), fault="clean")["carts"], 1
        )
        for lag, expected in ((884, 1), (885, 0)):
            w = fixture(90)
            self.assertEqual(
                score(w, tape=[(1800 + lag, 1800, 90, True)])["quick"], expected
            )

    def test_failed_confirmation_does_not_advance_private_state(self):
        w = fixture(90, 95, 95, step=10)
        self.assertEqual(score(w, "edge")["first"], 0)
        self.assertEqual(score(w)["first"], 1)
        self.assertEqual(score(w)["failed"], 1)

    def test_stale_versions_and_current_read_costs(self):
        w = fixture(90, 110, 90)
        tape = [(4000, 3600, 110, True), (6000, 1800, 90, True)]
        self.assertEqual(score(w, "adaptive", tape=tape)["reads"], 0)
        self.assertEqual(score(w, "refresh", tape=tape)["reads"], 2)
        self.assertEqual(score(w, "refresh", tape=tape)["first"], 0)
        self.assertEqual(score(w, "refresh", tape=tape)["alerts"], 1)
        delayed = [(5400, 1800, 90, True), (9100, 3600, 110, True)]
        self.assertEqual(score(w, "adaptive", tape=delayed)["reads"], 1)

    def test_fixed_training_tie_and_independence(self):
        self.assertEqual(b.train([fixture(110)], 10)["hours"], 6)
        w = fixture(90, 110, 90, step=12 * 3600)
        self.assertEqual(b.train([w], 10)["hours"], 12)
        self.assertEqual(score(w, "fixed", tape=b.fixed(12))["both"], 1)
        self.assertEqual(len(b.fixed(168)), 3)

    def test_pinned_aggregates_and_pair_mutation(self):
        data = json.loads(b.OUT.read_bytes())
        b.verify(data)
        p = data["panels"]["diesel20"]
        counts, rows, pairs = b.aggregate(p, "clean")
        self.assertEqual(
            (counts["watches"], counts["first"], counts["both"]), (11512, 9389, 996)
        )
        self.assertEqual(
            [rows[k]["both"] for k in ("every", "material", "total", "fixed")],
            [199, 297, 968, 216],
        )
        self.assertEqual(pairs["material"]["both_add"], 671)
        self.assertEqual(rows["total"]["carts"], 23939)
        self.assertLess(
            b.aggregate(p, "three_days")[1]["total"]["both"], rows["fixed"]["both"]
        )
        self.assertLess(
            b.aggregate(p, "loss90")[1]["total"]["both"], rows["weekly"]["both"]
        )
        test = p["evaluation"]["may"]["faults"]["clean"]
        test["pairs"]["material"][2] += 1
        with self.assertRaises(ValueError):
            b.verify(data)
        test["pairs"]["material"][2] -= 1
        test["methods"]["total"][b.KEYS.index("carts")] = 100000
        with self.assertRaises(ValueError):
            b.verify(data)
