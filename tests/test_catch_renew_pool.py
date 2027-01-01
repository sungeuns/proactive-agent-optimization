import io
import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from optional import catch_renew_pool as pool
from optional import catch_renew_pool_http as http
from optional import catch_renew_pool_kit as kit
from tools import offerwatch_renew_pool_frame as frame


class PoolTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.offers = pool.lab.offers("first")
        cls.events = pool.lab.events(cls.offers)
        cls.frames = http.frames(cls.events)
        cls.zero = [cls.frames[0][2][k] for k in http.SKU]

    def test_two_public_formats_reject_partial_and_hidden_changes(self):
        for fmt in http.FORMATS:
            row = http.render(0, 1, self.zero, fmt)
            first = http.merge({}, row, fmt)
            self.assertEqual(first["products"], self.zero)
            v = self.zero[0] | {"price": 89990}
            self.assertEqual(
                http.merge(first, http.render(1, 2, [v], fmt), fmt)["products"][0], v
            )
            for base, rev, items in [
                (0, 1, self.zero),
                (0, 2, [v]),
                (2, 3, [v]),
                (1, 5, [v]),
                (1, 2, [v, v]),
                (1, 2, [v | {"price": 0}]),
            ]:
                with self.assertRaises(ValueError):
                    http.merge(first, http.render(base, rev, items, fmt), fmt)
            for item in [row + b" ", row.replace(b"RP-01", b"RP-11")]:
                with self.assertRaises(ValueError):
                    http.merge({}, item, fmt)

    def test_sparse_and_missing_revisions(self):
        for n in (1, 2, 3, 4):
            res = http.respond(
                self.frames[n],
                False,
                http.request("json", "changes", "prices", None, 1),
            )
            base, rev, _ = http.parse(res.split(b"\r\n\r\n")[1], "json")
            self.assertEqual(base, 1 if n <= 2 else 0)
            self.assertEqual(rev, n + 1)
        pkt = http.request("html", "changes", "prices", None, 4)
        self.assertTrue(
            http.respond(self.frames[3], False, pkt).startswith(b"HTTP/1.1 204")
        )
        self.assertTrue(
            http.respond(self.frames[3], True, pkt).startswith(b"HTTP/1.1 503")
        )
        self.assertEqual(
            pkt, b"GET /prices.html?since=4 HTTP/1.1\r\nHost: demo\r\n\r\n"
        )

    def test_frozen_receipts_and_accounts(self):
        rows = pool.audit()
        self.assertEqual(len(rows), 40)
        self.assertEqual(sum(r["gets"] for r in rows), 195840)
        self.assertEqual(
            sum(r["gets"] for r in rows), sum(sum(r["codes"].values()) for r in rows)
        )
        first = rows[0]
        with self.assertRaises(ValueError):
            pool.trial(first | {"bodyBytes": 1}, self.offers)
        truth = pool.truth(self.offers)
        self.assertEqual(len(truth), 600)
        self.assertTrue(all(int(w[-2:]) < 60 for w in truth))
        self.assertEqual(len({p["sku"] for p in truth.values() if pool.short(p)}), 6)

    def test_clock_edges_and_all_start_times(self):
        event = {"start": 1451, "until": 2000}
        self.assertIsNone(pool.candidate_at(event, "outage", 500))
        self.assertEqual(pool.candidate_at(event, "clean", 500), 1500)
        self.assertEqual(pool.candidate_at(event | {"until": 2001}, "outage", 50), 2000)
        data = json.loads(pool.OUT.read_bytes())
        for t in data["trials"]:
            for scene in http.SCENARIOS:
                for step in (50, 500):
                    x = pool.phases(t["offers"], scene, step)
                    self.assertEqual(x, t["shortByDelayMs"][f"{scene}-{step}"])
                    self.assertGreaterEqual(x["0"]["min"], x["100"]["min"])
                    if scene == "outage":
                        self.assertEqual(x["250"]["sum"], step * 2)

    def test_indexed_reordering_reload_and_gaps(self):
        initial = {"shop": "demo", "revision": 1, "products": self.zero}
        start = frame.encode(None, initial)
        second = initial | {
            "revision": 2,
            "products": [
                self.zero[0]
                | {"price": 10**8, "available": False, "until": 1_798_588_800_000},
                *self.zero[1:],
            ],
        }
        delta = frame.encode(initial, second)
        changed = second | {"revision": 4, "products": self.zero[1:]}
        full = frame.encode(second, changed)
        self.assertEqual(frame.decode(None, full), changed)
        self.assertEqual(frame.decode(frame.decode(None, start), delta), second)
        self.assertLess(len(delta), len(start))
        for base, packet in [
            (initial, start),
            (None, delta),
            (changed, delta),
            (initial, delta + b"\0"),
            (None, b"\x80" * 10),
            (None, b"\x80\0" + start[1:]),
        ]:
            with self.assertRaises(ValueError):
                frame.decode(base, packet)
        for end in range(len(start)):
            with self.assertRaises(ValueError):
                frame.decode(None, start[:end])
        for value in (-1, 2**63, False, 0.0):
            with self.assertRaises(ValueError):
                frame.number(value)
        for rev in (0, 1, 2**63):
            with self.assertRaises(ValueError):
                frame.encode(initial, second | {"revision": rev})

    def test_indexed_roundtrip_across_size_boundaries(self):
        baseline = None
        for i, n in enumerate((1, 127, 128, 129, 16_383, 16_384, 2**32, 2**62 - 1), 1):
            snapshot = {
                "shop": "demo",
                "revision": i,
                "products": [
                    {
                        "sku": f"RP-{k:03}",
                        "price": n,
                        "until": n,
                        "available": k % 2 == 0,
                    }
                    for k in range(130)
                ],
            }
            data = frame.encode(baseline, snapshot)
            baseline = frame.decode(baseline, data)
            self.assertEqual(snapshot, baseline)

    def test_standalone_public_and_private_replay(self):
        raw = kit.bundle()
        with (
            zipfile.ZipFile(io.BytesIO(raw)) as z,
            tempfile.TemporaryDirectory() as tmp,
        ):
            self.assertIsNone(z.testzip())
            self.assertNotIn(b'"cap"', z.read("frames.json"))
            z.extractall(tmp)
            cmd = [sys.executable, "-B", "-I", "-S", "replay.py"]

            def score():
                lines = subprocess.check_output(cmd, cwd=tmp, text=True).splitlines()
                return [json.loads(line)["candidates"] for line in lines]

            self.assertEqual(score(), [480, 600, 480, 540])
            (Path(tmp) / "watches.json").write_bytes(b"[]")
            self.assertEqual(score(), [0] * 4)
