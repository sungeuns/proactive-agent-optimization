"""Synthetic XML fixtures for the local triplet reader. No archive is needed."""

import io
import unittest
from unittest.mock import patch

from optional import lantern_latch_pulse_pool_fuel as fuel


def tick(index, keys="156", value=None):
    time = f"2025-03-01T01:{index // 60:02}:{index % 60:02}"
    return "".join(
        f'<prix nom="{fuel.FUELS[key]}" id="{key}" maj="{time}" '
        f'valeur="{value if value is not None else f"{key}.{index:03}"}"/>'
        for key in keys
    )


def station(body, key="A"):
    return f'<pdv id="{key}">{body}</pdv>'


def read(body):
    return fuel._read(io.BytesIO(f"<pdv_liste>{body}</pdv_liste>".encode()))


class Fuel(unittest.TestCase):
    def test_first_150_sorted_observations_and_no_identifier(self):
        quotes = "".join(tick(i, "615") for i in range(151, -1, -1))
        counts, groups = read(station("<prix/><fermeture/><rupture/>" + quotes))
        self.assertEqual(counts["groups"], 1)
        self.assertEqual(counts["source_prices"], 456)
        self.assertEqual(counts["empty_prices"], 1)
        self.assertEqual(counts["synchronized_ticks"], 152)
        self.assertEqual(
            groups, [[[k * 1000 + i for i in range(150)] for k in (1, 5, 6)]]
        )

    def test_no_fill_ambiguous_duplicates_and_zero_rejected(self):
        with patch.object(fuel, "LENGTH", 2):
            quotes = (
                tick(0)
                + tick(1, "15")
                + tick(2, "6")
                + tick(3)
                + tick(3, "1")
                + tick(4)
                + tick(4, "6", "1.25")
                + tick(5, "15")
                + tick(5, "6", "0")
            )
            counts, groups = read(station(quotes))
            self.assertEqual(groups, [])
            self.assertEqual(counts["too_short"], 1)
            self.assertEqual(counts["incomplete_ticks"], 2)
            self.assertEqual(counts["invalid_ticks"], 3)
            self.assertEqual(
                read(station(quotes + tick(6)))[1],
                [[[1000, 1006], [5000, 5006], [6000, 6006]]],
            )

    def test_whole_station_exclusion_even_for_another_fuel(self):
        with patch.object(fuel, "LENGTH", 1):
            counts, groups = read(
                station(tick(1) + '<rupture id="4"/>')
                + station(tick(1) + '<fermeture debut="2025-05-07"/>', "B")
            )
            self.assertEqual(groups, [])
            self.assertEqual(counts["interrupted"], 2)
            self.assertEqual(counts["source_prices"], 6)

    def test_duplicate_station_errors_and_unexpected_fuel_label(self):
        with self.assertRaises(ValueError):
            read(station(tick(1)) * 2)
        with self.assertRaises(ValueError):
            read(station(tick(1).replace("SP98", "SP95")))

    def test_changed_archive_is_rejected_before_decompression(self):
        with patch.object(fuel.source, "ARCHIVE") as path:
            path.open.return_value = io.BytesIO(b"invalid")
            with self.assertRaises(ValueError):
                fuel.panels()
