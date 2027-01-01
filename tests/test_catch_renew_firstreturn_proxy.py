import base64
import unittest
import zlib
from copy import deepcopy

from optional import catch_renew_firstreturn_proxy as transport


class Transport(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = transport.read(False)
        cls.all = transport.frozen()
        cls.primary = cls.all["continuous"]
        cls.shifts = cls.all["idle_500ms"]
        cls.full = cls.doc["trials"][0]
        cls.broken = next(t for t in cls.doc["trials"] if t["cut"])

    def verify(self, row, k, retry=False, mutate=None):
        rec = deepcopy(row["retry" if retry else "origin"]["records"][k])
        body = base64.b64decode(self.doc["payloads"][rec["body"]])
        offset = rec["offset"]
        if mutate:
            mutate(rec)
        return transport.verify_response(
            rec,
            k,
            transport.live.lines(row["rank"]),
            [0] * 101,
            offset,
            row["cut"] and not retry,
            body,
        )

    def test_replicates(self):
        self.assertEqual(
            [self.primary["observations"], self.shifts["observations"]], [48, 12]
        )
        self.assertEqual(self.primary["attempts"] + self.shifts["attempts"], 1140)
        for stats in self.primary["modes"].values():
            self.assertEqual(stats["lines"], 48 * 101)
        self.assertEqual(self.primary["forced_cuts"], 120)

    def test_not_just_buffering(self):
        r = self.primary["modes"]
        for m in ("default", "off", "proxyGzipOffBuffer", "gzip1", "directGzip1"):
            self.assertEqual(r[m]["watch"]["50"], 48)
        for m in ("directGzip", "proxyGzip", "gzip"):
            self.assertEqual(r[m]["watch"]["350"], 22)
        self.assertLess(
            r["proxyGzip"]["median_framed_bytes"],
            r["proxyGzipOffBuffer"]["median_framed_bytes"],
        )
        self.assertEqual(r["proxyGzip"]["p95_us"], 615341)
        self.assertEqual(r["proxyGzipOffBuffer"]["p95_us"], 3434)

    def test_idle_interest_differs_from_catalog(self):
        d = self.shifts["modes"]
        self.assertLess(d["gzip5"]["p95_us"], 50000)
        self.assertEqual(d["gzip5"]["watch"]["350"], 4)
        self.assertEqual(self.all["watch_pairs_350ms"]["gzip5"]["lost"], 8)
        self.assertEqual(d["timer20ms"]["watch"]["50"], 12)
        self.assertEqual(self.all["watch_pairs_350ms"]["timer20ms"]["both"], 12)

    def test_only_resume_parsed_rows(self):
        for mode, n in (
            ("gzip", 0),
            ("proxyGzip", 63),
            ("gzip20", 60),
            ("gzip5", 60),
            ("off", 63),
        ):
            self.assertEqual(self.verify(self.broken, mode), n)
            self.assertEqual(self.verify(self.broken, mode, True), 101 - n)
        with self.assertRaises(ValueError):
            self.verify(self.broken, "gzip5", True, lambda r: r.update(offset=63))

    def test_cuts_are_not_normal_responses(self):
        for m in transport.MODES:
            with self.assertRaises(ValueError):
                self.verify(self.broken, m, mutate=lambda r: r.update(complete=True))

    def test_validate_each_chunk_and_row(self):
        for fn in (
            lambda r: r.update(coding="identity"),
            lambda r: r.update(framed=r["framed"] - 1),
            lambda r: r["chunks"].pop(),
            lambda r: r["seen"].pop(),
            lambda r: r["seen"][0].__setitem__(1, r["publish"][0] - 1),
            lambda r: r["seen"][4].__setitem__(0, 4),
            lambda r: r["seen"][4].__setitem__(0, True),
            lambda r: r["publish"].reverse(),
            lambda r: r["writes"].pop(),
        ):
            with self.assertRaises(ValueError):
                self.verify(self.full, "gzip5", mutate=fn)

    def test_payload_identity(self):
        doc = {**self.doc, "payloads": dict(self.doc["payloads"])}
        doc["payloads"][next(iter(doc["payloads"]))] = ""
        with self.assertRaises(ValueError):
            transport.verify(doc, False)

    def test_first_wire_chunk_is_not_a_price(self):
        full = [r for r in self.doc["trials"] if not r["cut"]]
        self.assertEqual(len(full), 48)
        for row in full:
            r = row["origin"]["records"]["proxyGzipOffBuffer"]
            first, n = r["chunks"][0]
            self.assertEqual(n, 15)
            buf = base64.b64decode(self.doc["payloads"][r["body"]])[:n]
            self.assertLess(first, r["publish"][0])
            self.assertEqual(zlib.decompressobj(31).decompress(buf), b"")
            self.assertGreater(r["seen"][0][1], first)

    def test_strict_edges(self):
        self.assertEqual(
            transport.hist([49999, 50000, 200000, 350000]),
            {"50": 1, "200": 2, "350": 3},
        )
        self.assertEqual(transport.p95(range(1, 101)), 95)
