"""Recoverability after quiet and interrupted public-price windows."""

import gzip
import unittest
from copy import deepcopy
from itertools import product
from xml.etree import ElementTree as ET

from optional import catch_renew_resume_data as d


class Replay(unittest.TestCase):
    def test_full_sequence_against_summaries(self):
        # Independent threshold oracle, including gaps at either boundary.
        for tail in product((0, 95, 100, 105), repeat=3):
            seq = (100, *tail)
            observed = d.observe([list(enumerate(seq))], 3)
            for rate in (95, 100):
                eligible = 0 < seq[-1] <= rate
                target = eligible and max(seq) > rate
                start = max((j for j, v in enumerate(seq) if not v), default=0)
                continuous = eligible and max(seq[start:]) > rate
                self.assertEqual(observed[f"target{rate}"], int(target))
                self.assertEqual(observed[f"continuous{rate}"], int(continuous))
                self.assertEqual(
                    observed[f"direct{rate}"], int(eligible and rate < 100)
                )
                self.assertEqual(
                    observed[f"same{rate}"], int(target and seq[-1] == seq[0])
                )

    def test_later_record_cannot_change_panel(self):
        paths = {k: (12, [(0, 100), (1, 90)]) for k in range(67)}
        paths[66] = (14, [(0, 88), (1, 999)])
        paths[61] = (0, [(0, 300)])
        paths[62] = (14, [(0, 0)])
        choices = d.choose(paths)
        self.assertEqual(len(choices), 64)
        self.assertEqual(choices[0][0][1], 88)
        self.assertNotIn(paths[61][1], choices)
        self.assertNotIn(paths[62][1], choices)
        self.assertEqual(d.choose({i: paths[i] for i in range(64)}), [])
        self.assertEqual(d.observe(choices, 0)["historyRows"], 0)

    def test_reentry_at_old_price(self):
        c = d.observe([[(0, 105), (10, 110), (20, 105)]], 20)
        self.assertEqual((c["historyRows"], c["finalRows"], c["peakRows"]), (2, 0, 1))
        self.assertEqual((c["target100"], c["same100"], c["continuous100"]), (1, 1, 1))

    def test_interrupted_high(self):
        c = d.observe([[(0, 100), (10, 110), (20, 0), (21, 95)]], 21)
        self.assertEqual((c["target100"], c["continuous100"]), (1, 0))
        self.assertEqual((c["target95"], c["continuous95"]), (1, 0))
        self.assertEqual(
            c["bothGzip"],
            len(gzip.compress(b"[[0,95,110,95]]", compresslevel=6, mtime=0)),
        )
        self.assertEqual(c["bothCost"] - c["bothGzip"], 192)

    def test_interruption_then_high(self):
        c = d.observe([[(0, 100), (10, 0), (20, 101), (21, 100)]], 21)
        self.assertEqual((c["complete100"], c["continuous100"]), (0, 1))

    def test_empty_delta(self):
        c = d.observe([[(0, 100), (1, 100)]] * 64, 1)
        d.validate(c)
        self.assertEqual(c["finalJson"], 2)
        self.assertEqual(c["noChanges"], 1)

    def test_bad_time(self):
        with self.assertRaises(ValueError):
            d.observe([[(0, 100), (1, 90), (1, 80)]], 3)

    def test_conflict_is_local(self):
        station = ET.fromstring("""<pdv>
        <prix id="1" nom="Gazole" valeur="1.021" maj="2025-01-01T00:00:00"/>
        <prix id="1" nom="Gazole" valeur="1.080" maj="2025-01-01T00:01:00"/>
        <prix id="1" nom="Gazole" valeur="1.081" maj="2025-01-01T00:01:00"/>
        <prix id="1" nom="Gazole" valeur="1.020" maj="2025-01-01T00:02:00"/>
        </pdv>""")
        updates, times, prices = d.series(station, d.Counter())
        self.assertEqual(prices, [1021, 0, 1020])
        self.assertEqual(updates, [times[0], times[2]])

    def test_fuel_anchor(self):
        tr = ([0, 1, 22 * d.DAY], [0, 22 * d.DAY], [90, 110])
        self.assertIsNone(d.fuel_panel(tr, 20 * d.DAY))
        self.assertEqual(
            d.fuel_panel(tr, 10 * d.DAY), (2, [(0, 90), (12 * d.DAY, 110)])
        )
        self.assertEqual(d.fuel_panel(tr, 6 * d.DAY), (2, [(0, 90)]))

    def test_saved(self):
        doc = d.read()
        ruined = deepcopy(doc)
        ruined["domains"]["fuel"]["combined"]["24"]["target100"] += 1
        with self.assertRaises(ValueError):
            d.verify(ruined)
        ruined = deepcopy(doc)
        ruined["sources"]["panel"] = 128
        with self.assertRaises(ValueError):
            d.verify(ruined)
