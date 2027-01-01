import unittest
import zlib
from copy import deepcopy
from types import SimpleNamespace

from optional import catch_renew_compact_history as study
from optional import catch_renew_compact_history_replay as replay
from optional.catch_renew_watchlist_history_change import Drop


class Replay(unittest.TestCase):
    def test_rank_boundaries_and_earliest_busy_tie(self):
        t = replay.WEEK
        initial = SimpleNamespace(
            end=t + 7200,
            rows=[Drop(t, 71, 7, 0, t + 600, t), Drop(t + 2, 23, 100, 0, t + 5, t + 2)],
            launch={71: (999, 8), 23: (1000, 7)},
        )
        jobs, (job, a, b) = replay.stores(initial, {71: [t, t + 3600], 23: [t + 2]})
        self.assertEqual((a, b), (t, t + 3600))
        self.assertEqual(job, jobs[0])
        self.assertEqual(jobs[0][-1], [(t, 1, 1000), (t + 600, 0, 1000)])
        self.assertEqual(jobs[1][-1], [(t + 2, 1, 1), (t + 5, 0, 1)])
        self.assertNotEqual(replay.fake(1000, t).live, 7)

    def test_expire_before_replacing_and_no_cross_frame_phantoms(self):
        row = replay.history(
            (0, 12, [3, 4, 5, 8, 10], [(3, 1, 1), (5, 0, 1), (5, 1, 1), (8, 0, 1)])
        )
        self.assertEqual(row["histogram"], {0: 3, 1: 3})
        self.assertEqual(row["edits"], {0: 2, 1: 3})
        self.assertEqual(row["observations"]["insertsOrChanges"], 2)
        self.assertEqual(row["observations"]["removals"], 1)
        self.assertEqual(row["observations"]["sameNonempty"], 1)

    def test_rejoining_forces_full_state(self):
        t = replay.EPOCH
        item = replay.fake(10, 0)
        pages = [
            replay.api.Page(t + i, {10: item}, None, False) for i in (0, 599, 600, 3600)
        ]
        row = replay.measure(pages, t, 0)
        self.assertEqual(row["sessions"], {"steady": 1, "hourly": 2, "tenMinutes": 3})
        d = replay.codec.Decoder()
        for i, page in enumerate(pages, 1):
            packet = (
                replay.codec.full(i, page)
                if i != 2
                else replay.codec.delta(i, page, i - 1, pages[0])
            )
            self.assertEqual(d.packet(packet), page)
        self.assertGreater(
            row["raw_tenMinutes"]["compact"], row["raw_hourly"]["compact"]
        )
        self.assertGreater(row["raw_hourly"]["compact"], row["raw_steady"]["compact"])
        self.assertEqual(
            row["raw_tenMinutes"]["previous"], row["raw_steady"]["previous"]
        )

    def test_gzip_flush_is_readable_at_each_frame(self):
        pages = list(study.stress_pages(3, 1, 12))
        observed = replay.measure(pages, replay.EPOCH, 0)
        enc = replay.gzipper()
        dec = zlib.decompressobj(wbits=31)
        total = 0
        for page in pages:
            blob = replay.hub.encode(page)
            chunk = enc.compress(blob) + enc.flush(zlib.Z_SYNC_FLUSH)
            self.assertEqual(dec.decompress(chunk), blob)
            total += len(chunk)
        tail = enc.flush()
        self.assertFalse(dec.decompress(tail))
        self.assertTrue(dec.eof)
        self.assertEqual(total + len(tail), observed["gzip_steady"]["previous"])

    def test_no_gain_from_changes_when_everything_changes(self):
        for count in (1, 10):
            row = replay.measure(study.stress_pages(count, count, 12), replay.EPOCH, 0)
            self.assertEqual(row["raw_steady"]["array"], row["raw_steady"]["compact"])
            self.assertEqual(row["observations"]["delta"], 0)

    def test_total_includes_origin_and_heartbeat(self):
        row = replay.measure(study.stress_pages(5, 1, 4), replay.EPOCH, 12)
        once = study.bill(row, 1, "steady")
        twice = study.bill(row, 2, "steady")
        self.assertEqual(once["perClientOther"], 500 + 12 * 13)
        for lane in replay.LANES:
            self.assertEqual(
                twice["totalBytes"][lane],
                2 * once["totalBytes"][lane] - once["sharedOriginBytes"],
            )

    def test_percentiles_order_numeric_keys(self):
        self.assertEqual(study.percentile({"1": 1, "5": 4, "10": 5}, 50), 5)
        self.assertEqual(study.percentile({"1": 1, "5": 4, "10": 5}, 51), 10)
        with self.assertRaises(ValueError):
            study.percentile({}, 99)

    def test_frozen_history_and_prior_consistency(self):
        results = study.check()
        peak = results["markets"]["cosmetics"]["peak"]
        self.assertEqual(peak["observations"]["rows"], 13574)
        self.assertEqual(peak["observations"]["frames"], 168)
        self.assertEqual(peak["observations"]["delta"], 161)
        quiet = results["markets"]["electronics"]["load"]
        self.assertEqual(quiet["observations"]["delta"], 0)
        self.assertEqual(quiet["raw_steady"]["compact"], quiet["raw_steady"]["array"])
        bad = deepcopy(peak)
        bad["histogram"]["0"] = 1000
        with self.assertRaises(ValueError):
            study.verify(bad, study.base.check()["markets"]["cosmetics"]["peak"])

    def test_total_bytes_threshold_does_not_transfer_from_peak_to_period(self):
        rows = study.check()["markets"]["cosmetics"]
        self.assertEqual(study.first_clients(rows["peak"], "steady", 10), 13)
        self.assertEqual(study.first_clients(rows["peak"], "tenMinutes", 10), 21)
        self.assertIsNone(study.first_clients(rows["load"], "steady", 10))
        self.assertEqual(study.first_clients(rows["load"], "steady", 2), 9)
        self.assertIsNone(study.first_clients(rows["load"], "hourly", 2))
