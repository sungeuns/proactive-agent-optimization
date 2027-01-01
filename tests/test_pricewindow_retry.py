"""Single-day replay, current observations only, no local CSV required."""

import hashlib
import json
import unittest
from itertools import product

from optional import pricewindow_retry as r
from tools.sale_times import Invalid


class Retry(unittest.TestCase):
    def test_partial_rebound_and_no_forward_fill(self):
        previous = {1: 100, 2: 100, 3: 100, 4: 100}
        last = dict.fromkeys(previous, 80)
        drops, resent = r.select({1: 90, 2: 100, 3: 70}, last, previous)
        self.assertEqual(resent, {1: 90, 3: 70})
        self.assertEqual(drops, {3: 80})
        self.assertEqual(r.select({1: 90, 3: 85}, {1: 90, 3: 70}, drops), ({}, {}))

    def test_gap_without_retransmitting_stale_price(self):
        days = [{1: 100, 2: 100, 3: 100} for _ in range(30)]
        days[16] = {1: 100}
        days[17] = {1: 80, 2: 80, 3: 80}
        days[18] = {1: 90}
        days[19] = {1: 90, 2: 80, 3: 75}
        lists = r.signals(days)
        self.assertEqual(lists[17]["last"], days[17])
        self.assertEqual(lists[18]["retry"], {1: 90})
        self.assertEqual(lists[19]["retry"], {3: 75})
        self.assertEqual(lists[19]["prior2"], {2: 80, 3: 75})
        x = r.score(days, lists)["losses"]["17"]
        self.assertEqual((x["lost"], x["still"], x["gap"]), (3, 1, 2))
        self.assertEqual(
            (x["last_missing"], x["retry_missing"], x["w14_missing"]), (2, 1, 0)
        )

    def test_next_observation_not_every_low_day(self):
        days = [{1: 100} for _ in range(30)]
        days[17] = {1: 80}
        days[18] = {}
        days[19] = {}
        days[20] = {1: 90}
        days[21] = {1: 90}
        lists = r.signals(days)
        self.assertEqual(lists[20]["prior2"], {1: 90})
        self.assertEqual(lists[21]["prior2"], {})
        self.assertEqual(lists[21]["w14"], {1: 90})

    def test_every_first_loss_across_short_price_paths(self):
        paths = list(product((None, 80, 90, 100, 110), repeat=4))
        days = [dict.fromkeys(range(len(paths)), 100) for _ in range(30)]
        for t in range(4):
            days[17 + t] = {
                i: seq[t] for i, seq in enumerate(paths) if seq[t] is not None
            }
        stats = r.score(days, r.signals(days))
        self.assertTrue(
            all(row["date_mismatches"] == 0 for row in stats["losses"].values())
        )

    def test_offline(self):
        raw = r.OUT.read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(), r.PIN)
        saved = r.verify(json.loads(raw))
        saved["total"]["bodies"]["codes"]["retry"] += 1
        with self.assertRaises(Invalid):
            r.verify(saved)
