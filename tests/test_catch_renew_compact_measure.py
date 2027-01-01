"""Independent wire accounting for the public JSONL comparison command."""

import io
import json
import unittest
import zlib
from contextlib import redirect_stderr, redirect_stdout
from itertools import repeat
from types import SimpleNamespace
from unittest.mock import patch

from tools import offerwatch_renew_compact_measure as meter

AT = 1800000123
SECRET = "LOCAL-SKU-ONLY"
MODES = ("whole", "compact", "whole_gzip", "compact_gzip")


def item(i, price=93217):
    return [i, f"{SECRET}-{i}", 131337, price, 5000, True, price, AT - 1, AT + 100]


def public(offset, items, next_at=None):
    return {"v": 1, "at": AT + offset, "items": items, "next": next_at, "more": False}


def line(obj):
    return json.dumps(obj, separators=(",", ":")).encode("ascii")


def sse(obj):
    return b"data: " + line(obj) + b"\n\n"


def fixture():
    a, b, c = item(1), item(2), item(3)
    lower = item(2, 89123)
    data = [
        public(0, [a, b, c]),
        public(0, [a, lower, c]),
        public(2, [a, c], AT + 15),
        public(3, [a, c]),
        public(4, []),
    ]
    # Deliberately spell out every expected patch and transition. Last empty
    # state should be smaller as a whole array than a list of deleted IDs.
    patches = {
        2: [2, 2, AT, None, 1, [], [lower]],
        3: [2, 3, AT + 2, AT + 15, 2, [2], []],
        4: [2, 4, AT + 3, None, 3, [], []],
    }
    return data, patches


def expected(data, patches, starts):
    all_bytes = dict.fromkeys(MODES, 0)
    initial = all_bytes.copy()
    whole_frames = 0
    for seq, row in enumerate(data, 1):
        if seq in starts:
            streams = {
                k: zlib.compressobj(level=6, wbits=31) for k in ("whole", "compact")
            }
        if seq in starts or seq not in patches:
            whole_frames += 1
            compact = [1, seq, row["at"], row["next"], row["items"]]
        else:
            compact = patches[seq]
        frames = {"whole": sse(row), "compact": sse(compact)}
        for k, z in streams.items():
            # Only bytes required to deliver the event, excluding final trailer.
            frames[k + "_gzip"] = z.compress(frames[k]) + z.flush(zlib.Z_SYNC_FLUSH)
        for k, payload in frames.items():
            all_bytes[k] += len(payload)
            if seq in starts:
                initial[k] += len(payload)
    return {
        "observations": len(data),
        "connections": len(starts),
        "whole_frames_in_compact": whole_frames,
        "event_bytes": all_bytes,
        "initial_bytes": initial,
        "smallest_event_body": min(all_bytes, key=all_bytes.get),
        "zlib": zlib.ZLIB_RUNTIME_VERSION,
    }


def cli(raw, *extra):
    stdout, stderr = io.StringIO(), io.StringIO()
    with (
        patch.object(meter.sys, "argv", ["OfferWatch.zip", "compare", *extra]),
        patch.object(meter.sys, "stdin", SimpleNamespace(buffer=io.BytesIO(raw))),
        patch("socket.socket", side_effect=AssertionError("unexpected network access")),
        redirect_stdout(stdout),
        redirect_stderr(stderr),
    ):
        status = meter.main()
    return status, stdout.getvalue(), stderr.getvalue()


