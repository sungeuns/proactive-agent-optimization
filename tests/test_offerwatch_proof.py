"""Offline checks for seller observation time versus message receipt time."""

import json
import subprocess
import sys
import unittest
from itertools import combinations_with_replacement

from docs.downloads import offerwatch_proof as proof

DEFAULT = {"item": 10, "confirmed_ms": 1000, "end_ms": 3000, "ttl_ms": 450}


def compare(events, **options):
    return proof.compare(**{**DEFAULT, **options, "events": events})


def expected(end, arrival, advancing, seller):
    return {
        "end": end,
        "arrival": arrival,
        "advancing": advancing,
        "html": seller,
        "json": seller,
    }


def series(stamps):
    return [[1100 + i * 250, 1, stamp, []] for i, stamp in enumerate(stamps)]


def cli(mode, raw=b""):
    return subprocess.run(
        [sys.executable, "-I", "-B", "-S", proof.__file__, mode],
        input=raw,
        capture_output=True,
        check=False,
        timeout=10,
    )


class DisplayTests(unittest.TestCase):
    def test_silence_exclusive_deadline_and_no_reopen(self):
        empty = expected(3000, 1450, 1450, 1450)
        self.assertEqual(compare([]), empty)
        self.assertEqual(compare([[1450, 1, 1450, []]]), empty)
        self.assertEqual(
            compare([[1449, 1, 1449, []]]), expected(3000, 1899, 1899, 1899)
        )
        for kind in proof.MODES:
            d = proof.Display(kind, **DEFAULT)
            original = d.until
            packet = proof.encode("html" if kind == "html" else "json", 1, original, [])
            self.assertEqual(d.read(original, packet), original)
            self.assertEqual(d.read(original + 200, packet), original)
            self.assertEqual(d.read(original + 201, "malformed"), original)

    def test_compare_validates_entire_trace_even_after_closure(self):
        for final in (
            [3100, 1, 3100, []],
            [3100, 2, 1098, []],
            [3100, 2, 3100, [[11, 0]]],
        ):
            with self.subTest(final=final), self.assertRaises(ValueError):
                compare([[1100, 2, 1099, []], final])
        self.assertEqual(
            compare([[1100, 2, 1099, [[10, 0]]], [3100, 2, 3100, [[10, 0]]]]),
            dict.fromkeys(proof.MODES, 1100),
        )

    def test_replay_queue_fresh_and_untrusted_restamping(self):
        queued = series([1100, 1200, 1300, 1400, 1500])
        repeated = series([1100] * 5)
        self.assertEqual(compare(repeated), expected(3000, 2550, 1550, 1550))
        self.assertEqual(compare(queued), expected(3000, 2550, 2550, 1750))
        # An intermediary falsely replacing checked_ms with receipt time can make
        # identical old data look just like genuinely fresh seller checks.
        restamped = [[seen, rev, seen, cuts] for seen, rev, _, cuts in repeated]
        self.assertEqual(restamped, series([1100, 1350, 1600, 1850, 2100]))
        self.assertEqual(compare(restamped), expected(3000, 2550, 2550, 2550))

    def test_withdrawal_and_cuts_use_item_and_seconds(self):
        self.assertEqual(
            compare([[1100, 2, 1099, [[10, 0]]], [1300, 2, 1299, [[10, 0]]]]),
            expected(1100, 1100, 1100, 1100),
        )
        for target, closes in ((1, 1100), (2, 2000), (3, 3000), (5, 3000)):
            rows = [[9, 0], [10, target], [11, 0]]
            self.assertEqual(
                compare([[1100, 2, 1099, rows]], ttl_ms=4000),
                dict.fromkeys(proof.MODES, closes),
            )
        self.assertEqual(
            compare([[1100, 2, 1099, [[11, 0]]]]),
            expected(3000, 1550, 1550, 1549),
        )
        self.assertEqual(
            compare(
                [
                    [1100, 2, 1099, [[10, 2]]],
                    [1500, 2, 1499, [[10, 2]]],
                    [1850, 2, 1850, [[10, 2]]],
                ]
            ),
            dict.fromkeys(proof.MODES, 2000),
        )

    def test_tied_receipts_repeated_checks_and_revision_order(self):
        self.assertEqual(
            compare([[1100, 1, 1098, []], [1100, 1, 1098, []], [1100, 2, 1099, []]]),
            expected(3000, 1550, 1550, 1549),
        )
        for events in (
            [[1100, 1, 1100, []], [1099, 1, 1099, []]],
            [[1100, 1, 1101, []]],
            [[1100, 1, 1099, []], [1150, 1, 1098, []]],
            [[1100, 1, 1099, []], [1150, 2, 1099, []]],
            [[1100, 2, 1099, []], [1150, 1, 1100, []]],
            [[1100, 2, 1099, []], [1150, 2, 1100, [[11, 0]]]],
            [[1100, 2, 1099, [[11, 0]]], [1150, 2, 1099, []]],
        ):
            with self.subTest(events=events), self.assertRaises(ValueError):
                compare(events)

    def test_canonical_encodings(self):
        for checked in (1, 1000, 1798781939001, proof.MAX):
            fields = [2, checked, [[1, 0], [2147483647, 4102444800]]]
            for kind in ("html", "json"):
                self.assertEqual(
                    proof.decode(kind, proof.encode(kind, *fields)), fields
                )
        raw = proof.encode("html", 2, 1234, [[10, 0]])
        self.assertEqual(
            raw,
            '<time datetime="1970-01-01T00:00:01.234Z" data-rev="2" data-cuts="[[10,0]]"></time>',
        )
        for kind, packet in (
            ("html", raw + raw),
            ("html", raw.replace("234Z", "2349Z")),
            ("html", raw.replace("1970-01", "1970-13")),
            ("html", raw.replace("234Z", "234")),
            ("html", raw.replace('rev="2"', 'rev="1"')),
            ("json", "[1, 1000, []]"),
            ("json", "[1,1000,{}]"),
            ("json", "[1,1000,[]] " * 6000),
            ("xml", "[1,1000,[]]"),
        ):
            with (
                self.subTest(kind=kind, size=len(packet)),
                self.assertRaises(ValueError),
            ):
                proof.decode(kind, packet)

    def test_unknown_or_partial_input(self):
        for event in (
            [1100, 0, 1090, []],
            [1100, 3, 1090, []],
            [1100, True, 1090, []],
            [1100, 1, 1090, [[10, 0]]],
            [1100, 1, 0, []],
            [1100, 1, True, []],
            [1100, 2, 1090, [[10, 1], [10, 0]]],
            [1100, 2, 1090, [[11, 0], [10, 0]]],
            [1100, 2, 1090, [[10, -1]]],
            [1100, 2, 1090, [[10, False]]],
            [1100, 2, 1090, [[10, 4102444801]]],
            [1100, 2, 1090, [[0, 0]]],
            [1100, 2, 1090, [[i, 0] for i in range(1, 1002)]],
            [1100, 2, 1090],
        ):
            with self.assertRaises(ValueError):
                compare([event])
        with self.assertRaises(ValueError):
            compare([[1000, 1, 1000, []]] * 10001)
        for field, value in (
            ("ttl_ms", 0),
            ("ttl_ms", 86400001),
            ("item", False),
            ("confirmed_ms", 0),
            ("end_ms", 1000),
        ):
            with self.assertRaises(ValueError):
                compare([], **{field: value})

    def test_seller_deadline_for_bounded_histories(self):
        # A reference clock updated only while the original alert is visible.
        for stamps in combinations_with_replacement(range(1000, 1651, 100), 4):
            events = [[1100 + i * 200, 1, stamp, []] for i, stamp in enumerate(stamps)]
            if any(seen < stamp for seen, _, stamp, _ in events):
                continue
            deadline = 1450
            for seen, _, checked, _ in events:
                if seen >= deadline:
                    break
                deadline = max(seen, checked + 450)
            result = compare(events)
            self.assertEqual(result["json"], deadline)
            self.assertEqual(result["html"], deadline)
            self.assertLessEqual(deadline, result["advancing"])
            self.assertLessEqual(result["advancing"], result["arrival"])


class CommandTests(unittest.TestCase):
    def test_demo_and_compare(self):
        result = cli("demo")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            json.loads(result.stdout),
            {
                "repeated": expected(3000, 2550, 1550, 1550),
                "queued": expected(3000, 2550, 2550, 1750),
                "current": expected(3000, 2550, 2550, 2550),
            },
        )
        raw = json.dumps({**DEFAULT, "events": [[1100, 2, 1099, [[10, 0]]]]}).encode()
        result = cli("compare", raw.ljust(1048576))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), dict.fromkeys(proof.MODES, 1100))

    def test_invalid_cli_input_closes(self):
        valid = json.dumps({**DEFAULT, "events": []}).encode()
        for raw in (
            b"\xff",
            b"{}",
            b"[]",
            b'{"item":10,' + valid[1:],
            b'{"extra":true,' + valid[1:],
            valid.ljust(1048577),
            json.dumps(
                {**DEFAULT, "events": [[1100, 1, 1099, []], [1200, 2, 1099, []]]}
            ).encode(),
        ):
            result = cli("compare", raw)
            self.assertEqual(result.returncode, 2, result.stderr)
            self.assertEqual(
                json.loads(result.stdout),
                {"decision": "close", "error": "invalid_input"},
            )
