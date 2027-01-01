"""Boundary cases for complete retail observations, sequence custody and local ingestion."""

import os
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from optional.catch_kit import source_app
from tools import offerwatch_catch_source as src
from tools import offerwatch_catch_source_cli as app

wake = src.wake
AT = 1700000000
SERIES = "Store"


def observed(delta=0, fee=4000):
    return app.sample(AT + delta, fee)


class Source(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.public = self.root / "shop"
        self.marker = self.root / ".shop.origin"
        self.copy = self.root / "mirror"

    def send(self, raw=None):
        return src.publish(SERIES, self.public, raw or observed())

    def get(self, data, digest=None):
        return app.mirror(SERIES, self.copy, digest or src.stamp(data), data)

    def test_prices_and_original_timestamps(self):
        first = self.send()
        self.assertEqual(first["end"], AT)
        self.assertEqual(first["units"], 2)
        for i, f in enumerate((4000, 7000, 4000), 1):
            self.send(observed(i, f))
        records = [wake.decode(line) for line in self.public.read_bytes().splitlines()]
        self.assertEqual([row[3] for row in records], [AT + i for i in range(4)])
        self.assertEqual(records[1][-1], [])
        self.assertEqual(records[2][-1], [[AT + 2, [["BOOK", 102000]]]])
        self.assertEqual(records[3][-1], [[AT + 3, [["BOOK", 99000]]]])
        for f in self.public, self.marker:
            self.assertEqual(f.stat().st_mode & 0o777, 0o600)
            self.assertNotIn(b"WC-1", f.read_bytes())
        self.assertNotIn(b"KRW", self.public.read_bytes())

    def test_idempotent_at_same_second_only_identical_source(self):
        a = self.send()
        before = self.public.stat().st_ino
        self.assertEqual(self.send(), a | {"status": "unchanged"})
        self.assertEqual(self.public.stat().st_ino, before)
        self.assertRaises(ValueError, self.send, observed(0, 4001))
        self.assertRaises(ValueError, self.send, observed(-1))
        self.assertEqual(self.public.stat().st_ino, before)

    def test_no_restamp_or_future(self):
        with patch.object(wake, "millis", return_value=AT * 1000 + 123):
            self.assertRaises(ValueError, self.send, observed(1))
        self.assertFalse(self.marker.exists())
        self.assertEqual(self.send()["end"], AT)

    def test_mixed_clocks_cannot_advance(self):
        self.assertRaises(
            ValueError,
            self.send,
            observed().splitlines(True)[0]
            + observed().splitlines(True)[1]
            + observed(1).splitlines(True)[2],
        )

    def test_localized_time_tsv_and_quoted_unused_title(self):
        old = b"2023-11-14T22:13:20Z"
        new = b"2023-11-15T07:13:20+09:00"
        tsv = observed().replace(old, new).replace(b",", b"\t")
        self.assertEqual(src.parse(tsv), src.parse(observed()))
        title = (
            observed()
            .replace(b"id,", b"title,id,")
            .replace(b"BOOK,", b'"Some, book",BOOK,')
            .replace(b"PEN,", b"Ink,PEN,")
        )
        self.assertEqual(src.parse(title), src.parse(observed()))

    def test_timed_sale_only_within_window(self):
        period = b"2023-11-14T22:13:20Z/2023-11-14T22:13:40Z"

        def value(i):
            return observed(i).replace(
                b"95000 KRW,,,", b"95000 KRW,90000 KRW," + period + b","
            )

        self.assertEqual(src.parse(value(-1))[1]["BOOK"], 99000)
        self.assertEqual(src.parse(value(0))[1]["BOOK"], 94000)
        self.assertEqual(src.parse(value(19))[1]["BOOK"], 94000)
        self.assertRaises(ValueError, src.parse, value(20))
        self.assertEqual(src.parse(value(21))[1]["BOOK"], 99000)

    def test_profile_identity_and_total_validation(self):
        for pair in (
            (b"KR:::", b"US:::"),
            (b"KR:::4000 KRW", b""),
            (b"95000 KRW", b"0 KRW"),
            (b"95000 KRW", b"999999999999 KRW"),
            (b"WC-1", b""),
            (b"PEN", b"Book"),
            (b"PEN", b"BOOK"),
            (b"BOOK", b"book"),
            (b"in_stock", b"preorder"),
            (b"availability", b"stock"),
            (b"mpn", b"price"),
            (b"mpn", b"coupon"),
            (b"WC-2", b" WC-2"),
        ):
            with self.subTest(pair=pair), self.assertRaises(ValueError):
                self.send(observed().replace(*pair))
        self.assertFalse(self.public.exists())

    def test_missing_or_substituted_items(self):
        self.send()
        first = self.public.read_bytes()
        for data in (
            observed(1).replace(b"WC-1", b"WC-9"),
            b"".join(observed(1).splitlines(True)[:2]),
            observed(1).replace(b"PEN", b"NEW"),
        ):
            self.assertRaises(ValueError, self.send, data)
        self.assertEqual(first, self.public.read_bytes())

    def test_unavailable_breaks_claim_evidence(self):
        for i, fee in enumerate((7000, 4000, 4000)):
            raw = observed(i, fee)
            self.send(raw.replace(b"in_stock", b"out_of_stock", 1) if i == 1 else raw)
        body = self.public.read_bytes()
        self.assertIn(b'["BOOK",null]', body)
        db = self.root / "db"
        w = {"series": SERIES, "sku": "BOOK", "cap": 100000, "stop": AT + 60}
        wake.device.handle(db, ["arm", (AT - 1) * 1000], w)
        snap = wake.Snapshot(SERIES, AT + 2, body)
        self.assertEqual(
            wake.consume(db, snap, lambda: (AT + 2) * 1000 + 300)["status"], "waiting"
        )

    def test_no_candidate_from_late_delivery(self):
        self.send(observed(0, 7000))
        self.send(observed(1, 4000))
        db = self.root / "db"
        wake.device.handle(
            db,
            ["arm", (AT - 1) * 1000],
            {"series": SERIES, "sku": "BOOK", "cap": 100000, "stop": AT + 60},
        )
        snap = wake.Snapshot(SERIES, AT + 1, self.public.read_bytes())
        result = wake.consume(db, snap, lambda: (AT + 1) * 1000 + 1370)
        self.assertEqual(result["status"], "too_late")

    def test_mismatched_series_untracked_or_rewritten_history(self):
        self.send()
        self.assertRaises(ValueError, src.publish, "Other", self.public, observed(1))
        first = self.public.read_bytes()
        self.public.write_bytes(first.replace(b"99000", b"99001"))
        self.assertRaises(ValueError, self.send, observed(1))
        self.copy.write_bytes(first)
        self.assertRaises(ValueError, src.publish, SERIES, self.copy, observed(1))

    def test_interrupted_pair_recovers_only_same_csv(self):
        self.send()
        original = src.install

        def interrupt(fd, path, prior, body):
            if path == self.public:
                raise OSError
            original(fd, path, prior, body)

        with patch.object(src, "install", side_effect=interrupt):
            self.assertRaises(OSError, self.send, observed(1, 7000))
        self.assertRaises(ValueError, self.send, observed(2, 4000))
        self.assertRaises(ValueError, self.send, observed(1, 4000))
        self.assertEqual(self.send(observed(1, 7000))["end"], AT + 1)
        self.assertEqual(self.send(observed(2, 4000))["end"], AT + 2)

    def test_mirror_skips_two_revisions_and_idempotent_retry(self):
        self.send()
        first = self.public.read_bytes()
        self.assertEqual(self.get(first)["status"], "synced")
        self.send(observed(1, 7000))
        d = self.send(observed(2, 4000))
        raw = self.public.read_bytes()
        tail = raw[len(first) :]
        self.assertEqual(self.get(tail, d["sha256"])["lines"], 3)
        self.assertEqual(self.get(tail, d["sha256"])["status"], "unchanged")
        self.assertEqual(self.get(raw)["status"], "unchanged")
        self.assertEqual(self.copy.read_bytes(), raw)
        self.assertRaises(ValueError, self.get, first)
        self.assertRaises(ValueError, self.get, raw.replace(b"99000", b"99001"))
        self.assertEqual(self.copy.read_bytes(), raw)

    def test_mirror_no_side_effect_on_truncation_or_wrong_pin(self):
        self.send()
        first = self.public.read_bytes()
        self.get(first)
        d = self.send(observed(1, 7000))
        new = self.public.read_bytes()[len(first) :]
        for payload, pin in (
            (new[:-1], d["sha256"]),
            (new, "0" * 64),
            (new, src.stamp(new)),
            (new[:-1], src.stamp(first + new[:-1])),
        ):
            self.assertRaises(ValueError, self.get, payload, pin)
        self.assertEqual(self.copy.read_bytes(), first)
        self.assertRaises(
            ValueError,
            app.mirror,
            SERIES,
            self.public,
            d["sha256"],
            self.public.read_bytes(),
        )

    def test_mirror_wrong_series_and_future(self):
        d = self.send()
        data = self.public.read_bytes()
        self.assertRaises(ValueError, app.mirror, "Other", self.copy, d["sha256"], data)
        with patch.object(wake, "millis", return_value=AT * 1000 - 1):
            self.assertRaises(ValueError, self.get, data)
        self.assertFalse(self.copy.exists())

    def test_no_symlinks_even_for_missing_files(self):
        os.symlink(self.root / "nowhere", self.public)
        self.assertRaises((OSError, ValueError), self.send)
        self.assertFalse(self.marker.exists())

    def test_too_many_products_or_oversize_file(self):
        rows = observed().splitlines(True)
        huge = rows[0] + b"".join(
            rows[1].replace(b"BOOK", f"SKU{i}".encode()) for i in range(2001)
        )
        self.assertRaises(ValueError, self.send, huge)
        self.assertRaises(ValueError, self.send, b"x" * (src.feed.LIMIT + 1))

    def test_cli_file_pipeline(self):
        path = self.root / "app.pyz"
        path.write_bytes(source_app())

        def call(args, body):
            return subprocess.run(
                [sys.executable, "-I", "-B", "-S", path, *args],
                cwd=self.root,
                check=False,
                env={},
                capture_output=True,
                input=body,
                timeout=10,
            )

        data = observed()
        self.assertEqual(wake.decode(call(["inspect"], data).stdout)["units"], 2)
        saved = wake.decode(call(["feed", SERIES, self.public], data).stdout)
        self.assertEqual(saved["end"], AT)
        copy = wake.decode(
            call(
                ["mirror", SERIES, self.copy, saved["sha256"]], self.public.read_bytes()
            ).stdout
        )
        self.assertEqual(copy["sha256"], saved["sha256"])
        bad = call(
            ["feed", SERIES, self.public], data.replace(b"BOOK", b"private-name")
        )
        self.assertEqual((bad.returncode, bad.stdout, bad.stderr), (2, b"", b"hold\n"))
