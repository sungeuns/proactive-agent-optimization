import base64
import random
import unittest
import zlib
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace

from tools.offerwatch_renew_pricecast_resume import Resume
from tools.offerwatch_renew_pricecast_stream import MODES, cast, fg, fields, stream


class Frames(unittest.TestCase):
    def setUp(self):
        self.m = fg.Market("shop", "Z", "G", tuple(f"S{i}" for i in range(64)), 20000)
        self.a = fg.Quote(self.m, 10, 1000, (100001, None, 100000) + (250000,) * 61)
        self.b = fg.Quote(self.m, 11, 1200, (100000, 5, None) + (250000,) * 61)

    def decode(self, frame, *, now=1200, prior=True):
        return cast.receive(self.m, frame, self.a if prior else None, now=now)

    def test_full_and_delta(self):
        self.assertEqual(self.decode(cast.event(self.a), prior=False), self.a)
        for mode, kind in [("full", "f"), ("json", "["), ("compact", "d")]:
            wire = cast.event(self.b, self.a, mode=mode)
            self.assertTrue(wire.startswith(("id:11\ndata:" + kind).encode()))
            self.assertEqual(self.decode(wire), self.b)
            with self.assertRaises(ValueError):
                self.decode(wire, prior=False)

    def test_random_streams(self):
        rng = random.Random(321)
        for n in [1, 2, 7, 16, 63, 64]:
            m = replace(self.m, codes=self.m.codes[:n])
            totals = [None] * n
            seq = []
            for i in range(80):
                for _ in range(rng.randrange(n + 1)):
                    totals[rng.randrange(n)] = rng.choice(
                        [1, 3000000000, None, 250000, rng.randrange(1, 3000000001)]
                    )
                seq.append(fg.Quote(m, i + 1, 100 + i * 15, tuple(totals)))
            for mode in MODES:
                decoder = zlib.decompressobj(31) if mode.startswith("zip") else None
                chunks = iter(stream(seq, mode))
                prior = None
                for q in seq:
                    packet = next(chunks)
                    if decoder:
                        packet = decoder.decompress(packet)
                    prior = cast.receive(m, packet, prior, now=q.at)
                    self.assertEqual(prior, q)
                if decoder:
                    self.assertEqual(decoder.decompress(next(chunks)), b"")
                    self.assertTrue(decoder.eof)
                self.assertEqual(list(chunks), [])
                self.assertEqual(
                    b"Content-Encoding: gzip" in fields(mode), bool(decoder)
                )

    def test_inputs_and_varints(self):
        for x in (0, 1, 127, 128, 65535, 6000000001, 253402300799999):
            raw = cast.varint(x)
            self.assertEqual(cast.take(raw, 0), (x, len(raw)))
        for x in (-1, True, 253402300800000, 1.0):
            with self.assertRaises(ValueError):
                cast.varint(x)
        for buf in (b"", b"\x80", b"\x80\x00", b"\xff" * 9, b"\xfe" * 6 + b"\x7f"):
            with self.assertRaises(ValueError):
                cast.take(buf, 0)
        for arm in ("no", True):
            with self.assertRaises(ValueError):
                list(stream([self.a], arm))
        with self.assertRaises(ValueError):
            list(stream([]))

    def test_order_and_freshness(self):
        for q in [
            self.a,
            replace(self.b, revision=9),
            replace(self.b, revision=12),
            replace(self.b, at=1000),
            replace(self.b, market=replace(self.m, zone="B")),
        ]:
            with self.assertRaises(ValueError):
                cast.event(q, self.a)
        w = cast.event(self.b, self.a)
        for t in (1199, 4200, True, 20000):
            with self.assertRaises(ValueError):
                self.decode(w, now=t)
        self.assertEqual(self.decode(w, now=4199), self.b)
        with self.assertRaises(ValueError):
            cast.receive(self.m, w, replace(self.a, at=998), now=1200)
        with self.assertRaises(ValueError):
            cast.receive(
                self.m,
                w,
                replace(self.a, totals=(100002,) + self.a.totals[1:]),
                now=1200,
            )

    def test_reject_malformed(self):
        w = cast.event(self.b, self.a)
        pkt = base64.b64decode(cast.WIRE.fullmatch(w)[2][1:])
        edited = [
            b"id:11\ndata:d" + base64.b64encode(part) + b"\n\n"
            for part in [
                pkt[:-1],
                pkt[:-1] + bytes([pkt[-1] ^ 1]),
                pkt[:2] + b"\xff" + pkt[3:],
                b"\x81\x00" + pkt[2:],
                b"",
            ]
        ]
        for raw in [
            cast.PING,
            w + w,
            w[:-1],
            w.replace(b"id:11", b"id:011"),
            w.replace(b"id:11", b"id:12"),
            w.replace(b"\n", b"\r\n"),
            b"x" * 32769,
            cast.event(self.b),
            *edited,
        ]:
            with self.assertRaises(ValueError):
                self.decode(raw)
        for x in [
            b"[]",
            b"[1,true,[]]",
            b"[false,1,[]]",
            b"[1,1,[[0,1],[0,2]]]",
            b"[1,1,[[2,1],[0,2]]]",
            b"[1,1,[[64,null]]]",
            b"[1,1,[[false,1]]]",
            b"[1,1,[[2,0]]]",
            b"[1,1,[[2,true]]]",
            b"[1,1,[[2,-12]]]",
            b"[" * 2000 + b"]" * 2000,
            b"[1, 2,[]]",
        ]:
            with self.assertRaises(ValueError):
                self.decode(b"id:11\ndata:" + x + b"\n\n")

    def test_snapshot_scope_and_gzip(self):
        raw = cast.event(self.a)
        with self.assertRaises(ValueError):
            cast.receive(replace(self.m, block="other"), raw, now=1100)
        for buf in (
            fg.payload(self.a) + fg.payload(self.a),
            fg.payload(self.a)[:-1],
            fg.pack(["x" * 25000]),
        ):
            with self.assertRaises(ValueError):
                self.decode(
                    b"id:10\ndata:s" + base64.b64encode(buf) + b"\n\n", prior=False
                )

    def test_recovery_once(self):
        token = object()
        saved = Resume(self.a, "S0", 100000, token)

        def recover(i):
            return saved.candidate(self.m, cast.event(self.b), token, now=1500)

        with ThreadPoolExecutor(max_workers=8) as pool:
            self.assertEqual(sum(pool.map(recover, range(32))), 1)

    def test_stale_anchor_and_new_grant(self):
        epoch = object()
        for t, who in [(4000, epoch), (1200, object()), (1199, epoch)]:
            saved = Resume(self.a, "S0", 100000, epoch)
            self.assertFalse(saved.candidate(self.m, cast.event(self.b), who, now=t))
            self.assertFalse(
                saved.candidate(self.m, cast.event(self.b), epoch, now=1500)
            )
