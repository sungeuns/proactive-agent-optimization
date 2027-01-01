"""Checks for the anonymized recheck sensitivity study. No network access."""

import json
import unittest
from itertools import combinations

from optional import lantern_latch_link as link


def sample(index, sent=None, rtt=25):
    time = (sent if sent is not None else index * 13000) + rtt * 1000
    stamp = f"{time // 1000000}.{time % 1000000:06d}"
    seq = index % 65536
    return f"[{stamp}] 64 bytes from example icmp_seq={seq} ttl=30 time={rtt} ms\n".encode()


HEADER = b"PING example\n"


class Link(unittest.TestCase):
    def test_reordering_wrap_and_bad_records(self):
        # Keep the synthetic prefix small by including large but unambiguous gaps.
        prefix = HEADER + b"".join(sample(i) for i in range(1, 65535, 1024))
        rows = prefix + sample(65536) + sample(65535, rtt=55) + sample(65537)
        replies, reordered = link.parse(rows)
        self.assertEqual(reordered, 1)
        self.assertEqual(max(replies), 65537)
        self.assertEqual(replies[65535], (65535 * 13000, 55000))
        for wrong in (
            HEADER,
            HEADER + b"unparsed line\n",
            HEADER + sample(2),
            HEADER + sample(1) * 2,
            HEADER + sample(1) + sample(2050),
            HEADER + sample(1, rtt=0),
            rows + sample(65535),
        ):
            with self.assertRaises(ValueError):
                link.parse(wrong)

    def test_gaps_and_censoring(self):
        blob = HEADER + b"".join(
            sample(i) for i in range(1, 101) if i not in {2, 3, 5, 8, 50, 53, 98}
        )
        info = link.summarize(blob)
        self.assertEqual(info["missing"], 7)
        self.assertEqual(info["runs"], {"1": 5, "2": 1})
        self.assertEqual(info["longest_bracket_us"], 39000)
        self.assertEqual(info["sample"]["starts"], 52)
        self.assertEqual(info["sample"]["one"], 5)
        self.assertEqual(info["sample"]["pairs"]["3"], 3)
        self.assertEqual(info["sample"]["triples"]["6"], 1)
        self.assertEqual(info["step_us"], [39000] * 6)
        with self.assertRaises(ValueError):
            link.summarize(blob + sample(101, sent=11000))

    def test_shuffled_expectation_by_enumeration(self):
        for attempts in (1, 2, 3):
            windows = list(combinations(range(7), 4))
            targets = [0, 2, 4][:attempts]
            failed = sum(
                all(i + x in dropped for x in targets)
                for dropped in windows
                for i in range(3)
            )
            self.assertEqual(
                link.shuffled(7, 4, 3, attempts),
                round(1000000 * failed / len(windows)),
            )

    def test_two_clock_extremes_and_fast_later_arrival(self):
        slots = {i: (i * 15000, 25000) for i in range(1, 54) if i != 3}
        sample_bounds = link.recoveries(slots, {3})
        self.assertEqual(sample_bounds["3"][:2], [[0, 1], [1, 1]])
        slots[6] = (90000, 200000)
        sample_bounds = link.recoveries(slots, {3})
        self.assertEqual(sample_bounds["3"][2], [0, 1])
        self.assertEqual(sample_bounds["6"][2], [1, 1])
        del slots[6]
        self.assertEqual(link.recoveries(slots, {3, 6})["3"][-1], [0, 0])

    def test_published_counts_and_invalid_aggregates(self):
        first, second = link.check()
        self.assertEqual(first["starts"] + second["starts"], 501034)
        self.assertEqual(first["one"] + second["one"], 829)
        self.assertEqual(first["pairs"]["3"] + second["pairs"]["3"], 137)
        self.assertEqual(first["triples"]["48"] + second["triples"]["48"], 12)
        doc = json.loads(link.OUT.read_bytes())
        doc["traces"][0]["recoveries"]["48"][2] = [0, 0]
        with self.assertRaises(ValueError):
            link.verify(doc)
