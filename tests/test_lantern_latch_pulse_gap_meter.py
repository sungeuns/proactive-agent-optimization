"""Check body lengths, conditional reads and matched detection without archives."""

import gzip
import unittest
from copy import deepcopy
from html.parser import HTMLParser

from optional import lantern_latch_pulse_gap_meter as meter


def path(*changes):
    t = meter.base.START + 4 * meter.WEEK
    return (
        [meter.base.ENROLL, *(t + second for second, _ in changes)],
        [1500, *(price for _, price in changes)],
    )


def week(*stations):
    p = meter.blank()
    meter.score_week(p, [*stations, *([path()] * (20 - len(stations)))], 4)
    return p


class Bodies(unittest.TestCase):
    def test_same_four_fields_in_html_and_binary_preserve_order_and_upper_bound(self):
        rows = [
            (19, 1, 1000123, 999),
            (0, 1, 1500, 1480),
            (2, meter.WEEK, 2**40 - 1, 1),
        ]
        raw = b"".join(meter.frame(*row) for row in rows)
        html = meter.table(rows)
        self.assertEqual(len(raw), 48)
        self.assertEqual(meter.unpack(html), raw)
        cells = []
        parser = HTMLParser()
        parser.handle_data = cells.append
        parser.feed(html.decode())
        parser.close()
        self.assertEqual(cells[:4], ["상품", "주간 초", "변경 전", "변경 후"])
        self.assertEqual(cells[4:8], ["19", "1", "1,000,123원", "999원"])
        self.assertEqual(len(cells), 16)
        for i, row in enumerate(rows):
            frame = raw[16 * i : 16 * i + 16]
            self.assertEqual(meter.trigger.receive(frame, [1480] * 20), (row[1], True))
        for malformed in (
            html[:-1],
            html.replace("원".encode(), b"USD"),
            html.replace(b">19<", b">20<"),
        ):
            with self.assertRaises(ValueError):
                meter.unpack(malformed)

    def test_gzip_member_per_body_only_when_smaller(self):
        short = meter.frame(3, 1, 1500, 1499)
        for body in (b"", short, short * 256, meter.table([(3, 1, 1500, 1499)] * 40)):
            self.assertEqual(
                meter.size(body),
                min(len(body), len(gzip.compress(body, compresslevel=6, mtime=0))),
            )
        self.assertEqual(meter.size(short), 16)
        self.assertLess(meter.size(short * 256), 16 * 256)
        a = meter.blank()["arms"]["hours_1"]
        meter.history(a, [(3, short), (4, short)], (1, 3, 4, 5))
        self.assertEqual(
            (a["requests"], a["unchanged"], a["history_bytes"]), (4, 2, 32)
        )

    def test_no_change_304_and_header_accounting(self):
        p = week()
        for name, expected in (
            ("hours_1", 169),
            ("hours_3", 57),
            ("weekly", 1),
            ("packet", 1),
        ):
            arm = p["arms"][name]
            self.assertEqual(arm["unchanged"], expected)
            for h in meter.HEADERS:
                self.assertEqual(meter.wire(arm, h), expected * 2 * h)
                self.assertEqual(
                    meter.wire(arm, h, html=True, exchange=True), expected * h
                )
        a = week(path((1, 1480)))["arms"]["packet"]
        self.assertEqual((a["requests"], a["sent"]), (2, 1))
        self.assertEqual(meter.wire(a, 64), 16 + 16 + 5 * 64)
        self.assertEqual(meter.wire(a, 64, exchange=True), 16 + 16 + 3 * 64)
        self.assertEqual(meter.wire(a, 64, html=True), 16 + a["html_bytes"] + 5 * 64)

    def test_price_returns_and_ending_exactly_on_a_read(self):
        group = week(path((1, 1480), (1800, 1500)), path((1800, 1480), (1801, 1500)))
        self.assertEqual(group["counts"]["changes"], 4)
        a = group["arms"]
        self.assertEqual(a["hours_1"]["within3h"], 1)
        self.assertEqual(a["hours_1"]["unchanged"], 167)
        self.assertEqual(a["packet"]["within3h"], 0)
        self.assertEqual(a["weekly"]["within3h"], 2)
        self.assertTrue(all(row["history_raw"] == 64 for row in a.values()))

    def test_non_resetting_timer_inclusive_expiry_and_post_cap_signals(self):
        at = [1, 3601, 3602] + [i * 4000 for i in range(2, 17)] + [meter.WEEK]
        p = week(*(path((s, 1480)) for s in at))
        a = p["arms"]["packet"]
        self.assertEqual(a["sent"], len(at) - 1)
        self.assertEqual(a["requests"], 15)
        self.assertEqual(a["binary_raw"], len(at) * 16)
        self.assertEqual(a["found"], len(at))
        self.assertEqual(a["within3h"], 16)  # two in the first, 13 more, one at close
        self.assertEqual(p["arms"]["weekly"]["sent"], len(at))

    def test_identical_time_episodes_and_overlap_by_identity(self):
        # Only the second entry survives the 01:30 check. The short pair away
        # from either grid is picked up by the first packet at 01:00:01.
        p = week(
            path((1, 1480), (1801, 1500)),
            path((1900, 1480), (6000, 1500)),
            path((3000, 1480), (3700, 1500)),
            path((3000, 1480), (3700, 1500)),
        )
        a = p["arms"]["packet"]
        self.assertEqual(p["arms"]["hours_3"]["within3h"], 1)
        self.assertEqual(p["arms"]["hours_1"]["within3h"], 2)
        self.assertEqual((a["within3h"], a["with_hourly"], a["with_three"]), (3, 1, 0))

    def test_reconciliation_includes_tail_only_for_prior_control(self):
        full = [path((1, 1479))] * 20
        leftover = [path((5000, 1480)), path((5100, 1490))]
        p = meter.blank()
        meter.batch(p, full)
        previous = meter.packet.blank()
        meter.packet.batch(previous, full)
        meter.packet.batch(previous, leftover)
        meter.reconcile(p, leftover, previous)
        self.assertEqual(p["counts"]["episodes"], 20)
        with self.assertRaises(ValueError):
            meter.reconcile(p, [], previous)
        with self.assertRaises(ValueError):
            meter.batch(p, leftover)


