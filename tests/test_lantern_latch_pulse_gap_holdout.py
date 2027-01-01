"""2021 integer notices, chronological controls and the separate application subset."""

import unittest
from copy import deepcopy
from io import BytesIO
from unittest.mock import patch

from optional import lantern_latch_pulse_gap_holdout as holdout

poll = holdout.poll
HOUR = poll.key(60, False, False)


def station(initial, *changes):
    return (
        [
            holdout.base.ENROLL,
            holdout.base.START,
            *(holdout.base.START + t for t, _ in changes),
        ],
        [120, initial, *(v for _, v in changes)],
    )


def xml(values):
    records = "".join(
        f'<prix id="1" nom="Gazole" valeur="{value}" />' for value in values
    )
    return BytesIO(
        f'<racine><pdv>{records}<prix id="2" nom="Other" valeur="1.01" /></pdv></racine>'.encode()
    )


class Holdout(unittest.TestCase):
    def test_all_diesel_rows_must_be_in_original_integer_format(self):
        self.assertEqual(
            holdout.units(xml([150, 8888, 1400])),
            {"three": 1, "four": 2, "minimum": 150, "maximum": 8888},
        )
        for values in ([], [1400, "1.400"], [1400, 10], [1400, "0140"], [1400, 10000]):
            with self.subTest(values=values), self.assertRaises(ValueError):
                holdout.units(xml(values))

    def test_integer_normalization_and_retention(self):
        self.assertEqual(
            holdout.normalize([150000, 1278000, 8888000]), [150, 1278, 8888]
        )
        for invalid in ([], [1283000, 1283], [1234001], [0]):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                holdout.normalize(invalid)
        support = dict.fromkeys(holdout.field.SUPPORT, 0)
        with patch.object(
            holdout.field, "histories", return_value=[([1, 2], [150000, 8888000])]
        ) as source:
            self.assertEqual(list(holdout.histories(support)), [([1, 2], [150, 8888])])
            source.assert_called_once_with("2021", holdout.SHA, support)

    def test_aligned_tie_and_same_price_round_trip(self):
        panel = poll.blank()
        holdout.checked_group(
            panel,
            [
                station(99, (1, 101), (3600, 99), (7200, 110)),
                station(110, (poll.WEEK, 100)),
            ],
        )
        row = panel["rows"][HOUR]
        self.assertEqual(
            (panel["counts"]["episodes"], panel["counts"]["close"]), (2, 1)
        )
        self.assertEqual(
            (row["current_close"], row["current_ended"], row["history_ended"]),
            (1, 0, 1),
        )
        self.assertEqual(
            (row["requests"], row["updated"], row["roundtrips"]), (4032, 3, 1)
        )

    def test_direct_simulation_catches_a_stale_signal_with_live_reentry(self):
        panel = poll.blank()
        holdout.audit_week(
            panel, [station(110, (1, 100), (2, 101), (21601, 100), (21602, 101))], 0
        )
        self.assertEqual(panel["counts"]["ended"], 2)
        self.assertEqual(panel["rows"][HOUR]["history_ended"], 0)
        for name in poll.POLICIES:
            self.assertEqual(panel["push"][name]["wakes"], 2)
            self.assertEqual(panel["rows"][HOUR][name], 1)

    def test_invalid_fast_path_cannot_be_accumulated(self):
        original = poll.batch

        def faulty(group, stations):
            original(group, stations)
            group["rows"][HOUR]["updated"] += 1

        panel = poll.blank()
        with (
            patch.object(poll, "batch", side_effect=faulty),
            self.assertRaises(ValueError),
        ):
            holdout.checked_group(panel, [station(110)])
        self.assertEqual(panel, poll.blank())

    def test_pinned_full_and_first_five_catalogs(self):
        doc = holdout.read()
        self.assertEqual(doc["support"]["selected"], 1806)
        self.assertEqual(doc["format"]["three"] + doc["format"]["four"], 1276540)
        full = holdout.totals(doc)
        part = holdout.totals(doc, sample=True)
        keys = (
            "stations",
            "catalogs",
            "episodes",
            "ended",
            "close",
            "requests",
            "updated",
            "roundtrips",
            "unchanged",
        )
        self.assertEqual(
            tuple(full[k] for k in keys),
            (1806, 91, 1296, 1193, 103, 366912, 56215, 49, 310697),
        )
        self.assertEqual(
            tuple(part[k] for k in keys), (100, 5, 52, 44, 8, 20160, 3084, 4, 17076)
        )
        self.assertEqual(
            [full["arms"][k]["found"] for k in ("current", "history", "guard")],
            [1277, 1278, 1278],
        )
        self.assertEqual(
            [part["arms"][k]["found"] for k in ("current", "history", "guard")],
            [50, 51, 51],
        )
        for m, loss, phase in poll.CLOCKS:
            whole = holdout.totals(doc, m, loss, phase)
            subset = holdout.totals(doc, m, loss, phase, True)
            self.assertEqual(subset["requests"] * 91, whole["requests"] * 5)
            for name, arm in subset["arms"].items():
                self.assertLessEqual(arm["found"], whole["arms"][name]["found"])
                self.assertEqual(arm["found"] + arm["missed"], 52)

    def test_corrupt_subsets_or_units_are_rejected(self):
        doc = holdout.read()
        for keys in (
            ("format", "minimum"),
            ("support", "no_fresh_start"),
            ("panels", "first100", "counts", "catalogs"),
            ("panels", "2021", "rows", HOUR, "failed"),
        ):
            bad = deepcopy(doc)
            target = bad
            for k in keys[:-1]:
                target = target[k]
            target[keys[-1]] += 1
            with self.subTest(keys=keys), self.assertRaises(ValueError):
                holdout.check(bad)
