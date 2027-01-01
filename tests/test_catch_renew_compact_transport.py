"""Offline checks for optional continuous gzip on public full and compact streams."""

import gzip
import io
import unittest
from email.message import Message
from itertools import cycle
from unittest.mock import patch

from tools import offerwatch_renew_bulletin as api
from tools import offerwatch_renew_compact_codec as codec
from tools import offerwatch_renew_compact_transport as transport
from tools import offerwatch_renew_switchboard as client
from tools import offerwatch_renew_switchboard_server as hub
from tools.offerwatch_renew_watchlist import Item


class Parts(io.BytesIO):
    """Like an HTTP response, only return what this socket read made available."""

    def __init__(self, raw, sizes):
        super().__init__(raw)
        self.sizes = cycle(sizes)

    def read1(self, n):
        return super().read1(min(n, next(self.sizes)))


class Capture(io.BytesIO):
    def close(self):
        if not self.closed:
            self.finished = self.getvalue()
        super().close()


def stream(*messages):
    # A persistent connection has no final gzip trailer while the store is open.
    raw = io.BytesIO()
    writer = transport.Writer(raw)
    for msg in messages:
        writer.write(msg)
        writer.flush()
    return raw.getvalue()


def catalog(n):
    items = {
        k: Item(
            k,
            f"CL-{k:04d}",
            120000,
            95000 - k,
            5000,
            True,
            95000 - k,
            1800000100,
            1800001000,
        )
        for k in range(1, n + 1)
    }
    return api.Page(1800000120, items, None, False)