class MeterStudy(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = meter.read()

    def test_first_twenty_are_subsets_even_when_there_are_no_crossings(self):
        for years, episodes, drops, quick in (
            (meter.MAIN, 143, 2261, 142),
            (meter.EXTRA, 37, 469, 37),
        ):
            t = meter.totals(self.doc, years, sample=True)
            self.assertEqual(t["stations"], 20 * len(years))
            self.assertEqual(t["weeks"], 20 * len(years))
            self.assertEqual((t["episodes"], t["drops"]), (episodes, drops))
            self.assertEqual(t["arms"]["packet"]["within3h"], quick)
        quiet = meter.totals(self.doc, ("2018",), sample=True)
        self.assertEqual(quiet["episodes"], 0)
        self.assertGreater(quiet["arms"]["packet"]["binary_bytes"], 0)
        self.assertEqual(quiet["arms"]["packet"]["requests"], 20)
        with self.assertRaises(ValueError):
            meter.totals(self.doc, ("2018", "2018"))

    def test_sizes_and_matched_entries_against_two_distinct_periodic_controls(self):
        for years, groups, entries, changes, expected, matches in (
            (
                meter.MAIN,
                741,
                22239,
                620025,
                (33434, 197623, 6364005, 4790676, 21033772, 42, 116),
                (22078, 22151, 22056, 22111),
            ),
            (
                meter.EXTRA,
                117,
                2678,
                73471,
                (4688, 23493, 783926, 524095, 2450596, 1, 26),
                (2651, 2658, 2650, 2654),
            ),
        ):
            t = meter.totals(self.doc, years)
            self.assertEqual(
                (t["catalogs"], t["weeks"], t["episodes"]),
                (groups, groups * 20, entries),
            )
            arms = t["arms"]
            a = arms["packet"]
            self.assertEqual(
                tuple(
                    a[k]
                    for k in (
                        "requests",
                        "sent",
                        "history_bytes",
                        "binary_bytes",
                        "html_bytes",
                        "late",
                        "missed",
                    )
                ),
                expected,
            )
            self.assertEqual(
                (
                    a["with_hourly"],
                    arms["hours_1"]["within3h"],
                    a["with_three"],
                    arms["hours_3"]["within3h"],
                ),
                matches,
            )
            for arm in arms.values():
                self.assertEqual(arm["history_raw"], 16 * changes)
                self.assertEqual(arm["requests"], arm["unchanged"] + arm["changed"])
                self.assertEqual(arm["request_bytes"], 0)
            self.assertEqual(arms["weekly"]["sent"], t["drops"])
            self.assertLess(a["sent"], t["drops"])
            self.assertEqual(a["binary_raw"], arms["weekly"]["binary_raw"])

    def test_packet_increases_body_bytes_and_tenfold_depends_on_header_accounting(self):
        for years in (meter.MAIN, meter.EXTRA):
            a = meter.totals(self.doc, years)["arms"]
            packet, hour, three = (a[k] for k in ("packet", "hours_1", "hours_3"))
            self.assertGreater(meter.wire(packet, 0), meter.wire(hour, 0))
            self.assertGreater(meter.wire(packet, 0), meter.wire(three, 0))
            for h in (64, 256, 1024):
                self.assertLess(meter.wire(packet, h) * 10, meter.wire(hour, h))
                self.assertGreater(meter.wire(packet, h) * 10, meter.wire(three, h))
                self.assertLess(meter.wire(packet, h), meter.wire(packet, h, html=True))
            self.assertGreater(
                meter.wire(packet, 64, exchange=True) * 10,
                meter.wire(hour, 64, exchange=True),
            )
            self.assertLess(
                meter.wire(packet, 1024, exchange=True) * 10,
                meter.wire(hour, 1024, exchange=True),
            )

    def test_reject_changed_control_nested_subset_and_inconsistent_wire_cost(self):
        for path in (
            ("panels", "2019", "arms", "packet", "history_raw"),
            ("panels", "2025", "arms", "hours_1", "requests"),
            ("panels", "2018", "first20", "arms", "packet", "with_hourly"),
            ("wire_bytes", "main", "weekly", "html_exchange", 1),
            ("wire_bytes", "extra", "packet", "binary", 3),
        ):
            doc = deepcopy(self.doc)
            row = doc
            for k in path[:-1]:
                row = row[k]
            row[path[-1]] += 1
            with self.subTest(path=path), self.assertRaises(ValueError):
                meter.check(doc)
