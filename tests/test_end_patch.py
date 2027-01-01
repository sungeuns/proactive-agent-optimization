"""Exercise every public end-date recovery mode against independent inputs."""

import json
import unittest
from copy import deepcopy
from itertools import product
from random import Random

from optional.end_patch import OUT, validate
from tools.end_patch import DEMO, MODES, apply, checksum, encode, identity, variants


class EndPatch(unittest.TestCase):
    def setUp(self):
        item = json.loads(DEMO.read_bytes())
        self.base = item["branch"], item["before"], item["today"], item["roster"]
        self.dates = item["dates"]

    def test_exhaustive_day_boundaries(self):
        for dates in product((None, 730005, 730006, 730013, 730014, 730030), repeat=4):
            messages = variants(*self.base, dates)
            self.assertEqual(tuple(messages), MODES)
            for message in messages.values():
                self.assertEqual(
                    apply(*self.base, json.loads(encode(message))), list(dates)
                )

    def test_empty_and_large_gaps(self):
        rng = Random(51)
        for n in (0, 1, 199, 2314):
            rows = [[i * 100007, 1, 92, "A"] for i in range(n)]
            values = [rng.choice((None, 13, 92, 92, 92, 102, 4000)) for _ in rows]
            base = ("demo", 3, 10, rows)
            for packet in variants(*base, values).values():
                self.assertEqual(apply(*base, packet), values)

    def test_swapped_source_clocks_and_stale_terms(self):
        branch, before, today, roster = self.base
        changed = deepcopy(roster)
        changed[0][3] = "replacement"
        for packet in variants(*self.base, self.dates).values():
            for wrong in (
                ("other", before, today, roster),
                (branch, before + 1, today, roster),
                (branch, before, today + 1, roster),
                (branch, before, today, changed),
                (branch, before, today, roster[::-1]),
                (branch, before, today, roster[:-1]),
            ):
                with self.assertRaises(ValueError):
                    apply(*wrong, packet)
            altered = deepcopy(packet)
            altered[-1].pop()
            with self.assertRaises(ValueError):
                apply(*self.base, altered)

    def test_valid_digest_still_checks_dimensions_and_types(self):
        for mode, body in (
            ("runs", [[10**20, None]]),
            ("positions", [[0, 1], [0, 1]]),
            ("gaps", [[100000, 0]]),
            ("vector", [0, None, 0, True]),
            ("all", [[17, 5]]),
            ("changed", [[17, -9000000]]),
        ):
            packet = [
                checksum(identity(*self.base), mode, body),
                self.base[2],
                mode,
                body,
            ]
            with self.assertRaises(ValueError):
                apply(*self.base, packet)

    def test_totals_compare_to_history(self):
        data = json.loads(OUT.read_bytes())
        validate(data)
        self.assertEqual(
            [data[k]["total"]["best"] for k in ("main", "offset")], [35563, 10198]
        )
        data["offset"]["total"]["lost"] += 1
        with self.assertRaises(ValueError):
            validate(data)


class EndExchange(unittest.TestCase):
    def setUp(self):
        from tools import end_exchange as x

        self.x = x
        self.prior = x.load(DEMO.with_name("before.json"))
        self.latest = x.load(DEMO.with_name("after.json"))
        self.packet = x.load(DEMO.with_name("changes.json"))
        self.day = x.ordinal("2026-12-08")

    def test_two_independent_snapshots(self):
        message = self.x.publish(self.prior, self.latest)
        for packet in (message, self.packet):
            result = self.x.review(self.prior, packet, self.day, 7)
            self.assertEqual(
                result,
                {
                    "compared": 6,
                    "changes": [
                        [11, "gained", "2026-12-23"],
                        [12, "lost", "2026-12-11"],
                        [14, "verify", None],
                        [15, "verify", None],
                        [16, "changed", "2026-12-24"],
                    ],
                },
            )
            # The shopper's required time never goes to the merchant.
            self.assertEqual(
                self.x.review(self.prior, packet, self.day, 1)["changes"][0][1],
                "changed",
            )
            self.assertNotIn(b"lamp", encode(packet))

    def test_mismatched_cache_and_date(self):
        for day in (self.day + 1, self.day - 1):
            with self.assertRaises(ValueError):
                self.x.review(self.prior, self.packet, day, 7)
        self.prior[2][2][3] = "book-2"
        with self.assertRaises(ValueError):
            self.x.review(self.prior, self.packet, self.day, 7)

    def test_duplicate_and_invalid(self):
        for row in (
            [11, "2026-12-01", "2026-12-22", "B"],
            [19, "2026-02-29", "2026-12-22", "B"],
            [False, "2026-12-01", "2026-12-22", "B"],
            [19, "2026-12-01", "2026-12-22", "B @"],
        ):
            latest = deepcopy(self.latest)
            latest[2].append(row)
            with self.assertRaises(ValueError):
                self.x.publish(self.prior, latest)
        self.latest[0] = "other-branch"
        with self.assertRaises(ValueError):
            self.x.publish(self.prior, self.latest)

    def test_changed_start_requires_review(self):
        self.latest[2][0][1] = "2026-12-02"
        packet = self.x.publish(self.prior, self.latest)
        self.assertEqual(
            self.x.review(self.prior, packet, self.day, 7)["changes"][0],
            [11, "verify", None],
        )

    def test_same_day_is_inconclusive_for_whole_day_grants(self):
        self.latest[2].append([50, "2026-12-08", "2026-12-08", "test"])
        self.latest[2][1][2] = self.latest[2][1][1]
        packet = self.x.publish(self.prior, self.latest)
        result = self.x.review(self.prior, packet, self.day, 7)
        self.assertEqual(
            result["changes"][:2], [[11, "gained", "2026-12-23"], [12, "verify", None]]
        )
        self.latest[2][1][2] = "2026-11-30"
        with self.assertRaises(ValueError):
            self.x.publish(self.prior, self.latest)