class TestCompactTransport(unittest.TestCase):
    def test_live_flush_and_final_trailer(self):
        target = Capture()
        writer = transport.Writer(target)
        packets = (hub.BEAT, hub.HOLD, codec.full(1, catalog(0)))
        decoded = codec.Decoder()
        reader = transport.Reader(io.BytesIO())
        for packet, expected in zip(packets, ("beat", "hold", catalog(0)), strict=True):
            self.assertEqual(writer.write(packet), len(packet))
            writer.flush()
            old = reader.response.tell()
            reader.response = io.BytesIO(target.getvalue())
            reader.response.seek(old)
            self.assertEqual(decoded.read(reader), expected)
            self.assertFalse(writer.closed)
        writer.close()
        self.assertTrue(writer.closed)
        self.assertEqual(gzip.decompress(target.finished), b"".join(packets))

    def test_close_twice_preserves_finished_stream(self):
        target = Capture()
        writer = transport.Writer(target)
        writer.write(hub.HOLD)
        writer.close()
        first = target.finished
        writer.close()
        self.assertEqual(first, target.finished)
        self.assertEqual(gzip.decompress(first), hub.HOLD)

    def test_peer_closed_during_finish(self):
        class Fault(io.BytesIO):
            def write(self, data):
                raise BrokenPipeError

        writer = transport.Writer(Fault())
        writer.close()
        self.assertTrue(writer.closed)

    def test_fragmented_or_combined_frames_at_catalog_limit(self):
        large = catalog(1000)
        rows = large.items.copy()
        rows[7] = rows[7]._replace(stock=False)
        del rows[1000]
        changed = api.Page(1800000121, rows, None, False)
        messages = [
            codec.full(1, large),
            hub.BEAT,
            codec.delta(2, changed, 1, large),
            hub.HOLD,
            codec.full(3, catalog(0)._replace(at=1800000122)),
        ]
        payload = stream(*messages)
        self.assertGreater(len(messages[0]), 8 * 8192)
        for sizes in [(1,), (2, 7, 15, 1, 3, 8192), (8192,)]:
            with self.subTest(sizes=sizes):
                reader = transport.Reader(Parts(payload, sizes))
                decoder = codec.Decoder()
                for expected in (
                    large,
                    "beat",
                    changed,
                    "hold",
                    catalog(0)._replace(at=1800000122),
                ):
                    self.assertEqual(decoder.read(reader), expected)
                with self.assertRaises(ConnectionError):
                    decoder.read(reader)
        original = transport.Reader(
            Parts(stream(hub.encode(large), hub.HOLD, hub.BEAT), (1, 47, 8192))
        )
        self.assertEqual(client.frame(original), large)
        self.assertEqual(client.frame(original), "hold")
        self.assertEqual(client.frame(original), "beat")

    def test_hold_invalidates_previous_even_at_same_second(self):
        before, after = catalog(5), catalog(3)
        raw = stream(
            codec.full(1, before),
            hub.HOLD,
            codec.delta(2, after, 1, before),
            codec.full(3, after),
        )
        reader = transport.Reader(io.BytesIO(raw))
        decoder = codec.Decoder()
        self.assertEqual(decoder.read(reader), before)
        self.assertEqual(decoder.read(reader), "hold")
        self.assertIsNone(decoder.page)
        with self.assertRaises(ValueError):
            decoder.read(reader)
        self.assertTrue(decoder.failed)
        # A fresh frame does not silently repair a rejected HTTP response.
        with self.assertRaises(ValueError):
            decoder.read(reader)

    def test_truncated_or_damaged_stream_is_not_a_frame(self):
        valid = gzip.compress(hub.BEAT)
        bad_crc = bytearray(valid)
        bad_crc[-8] ^= 1
        for raw in (
            b"",
            valid[:3],
            stream(codec.full(1, catalog(1000)))[:47],
            b"invalid",
            bytes(bad_crc),
            valid + valid,
            gzip.compress(b"data: []\n"),
            gzip.compress(hub.BEAT[:-1]),
        ):
            with self.subTest(prefix=raw[:8], length=len(raw)):
                d = codec.Decoder()
                with self.assertRaises((ValueError, ConnectionError)):
                    d.read(transport.Reader(io.BytesIO(raw)))
                self.assertTrue(d.failed)

    def test_limit_and_newline_boundaries(self):
        data = b"x" * 8191 + b"\nab\n" + b"y" * 8192 + b"\n"
        reader = transport.Reader(Parts(stream(data), (1, 25, 8192)))
        for n in (0, -1, api.MAX_BYTES + 9):
            with self.assertRaises(ValueError):
                reader.readline(n)
        self.assertEqual(reader.readline(8191), b"x" * 8191)
        self.assertEqual(reader.readline(1), b"\n")
        self.assertEqual(reader.readline(1), b"a")
        self.assertEqual(reader.readline(2), b"b\n")
        self.assertEqual(reader.readline(api.MAX_BYTES + 8), b"y" * 8192 + b"\n")

    def test_both_compressed_input_and_decoded_line_are_bounded(self):
        # A legal gzip filename contributes wire bytes with no decompressed text.
        simple = gzip.compress(hub.BEAT, mtime=0)
        prefix = (
            simple[:3]
            + b"\x08"
            + simple[4:10]
            + b"a" * (2 * api.MAX_BYTES + 128)
            + b"\x00"
        )
        source = io.BytesIO(prefix + simple[10:])
        with self.assertRaises(ValueError):
            transport.Reader(source).readline(20)
        self.assertGreater(source.tell(), 2 * api.MAX_BYTES)
        huge = stream(b"data: " + b" " * api.MAX_BYTES * 4 + b"\n\n")
        reader = transport.Reader(io.BytesIO(huge))
        with self.assertRaises(ValueError):
            codec.Decoder().read(reader)
        self.assertLessEqual(len(reader.buf), 8192)

    def test_encoding_negotiation_and_cleanup(self):
        for encoding, quiet, whole in [
            (None, False, False),
            ("identity", True, True),
            ("gzip", True, False),
            ("gzip", False, True),
        ]:
            with self.subTest(encoding=encoding, quiet=quiet, whole=whole):
                packet = hub.encode(catalog(2)) if whole else codec.full(1, catalog(2))
                data = stream(packet) if encoding == "gzip" else packet
                response = self.response(data, encoding)
                with patch.object(
                    transport.http.client, "HTTPSConnection"
                ) as constructor:
                    conn = constructor.return_value
                    conn.getresponse.return_value = response
                    with transport.response(
                        "https://shop.invalid", quiet, whole
                    ) as reader:
                        self.assertEqual(
                            isinstance(reader, transport.Reader), encoding == "gzip"
                        )
                        page = (
                            client.frame(reader)
                            if whole
                            else codec.Decoder().read(reader)
                        )
                        self.assertEqual(page, catalog(2))
                    self.assertEqual(
                        constructor.call_args.kwargs["timeout"], 35 if quiet else 6
                    )
                    self.assertEqual(
                        conn.request.call_args.args,
                        ("GET", hub.STREAM if whole else codec.PATH),
                    )
                    self.assertEqual(
                        conn.request.call_args.kwargs["headers"]["Accept-Encoding"],
                        "gzip",
                    )
                    self.assertTrue(response.closed)
                    conn.close.assert_called_once()

    @staticmethod
    def response(data, encoding):
        reply = io.BytesIO(data)
        reply.status = 200
        reply.headers = Message()
        reply.headers["Content-Type"] = "text/event-stream; charset=utf-8"
        reply.headers["Cache-Control"] = "no-store"
        if encoding:
            reply.headers["Content-Encoding"] = encoding
        reply.getheader = reply.headers.get
        return reply

    def test_bad_encoding_or_private_response_refused(self):
        for encoding, private in [
            ("br", False),
            ("gzip, identity", False),
            ("gzip", True),
        ]:
            with self.subTest(encoding=encoding, private=private):
                reply = self.response(b"", encoding)
                if private:
                    reply.headers["Set-Cookie"] = "x"
                with patch.object(
                    transport.http.client, "HTTPSConnection"
                ) as constructor:
                    conn = constructor.return_value
                    conn.getresponse.return_value = reply
                    with (
                        self.assertRaises(ValueError),
                        transport.response("https://shop.invalid", False, False),
                    ):
                        self.fail("unexpected reader")
                    self.assertTrue(reply.closed)
                    conn.close.assert_called_once()
