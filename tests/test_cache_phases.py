"""Reconstruct the two refresh layers without the optional historical archive."""

import json
import unittest
from bisect import bisect_left

from optional import cache_phases as lab


def replay(c):
    """Drive the agent and seller one poll at a time, even through cache hits."""
    fetched = source = None
    upstream = c.offset - c.seller_ttl
    samples = []
    for poll in range(0, 7200, c.poll):
        if c.mode != "demand":
            while upstream + c.seller_ttl <= poll:
                upstream += c.seller_ttl
        if fetched is None or poll - fetched >= c.agent_ttl:
            fetched = poll
            if c.mode != "demand":
                source = upstream
            elif source is None or poll - source >= c.seller_ttl:
                source = poll
        samples.append(source)
    return samples


class Phases(unittest.TestCase):
    def test_period_arithmetic_against_iterated_caches(self):
        for config in lab.policies():
            samples = replay(config)
            for start in range(0, 3600, 17):
                index = bisect_left(samples, start)
                self.assertEqual(
                    config.detection(start),
                    (index * config.poll - start, samples[index] - start),
                )
                first = (start + config.poll - 1) // config.poll
                self.assertEqual(config.sampled_at(first * config.poll), samples[first])

    def test_sale_end_is_exclusive(self):
        demand = lab.summarize(lab.Clocks(60, 0, 0))
        self.assertEqual(demand["sales"]["60"]["timely"]["15"], 2700)
        self.assertEqual(demand["sales"]["120"]["timely"]["15"], 3600)
        self.assertEqual(demand["withdrawal_first_poll_stale"], 0)
        self.assertEqual(demand["change_lag_s"]["max"], 59)
        self.assertEqual(lab.Clocks(60, 600, 900).origin, 1200)
        self.assertEqual(lab.Clocks(300, 60, 0).http, 300)
        for bad in [(0, 0, 0), (1, -1, 60), (30, 0, 0, "after"), (60, 60, 60, "x")]:
            with self.assertRaises(ValueError):
                lab.Clocks(*bad)

    def test_after_the_poll_is_different_from_on_the_poll(self):
        c = lab.Clocks(60, 600, 600, "after")
        # Origin sees the short sale at t=1. Client learns of it only at t=600.
        self.assertEqual(c.detection(0), (600, 1))
        self.assertEqual(c.sampled_at(0), -599)
        delayed = lab.summarize(c)
        self.assertEqual(delayed["withdrawal_first_poll_stale"], 3600)
        self.assertEqual(delayed["sales"]["120"]["already_withdrawn"], 720)
        self.assertEqual(delayed["sales"]["120"]["timely"]["2"], 0)
        aligned = lab.summarize(lab.Clocks(60, 600, 600, "aligned"))
        self.assertEqual(aligned["sales"]["120"]["timely"]["15"], 630)
        self.assertEqual(aligned["monitor_per_hour"], delayed["monitor_per_hour"])

    def test_frozen_report_and_invariants(self):
        stored = json.loads(lab.REPORT.read_bytes())
        transfer = stored.pop("transfer")
        self.assertEqual(stored, lab.synthetic())
        self.assertEqual(len(stored["rows"]), 120)
        for row in stored["rows"]:
            lower = 0
            counts = row["monitor_per_hour"]
            self.assertEqual(counts["polls"] * row["poll"], 3600)
            self.assertLessEqual(counts["http_gets"], counts["polls"])
            for length in lab.DURATIONS:
                entry = row["sales"][str(length)]
                valid = entry["confirmations"] - entry["already_withdrawn"]
                for delay in ("2", "15"):
                    self.assertEqual(
                        entry["expired_in_transit"][delay] + entry["timely"][delay],
                        valid,
                    )
                self.assertTrue(
                    lower
                    <= entry["timely"]["15"]
                    <= entry["timely"]["2"]
                    <= valid
                    <= 3600
                )
                lower = entry["timely"]["15"]
            self.assertEqual(lower, 3600)
        station = json.loads((lab.RESULTS / "station-history.json").read_bytes())
        self.assertEqual(transfer["archive_sha256"], station["archive_sha256"])
        for field in ("eligible", "watches"):
            self.assertEqual(transfer[field], station["heldout"][field])
        self.assertEqual(len(transfer["rows"]), 40)
        for row in transfer["rows"]:
            self.assertTrue(
                0 <= row["within_900s"] <= row["same_quote"] <= transfer["eligible"]
            )

    def test_conditional_body_and_call_costs(self):
        hour = lab.validators(60)
        self.assertEqual(hour["http_gets_both"], 60 * 3600)
        self.assertEqual(hour["conditional_304"], 58 * 3600)
        self.assertEqual(hour["conditional_body_bytes"], 2 * 3600 * len(lab.BODY))
        slow = lab.validators(300)
        self.assertEqual(slow["phases_with_sale_sampled"], 1440)
        self.assertEqual(slow["conditional_body_bytes"], 2 * 1440 * len(lab.BODY))
