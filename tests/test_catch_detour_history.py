"""Differential checks for the bounded secondary retail endpoint."""

import json
import unittest
from itertools import product

from optional import catch_detour_history as study


class DetourHistory(unittest.TestCase):
    def check_clock(self, times):
        rows = tuple(zip(times, (100, 130, 0, 100), strict=True))
        html, compact = study.encode(rows)
        self.assertEqual(study.decode(html, True), rows)
        self.assertEqual(study.decode(compact, False), rows)
        _, (a, b, c, d) = study.paired(rows, 4)
        self.assertEqual((a, b), (len(html), len(compact)))
        for body, size, media in (
            (html, c, "text/html"),
            (compact, d, "application/json"),
        ):
            raw = study.http(body, media, 4)
            self.assertEqual(len(raw), size)
            request, header, sent = raw.split(b"\r\n\r\n")
            self.assertEqual(sent, body)
            self.assertIn(f"Content-Length: {len(body)}".encode(), header)
            self.assertTrue(request.startswith(b"GET /diesel10/04 HTTP/1.1\r\n"))

    def test_wire_round_trip(self):
        t = study.start_time("05-05")
        self.check_clock([t - 1, t, t + 1, t + 2])
        self.check_clock([-1, 0, 1, 86399])
        html, compact = study.encode(((t, 130), (t + 1, 100)))
        for h, data in (
            (True, html.replace(b"130", b"")),
            (True, html + html),
            (False, compact.replace(b"130", b"true")),
            (False, compact.replace(b"130", b"-1")),
            (False, json.dumps(json.loads(compact)[::-1])),
            (False, b"[]"),
        ):
            with self.assertRaises(ValueError):
                study.decode(data, h)

    def test_exhaustive_evidence(self):
        # Construct true live entries forwards, independently of the receiver's
        # backward scan. Invalidations and equal-to-limit prices are included.
        for seq in product((0, 90, 100, 120), repeat=6):
            rows = tuple(enumerate(seq))
            labels = study.episodes(rows, 100)
            for end in range(1, 6):
                active = [
                    j
                    for j in range(1, end + 1)
                    if seq[j - 1] > 100 and all(0 < p <= 100 for p in seq[j : end + 1])
                ]
                self.assertEqual(labels[end], active[0] if active else None)
                for prev in range(end):
                    latest = study.review(
                        prev, seq[prev], 100, rows[end : end + 1], True
                    )
                    self.assertEqual(latest, seq[prev] > 100 and 0 < seq[end] <= 100)
                    for k in (2, 4, 8):
                        first = max(0, end - k + 1)
                        verified = any(j > prev and j > first for j in active)
                        self.assertEqual(
                            study.review(
                                prev, seq[prev], 100, rows[first : end + 1], False
                            ),
                            verified,
                        )

    def test_registration_uses_only_the_prefix(self):
        w = study.WEEK
        self.assertIsNone(study.window(([0], [0], [100]), w + 1))
        self.assertIsNone(study.window(([0], [-1, 0], [110, None]), 0))
        self.assertIsNone(study.window(([1], [1], [99]), 0))
        self.assertEqual(study.window(([0], [0], [100]), w), ((0, 100),))
        times = [-3, -1, 1, 4 * w - 1, 4 * w, 4 * w + 1]
        self.assertEqual(
            study.window((times, times, [120, 100, None, 95, 110, 130]), 0),
            ((-1, 100), (1, 0), (4 * w - 1, 95)),
        )

    def example(self, rows):
        doc = study.blank()
        study.score(tuple(rows), 0, doc)
        study.validate(doc)
        return doc["outages"]["6"]

    def test_same_endpoints_and_middle_read(self):
        h = study.HOUR
        doc = self.example([(0, 99), (6 * h + 1, 120), (12 * h, 99)])
        self.assertEqual(doc["during"]["equal"], 1)
        one = doc["return"]["equal"]
        two = doc["middle"]["equal"]
        self.assertEqual(one["same"], 1)
        self.assertEqual(one["results"]["current"]["hits"], 0)
        self.assertEqual(one["results"]["two"]["same_hits"], 1)
        self.assertEqual(two["results"]["current"]["hits"], 1)
        self.assertEqual(two["results"]["two"]["vs_single_added"], 0)
        self.assertEqual(doc["delivered"], 1)

    def test_ended_intervals_are_not_recoveries(self):
        h = study.HOUR
        doc = self.example(
            [(0, 100), (6 * h, 120), (8 * h, 100), (10 * h, 130), (12 * h + 1, 90)]
        )
        self.assertEqual(doc["during"]["equal"], 1)
        self.assertEqual(doc["delivered"], 3)
        for key in study.WIDTH:
            one = doc["return"]["equal"]["results"][key]
            two = doc["middle"]["equal"]["results"][key]
            self.assertEqual(one["hits"], 0)
            self.assertEqual(two["hits"], 1)
            self.assertEqual(two["fast"], 0)
            self.assertEqual(two["vs_single_added"], 1)

    def test_hidden_absence_and_truncated_evidence(self):
        h = study.HOUR
        doc = self.example([(0, 100), (6 * h, 120), (6 * h + 1, 0), (7 * h, 98)])
        one = doc["return"]["equal"]
        self.assertEqual(one["unsupported"], 1)
        self.assertEqual(one["results"]["all"]["hits"], 0)
        doc = self.example([(0, 100), (6 * h, 120), (7 * h, 98), (8 * h, 95)])
        one = doc["return"]["equal"]["results"]
        self.assertEqual(one["current"]["hits"], 1)
        self.assertEqual(one["two"]["lost"], 1)
        self.assertEqual(one["four"]["hits"], 1)

    def test_do_not_duplicate_a_price_change_after_the_midpoint(self):
        h = study.HOUR
        doc = self.example([(0, 100), (6 * h + 1, 120), (9 * h, 98), (12 * h, 97)])
        both = doc["middle"]["equal"]["results"]
        self.assertEqual(both["all"]["hits"], 1)
        self.assertEqual(both["all"]["fast"], 1)
        self.assertEqual(doc["return"]["equal"]["results"]["all"]["fast"], 0)

    def test_selection_threshold_and_no_training_opportunities(self):
        report = study.blank()
        self.assertIsNone(study.choose(report))
        outcomes = report["outages"]["24"]["return"]["equal"]["results"]
        for arm, n in (("two", 98), ("four", 99), ("eight", 100), ("all", 100)):
            outcomes[arm]["hits"] = n
        self.assertEqual(study.choose(report), "four")
        outcomes["all"]["hits"] = 102
        self.assertIsNone(study.choose(report))

    def test_frozen_summary_and_tampering(self):
        d = study.read()
        report = study.summed([d["phases"][name] for name in study.STARTS[1:]])
        study.validate(report)
        d["phases"]["05-05"]["outages"]["72"]["return"]["equal"]["results"]["current"][
            "hits"
        ] += 1
        with self.assertRaises(ValueError):
            study.check(d)


if __name__ == "__main__":
    unittest.main()
