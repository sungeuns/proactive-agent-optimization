"""Replay public price evidence independently of the store and display harness."""

import json
import subprocess
import sys
import unittest
from copy import deepcopy
from itertools import pairwise, product

from tools import offerwatch_catch_span as reader

POSTED = 5000
END = 10000
REGISTER = 500
MODES = ("seen", "clock", "pair", "peak", "full", "bands")


def packets(rows, mode, *, end=END, fee=0):
    first = reader.publish(rows[:1], rows[0][1], 0, end, REGISTER, mode)
    last = reader.publish(rows, rows[-1][1] - fee, fee, end, POSTED, mode)
    return first, last


def forward(path, cap, now, end=END):
    """The crossing starts with the first affordable price after an excess."""
    start = None
    for (_, prev), (stamp, amount) in pairwise(path):
        if amount > cap:
            start = None
        elif prev > cap:
            start = stamp
    until = min(end, start + 5000) if start is not None else None
    return {
        "from_ms": start,
        "until_ms": until,
        "action": "check" if until is not None and until - now > 3630 else "quiet",
    }


class TestSpanReader(unittest.TestCase):
    def test_all_short_paths(self):
        # The first observation is stored at registration. No change predates it.
        # Include a stale state, a boundary and three more recent changes.
        stamps = [100, 1400, 3630, 4070, 4500, 4990]
        histories = queries = lost = 0
        eligible = {POSTED: 0, POSTED + 500: 0}
        for length in range(2, len(stamps) + 1):
            for values in product((2, 3, 4), repeat=length):
                histories += 1
                rows = [list(t) for t in zip(stamps, values)]
                changes = [rows[0]] + [b for a, b in pairwise(rows) if a[1] != b[1]]
                messages = {mode: packets(rows, mode) for mode in MODES}
                for mode, (first, last) in messages.items():
                    for kind in ("api", "html"):
                        raw = reader.render(last, kind)
                        self.assertEqual(reader.decode(raw, kind, mode, POSTED), last)
                    self.assertEqual(first["posted"], REGISTER)
                for cap in (1, 2, 3, 4):
                    for now in (POSTED, POSTED + 500):
                        queries += 1
                        expected = forward(rows, cap, now)
                        eligible[now] += int(expected["action"] == "check")
                        paths = {
                            "seen": [rows[0], [now, rows[-1][1]]],
                            "clock": [rows[0], changes[-1]],
                            "pair": [rows[0], *changes[-2:]],
                            "full": rows,
                        }
                        for key, path in paths.items():
                            self.assertEqual(
                                reader.review(*messages[key], cap, now),
                                forward(path, cap, now),
                            )
                        bands = reader.review(*messages["bands"], cap, now)
                        self.assertEqual(bands["action"], expected["action"])
                        if expected["action"] == "check":
                            self.assertEqual(bands, expected)
                        peak = reader.review(*messages["peak"], cap, now)
                        if now == POSTED:
                            self.assertEqual(peak["action"], expected["action"])
                        if peak["action"] == "check":
                            self.assertEqual(expected["action"], "check")
                        elif expected["action"] == "check":
                            lost += 1
                        if peak["from_ms"] is not None:
                            self.assertIsNotNone(expected["from_ms"])
                            self.assertLessEqual(peak["from_ms"], expected["from_ms"])
                            self.assertLessEqual(peak["until_ms"], expected["until_ms"])
        self.assertEqual((histories, queries), (1089, 8712))
        self.assertEqual(eligible, {POSTED: 774, POSTED + 500: 594})
        self.assertEqual(lost, 36)

    def test_peak_bound_expires_before_actual_crossing(self):
        path = [[100, 110], [3900, 102], [4900, 99]]
        peak = packets(path, "peak")
        self.assertEqual(peak[1]["rows"], [[3900, 110]])
        quick = reader.review(*peak, 100, POSTED)
        self.assertEqual(quick, {"action": "check", "from_ms": 3900, "until_ms": 8900})
        self.assertEqual(reader.review(*peak, 100, 5269)["action"], "check")
        self.assertEqual(reader.review(*peak, 100, 5270)["action"], "quiet")
        exact = reader.review(*packets(path, "full"), 100, 5270)
        self.assertEqual(exact, {"action": "check", "from_ms": 4900, "until_ms": 9900})
        bands = packets(path, "bands")
        self.assertEqual(bands[1]["rows"], [[3900, 110], [4900, 102]])
        self.assertEqual(reader.review(*bands, 100, 5270), exact)
        self.assertEqual(reader.review(*bands, 102, 5270)["action"], "quiet")

    def test_bands_preserve_rising_and_falling_thresholds_on_delayed_reads(self):
        path = [
            [100, 119],
            [3500, 110],
            [3900, 105],
            [4100, 102],
            [4300, 105],
            [4400, 103],
            [4500, 104],
            [4900, 99],
        ]
        first, last = packets(path, "bands")
        self.assertEqual(last["rows"], [[3900, 110], [4400, 105], [4900, 104]])
        for now in (5000, 5269, 5270, 5769, 5770, 6269, 6270):
            for cap in range(98, 120):
                expected = forward(path, cap, now)
                result = reader.review(first, last, cap, now)
                self.assertEqual(result["action"], expected["action"])
                if expected["action"] == "check":
                    self.assertEqual(result, expected)

    def test_equal_peaks_and_repeated_observations(self):
        path = [[100, 103], [3800, 99], [3900, 103], [4000, 99], [4800, 99]]
        first, last = packets(path, "peak")
        self.assertEqual(last["rows"], [[4000, 103]])
        self.assertEqual(reader.review(first, last, 99, 5300)["action"], "check")
        self.assertEqual(reader.review(first, last, 103, 5300)["action"], "quiet")
        self.assertEqual(packets(path, "clock")[1]["rows"], [[4000, 99]])
        self.assertEqual(packets(path, "pair")[1]["rows"], [[3900, 103], [4000, 99]])

    def test_identical_pair_cannot_distinguish_a_hidden_reentry(self):
        a = [[100, 99000], [2200, 102000], [4200, 100000], [4900, 99000]]
        b = [[100, 99000], [4200, 100000], [4900, 99000]]
        for mode in ("seen", "clock", "pair"):
            self.assertEqual(packets(a, mode), packets(b, mode))
            self.assertEqual(
                reader.review(*packets(a, mode), 100000, POSTED)["action"], "quiet"
            )
        for mode in ("peak", "full", "bands"):
            for rows, action in ((a, "check"), (b, "quiet")):
                first, last = packets(rows, mode, fee=3000)
                for kind in ("api", "html"):
                    saved = [
                        reader.decode(reader.render(d, kind), kind, mode, d["posted"])
                        for d in (first, last)
                    ]
                    self.assertEqual(
                        reader.review(*saved, 100000, POSTED)["action"], action
                    )
                    self.assertEqual(
                        reader.review(*saved, 99000, POSTED)["action"], "check"
                    )

    def test_strict_reserve_for_both_deadlines(self):
        self.assertEqual((reader.WINDOW, reader.RESERVE), (5000, 3630))
        for spare, action in ((3629, "quiet"), (3630, "quiet"), (3631, "check")):
            for mode in MODES:
                path = [[100, 102], [4999, 99]]
                first, last = packets(path, mode, end=POSTED + spare)
                self.assertEqual(
                    reader.review(first, last, 100, POSTED)["action"], action
                )
                if mode != "seen":
                    at = POSTED + spare - 5000
                    first, last = packets([[100, 102], [at, 99]], mode)
                    self.assertEqual(
                        reader.review(first, last, 100, POSTED)["action"], action
                    )
                    if mode == "peak":
                        self.assertEqual(bool(last["rows"]), action == "check")

    def test_stale_resave_and_no_price_change(self):
        rows = [[100, 102], [900, 99], [4800, 99]]
        for mode in MODES:
            first, last = packets(rows, mode)
            action = "check" if mode == "seen" else "quiet"
            self.assertEqual(reader.review(first, last, 100, POSTED)["action"], action)
            same = packets([[100, 99], [4800, 99]], mode, fee=3)
            self.assertEqual(reader.review(*same, 100, POSTED)["action"], "quiet")

    def test_bad_samples_and_history_bound(self):
        for bad in (
            [],
            [[0, 99]],
            [[100, 0]],
            [[100, False]],
            [[100, 99.0]],
            [[100, 99], [100, 99]],
            [[100, 98], [99, 99]],
            [[100, 98], [POSTED + 1, 99]],
            [[100, 98]],
            [[100, 99, 1]],
        ):
            with self.assertRaises(ValueError):
                reader.publish(bad, 99, 0, END, POSTED, "full")
        data = [[n, 100 - n % 2] for n in range(1, 514)]
        packet = reader.publish(data[:512], 100, 0, END, POSTED, "full")
        self.assertEqual(len(packet["rows"]), 512)
        for kind in ("api", "html"):
            raw = reader.render(packet, kind)
            self.assertEqual(reader.decode(raw, kind, "full", POSTED), packet)
        with self.assertRaises(ValueError):
            reader.publish(data, 99, 0, END, POSTED, "full")

    def test_malformed_or_expired_evidence(self):
        for mode in MODES:
            first, last = packets([[100, 102], [4800, 99]], mode)
            for kind in ("api", "html"):
                raw = reader.render(last, kind)
                for now in (POSTED - 1, END, END + 1):
                    with self.assertRaises(ValueError):
                        reader.decode(raw, kind, mode, now)
                for bad in (b"", b"\xff", raw + b" ", b" " * 65537, raw.decode()):
                    with self.assertRaises(ValueError):
                        reader.decode(bad, kind, mode, POSTED)
                with self.assertRaises(ValueError):
                    reader.decode(raw, kind, "unknown", POSTED)
            for key, value in (
                ("sku", "other"),
                ("scope", "elsewhere"),
                ("v", True),
                ("extra", 0),
                ("unit", 0),
                ("unit", 10**13 - 1),
                ("fee", -1),
                ("unit", 99.0),
                ("posted", True),
                ("mode", "unknown"),
                ("end", POSTED),
            ):
                altered = dict(last, **{key: value})
                if key == "unit" and value == 10**13 - 1:
                    altered["fee"] = 1
                with self.assertRaises(ValueError):
                    reader.review(first, altered, 100, POSTED)
            with self.assertRaises(ValueError):
                reader.review(first, dict(last, end=END + 1), 100, POSTED)
            for cap in (True, 0, 10**13, 99.0):
                with self.assertRaises(ValueError):
                    reader.review(first, last, cap, POSTED)

    def test_duplicate_keys_or_inconsistent_html(self):
        _, last = packets([[100, 102], [4800, 99]], "full")
        raw = reader.render(last, "api")
        with self.assertRaises(ValueError):
            reader.decode(b'{"fee":0,' + raw[1:], "api", "full", POSTED)
        html = reader.render(last, "html")
        for old, new in (
            (b"<bdi>99", b"<bdi>98"),
            (b"<td>4800</td>", b"<td>04799</td>"),
            (b"SKU0000", b"SKU0001"),
            (b"</tbody>", b"<tr><td>4999</td></tr></tbody>"),
        ):
            self.assertIn(old, html)
            with self.assertRaises(ValueError):
                reader.decode(html.replace(old, new), "html", "full", POSTED)

    def test_mode_contracts_and_registration_consistency(self):
        for mode, rows in (
            ("seen", [[4800, 99]]),
            ("clock", []),
            ("clock", [[5000, 98]]),
            ("pair", [[100, 102], [200, 101], [5000, 99]]),
            ("pair", [[100, 99], [4800, 99]]),
            ("full", [[100, 104], [4800, 99]]),
            ("full", [[100, 102], [REGISTER, 101], [4800, 99]]),
            ("full", [[100, 102], [100, 99]]),
            ("peak", [[4800, 99]]),
            ("peak", [[3630, 102]]),
            ("peak", [[4800, 103], [4900, 102]]),
            ("bands", [[4800, 103], [4900, 104]]),
            ("bands", [[4800, 103], [4900, 103]]),
            ("bands", [[3630, 103], [4900, 102]]),
            ("bands", [[4800, 103], [4900, 99]]),
        ):
            first, last = packets([[100, 102], [4800, 99]], mode)
            altered = deepcopy(last)
            altered["rows"] = rows
            with self.assertRaises(ValueError):
                reader.review(first, altered, 100, POSTED)

    def test_cli_roundtrip_and_generic_errors(self):
        first, last = packets([[100, 102], [4800, 99]], "peak")
        body = json.dumps(
            {"first": first, "last": last, "cap": 100, "now": POSTED}
        ).encode()
        for raw in (body, b'{"cap":99,' + body[1:], b"not-a-packet"):
            result = subprocess.run(
                [sys.executable, "-I", "-B", "-S", reader.__file__],
                input=raw,
                capture_output=True,
                check=False,
                timeout=5,
            )
            if raw == body:
                self.assertEqual(result.returncode, 0)
                self.assertEqual(
                    json.loads(result.stdout), reader.review(first, last, 100, POSTED)
                )
            else:
                self.assertNotEqual(result.returncode, 0)
                self.assertFalse(result.stdout)
                self.assertEqual(result.stderr.strip(), b"Invalid price evidence")
