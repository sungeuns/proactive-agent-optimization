"""Local candidate extraction, evidence validation and privacy-band checks."""

import json
import random
import sqlite3
import unittest
from contextlib import closing
from unittest.mock import patch

from optional import lantern_circle_scale as scale


class CircleScale(unittest.TestCase):
    def setUp(self):
        self.doc = json.loads(scale.REPORT.read_bytes())

    def test_offline_regeneration(self):
        with patch.object(scale.sqlite3, "connect", side_effect=AssertionError):
            scale.verify(self.doc)
        for group in self.doc["groups"].values():
            for counts in group["counts"].values():
                self.assertLessEqual(counts["returned"], counts["band_returns"])
                self.assertLessEqual(counts["band_returns"], counts["touched"])
            self.assertEqual(group["counts"]["top_none"]["returned"], 0)
            self.assertGreater(group["counts"]["top_none"]["band_returns"], 0)
            self.assertEqual(
                group["counts"]["top_all"]["returned"],
                group["counts"]["top_all"]["touched"],
            )

    def test_reject_modified_trial_and_miscomputed_median(self):
        self.doc["groups"]["sample"]["trials"]["sku"][0]["load_ns"] += 1
        with self.assertRaises(ValueError):
            scale.verify(self.doc)
        broken = self.doc["groups"]["concentrated"]["median"]
        broken["band"]["batch_ns"]["top_middle"] += 1
        replay = scale.replay(self.doc["counts"], self.doc["groups"])
        self.assertNotEqual(replay["concentrated"]["median"], broken)

    def check_hosts(self, rows, batches):
        for mode in scale.MODES:
            with self.subTest(mode=mode), closing(sqlite3.connect(":memory:")) as db:
                host = scale.Host(db, rows, mode)
                for events in batches:
                    _, rough, expected = scale.truth(rows, events)
                    answer = host.route(events)
                    self.assertEqual(sorted(answer), expected)
                    if mode == "band" and events:
                        self.assertEqual(len(db.execute(host.query).fetchall()), rough)

    def test_both_edges_and_repeated_prices(self):
        rows = [
            (i, 7, cap)
            for i, cap in enumerate(
                (8999, 9000, 9001, 9499, 9500, 9501, 9599, 9600, 9601, 9999, 10000)
            )
        ]
        rows.extend([(22, 7, 9500), (23, 8, 9500)])
        events = [(7, 9501, 9500)]
        self.assertEqual(scale.truth(rows, events)[-1], [4, 22])
        self.check_hosts(
            rows,
            [
                events,
                [],
                events,
                [(7, 9500, 9500)],
                [(8, 9500, 9501)],
                [(5, 10000, 1)],
                [(7, 9601, 9600), (8, 9501, 9500)],
                [(7, 9500, 9000)],
            ],
        )

    def test_tied_caps_and_mixed_recipient_sets(self):
        rng = random.Random(160)
        rows = [(i, rng.randrange(9), rng.randrange(9000, 10001)) for i in range(1700)]
        batches = [
            [
                (sku, rng.randrange(8990, 10010), rng.randrange(8990, 10010))
                for sku in rng.sample(range(11), rng.randrange(1, 11))
            ]
            for _ in range(40)
        ]
        self.check_hosts(rows, batches)

    def test_trial_in_fresh_file(self):
        rows = [(42, 42, 100)]
        changes = {"single": [(42, 110, 100)]}
        expected, stats = scale.expected(rows, changes)
        for mode in scale.MODES:
            item = scale.trial(rows, changes, expected, stats, mode, ["single"])
            self.assertGreater(item["db_bytes"], 0)
            self.assertGreater(item["batch_ns"]["single"], 0)