class Compare(unittest.TestCase):
    def test_patches_restart_dictionary_and_partial_final_block(self):
        rows, patches = fixture()
        # Use pretty spacing and CRLF on input. Wire costs refer to canonical data.
        raw = b"\r\n".join(json.dumps(v).encode() for v in rows)
        for interval, starts in [
            (0, {1}),
            (1, {1, 2, 3, 4, 5}),
            (2, {1, 3, 5}),
            (3, {1, 4}),
            (5, {1}),
            (10000, {1}),
        ]:
            with self.subTest(interval=interval):
                status, out, err = cli(raw, "--restart", str(interval))
                self.assertEqual((status, err), (0, ""))
                self.assertEqual(len(out.splitlines()), 1)
                self.assertEqual(json.loads(out), expected(rows, patches, starts))
                for hidden in (SECRET, str(AT), "89123", "131337", "93217"):
                    self.assertNotIn(hidden, out)

    def test_untrusted_lines_report_no_data_or_partial_summary(self):
        rows, _ = fixture()
        a = line(rows[0])
        partial = line(public(1, [item(i + 1) for i in range(300)]) | {"more": True})
        self.assertTrue(meter.api.parse(partial, meter.api.BULLETIN).more)
        for bad in [
            b"",
            b"  ",
            b"{",
            b"\x80",
            b"[" * 1500,
            a.replace(b'"v":1', b'"v":1,"v":1'),
            line(rows[0] | {"budget": "do-not-reveal"}),
            partial,
            line(public(-1, [item(1)])),
            line(public(100, [item(1)])),
            line(public(1, [item(1), item(1)])),
            line(public(1, [item(2), item(1)])),
            line(public(1, [item(1)[:-1]])),
        ]:
            status, out, err = cli(
                a + b"\n" + a + b"\n" + bad + b"\n", "--restart", "2"
            )
            self.assertEqual((status, out), (2, ""))
            self.assertIn("Check input", err)
            for hidden in (SECRET, "do-not-reveal", "Traceback", str(AT)):
                self.assertNotIn(hidden, err)

    def test_event_count_boundaries(self):
        p = meter.api.Page(AT, {}, None, False)
        for n in [0, 1, meter.MAX_EVENTS + 1]:
            with self.assertRaises(ValueError):
                meter.compare(repeat(p, n))
        result = meter.compare(repeat(p, 10000))
        self.assertEqual(result["observations"], 10000)
        self.assertEqual(result["whole_frames_in_compact"], 10000)
        self.assertEqual(result["connections"], 1)

    def test_byte_limit_is_cumulative_and_includes_line_feeds(self):
        maximum = meter.api.MAX_BYTES
        raw = line(public(0, []))
        self.assertEqual(maximum, 256 * 1024)
        self.assertEqual(meter.MAX_INPUT, 32 * 1024 * 1024)
        for ending in (b"", b"\n"):
            self.assertEqual(
                len(list(meter.pages(io.BytesIO(raw.ljust(maximum) + ending)))), 1
            )
            with self.assertRaises(ValueError):
                list(meter.pages(io.BytesIO(raw.ljust(maximum + 1) + ending)))

        class Reader:
            def __init__(self, last):
                self.parts = iter([raw.ljust(maximum - 1) + b"\n"] * 127 + [last])

            def readline(self, limit):
                if limit != maximum + 2:
                    raise AssertionError("input read must be bounded")
                return next(self.parts, b"")

        self.assertEqual(len(list(meter.pages(Reader(raw.ljust(maximum))))), 128)
        with self.assertRaises(ValueError):
            list(meter.pages(Reader(raw.ljust(maximum) + b"\n")))

    def test_restart_rejects_invalid_type_and_range(self):
        for invalid in (-1, 10001, True, 1.0, None):
            with self.assertRaises(ValueError):
                meter.compare([meter.api.Page(AT, {}, None, False)] * 2, invalid)
        for value in ("-1", "10001"):
            self.assertEqual(cli(b"x", "--restart", value)[:2], (2, ""))

    def test_sample_mode_never_uses_input(self):
        code, out, err = cli(b"unreadable", "--sample", "10", "--restart", "8")
        self.assertEqual((code, err), (0, ""))
        result = json.loads(out)
        self.assertEqual(result["observations"], 60)
        self.assertEqual(result["connections"], 8)
        self.assertEqual(result["whole_frames_in_compact"], 8)
        self.assertNotIn("CL-", out)
        self.assertLess(
            result["event_bytes"]["compact"], result["event_bytes"]["whole"]
        )
        first = next(meter.samples(1000))
        self.assertEqual(len(next(meter.pages(io.BytesIO(first))).items), 1000)
