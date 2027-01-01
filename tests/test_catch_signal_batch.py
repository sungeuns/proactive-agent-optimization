"""Distinguish publishing live from assembling a historical public archive."""

import io
import os
import sys
import tempfile
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from optional import catch_signal_batch as batch

signal, seller, wake = batch.signal, batch.seller, batch.wake
SERIES, START = batch.SERIES, batch.START


class Handoff(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.source = self.root / "public.jsonl"
        self.marker = self.root / ".public.jsonl.origin"
        self.expected, _ = batch.fixture(2, "single", 3, self.root)
        self.paths = [self.root / f"{n}.csv" for n in range(1, 4)]
        self.a, self.b, self.c = self.paths

    def post(self, path):
        return batch.post(self.source, path)

    def refuse(self, paths):
        output, errors = io.BytesIO(), io.StringIO()
        with (
            patch.object(sys, "stdout", SimpleNamespace(buffer=output)),
            patch.object(sys, "stderr", errors),
            patch.object(sys, "argv", ["signal", "export", SERIES, *paths]),
            self.assertRaises(SystemExit) as caught,
        ):
            signal.run()
        self.assertEqual(
            (caught.exception.code, output.getvalue(), errors.getvalue()),
            (2, b"", "hold\n"),
        )

    def test_identical_retry_is_idempotent_only_on_live_source(self):
        self.post(self.a)
        second = self.post(self.b)
        before = self.marker.read_bytes(), self.source.read_bytes()
        self.assertEqual(self.post(self.b), second | {"status": "unchanged"})
        self.refuse([self.a, self.b, self.b])
        other = self.root / "other.csv"
        other.write_bytes(self.b.read_bytes().replace(b"98000 KRW", b"97000 KRW"))
        self.refuse([self.a, self.b, other])
        with self.assertRaises(ValueError):
            self.post(other)
        self.assertEqual((self.marker.read_bytes(), self.source.read_bytes()), before)

    def test_reverse_arrival_cannot_rewind_a_published_time(self):
        result = signal.assemble(SERIES, self.paths[::-1])
        self.assertEqual(result, self.expected)
        self.post(self.c)
        before = self.source.read_bytes()
        for earlier in (self.a, self.b):
            with self.assertRaises(ValueError):
                self.post(earlier)
        self.assertEqual(self.source.read_bytes(), before)
        self.assertEqual(wake.source.metadata(before, SERIES)["lines"], 1)

    def test_exported_public_bytes_do_not_create_an_origin(self):
        batch.install(self.source, signal.assemble(SERIES, self.paths[:2]))
        before = self.source.read_bytes()
        with self.assertRaises(ValueError):
            self.post(self.c)
        self.assertFalse(self.marker.exists())
        self.assertEqual(self.source.read_bytes(), before)
        official = self.root / "other"
        for sheet in self.paths:
            batch.post(official, sheet)
        self.assertEqual(official.read_bytes(), self.expected)
        self.assertEqual(official.read_bytes(), signal.assemble(SERIES, self.paths))

    def test_bad_tail_neither_leaks_an_export_prefix_nor_modifies_live_history(self):
        self.post(self.a)
        self.post(self.b)
        before = self.source.read_bytes(), self.marker.read_bytes()
        last = self.c.read_bytes()
        prior = self.b.read_bytes()
        for bad in (
            prior.replace(b"98000 KRW", b"97000 KRW"),
            last.replace(b"WC-2", b"WC-3"),
            last.partition(b"SKU0001")[0],
            last.replace(b"KR:::7000 KRW", b"KR:::-1 KRW"),
            last.replace(b"SKU0000", b"SKU0001"),
            last.replace(b"2023-", b"2099-"),
        ):
            self.assertNotEqual(last, bad)
            self.c.write_bytes(bad)
            with self.assertRaises(ValueError):
                self.post(self.c)
            self.refuse(self.paths)
            self.assertEqual(
                (self.source.read_bytes(), self.marker.read_bytes()), before
            )
        self.c.write_bytes(last)
        self.post(self.c)
        self.assertEqual(self.source.read_bytes(), self.expected)

    def test_explicit_stock_break_and_restock_have_the_same_bytes_on_each_path(self):
        self.b.write_bytes(self.b.read_bytes().replace(b"in_stock", b"out_of_stock"))
        for path in self.paths:
            self.post(path)
        assembled = signal.assemble(SERIES, self.paths)
        self.assertEqual(self.source.read_bytes(), assembled)
        first, missing, back = map(wake.decode, assembled.splitlines())
        self.assertEqual(first[-1][0][1], [["SKU0000", 99000], ["SKU0001", 99037]])
        self.assertEqual(missing[-1][0][1], [["SKU0000", None], ["SKU0001", None]])
        self.assertEqual(back[-1][0][1], [["SKU0000", 102000], ["SKU0001", 102037]])

    def test_both_methods_stop_after_168_distinct_observations(self):
        raw, _ = batch.fixture(2, "single", 168, self.root)
        paths = [self.root / f"{n}.csv" for n in range(1, 169)]
        for path in paths:
            self.post(path)
        self.assertEqual(raw, self.source.read_bytes())
        self.assertEqual(signal.assemble(SERIES, paths), raw)
        self.assertEqual(self.post(paths[-1])["status"], "unchanged")

        def stamp(n):
            return (
                datetime.fromtimestamp(START + n * 3600, timezone.utc)
                .strftime("%Y-%m-%dT%H:%M:%SZ")
                .encode()
            )

        extra = self.root / "169.csv"
        extra.write_bytes(paths[-1].read_bytes().replace(stamp(167), stamp(168)))
        self.assertEqual(seller.parse(extra.read_bytes())[0], START + 168 * 3600)
        self.refuse(paths + [extra])
        with self.assertRaises(ValueError):
            self.post(extra)
        self.assertEqual(self.source.read_bytes(), raw)


class Measurements(TestCase):
    def test_line_shift_preserves_the_pin_but_an_operation_edit_changes_it(self):
        before = batch.sources()
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        snapshot = folder / "fixture.py"
        source = Path(signal.__file__).read_text(encoding="utf-8")
        snapshot.write_text("\n" * 25 + source, encoding="utf-8")
        with patch.object(signal, "__file__", str(snapshot)):
            self.assertEqual(batch.sources(), before)
            snapshot.write_text(
                source.replace("at not in snapshots", "at in snapshots", 1),
                encoding="utf-8",
            )
            self.assertNotEqual(batch.sources()["assemble"], before["assemble"])

    def test_small_pair_and_tampered_observations_or_costs(self):
        timer = batch.Stopwatch(False)
        with (
            patch.object(os, "fsync", timer.barrier),
            patch.object(sys, "stderr", io.StringIO()),
        ):
            trial = batch.sample(2, "all", (2, 4), timer)

        def audited(data):
            return batch.verify_group(data, 2, "all", (2, 4))

        first, last = audited(trial)
        self.assertEqual((first["live"][3], last["live"][3]), (16, 32))
        self.assertEqual((first["batch"][3], last["batch"][3]), (4, 4))
        self.assertEqual(last["batch"], batch.total([last["build"], last["save"]]))
        for keys, change in (
            (("inputs", 0, 1), "0" * 64),
            (("trials", 0, "live", 1, 2), 0),
            (("trials", 0, "live", 1, 3, 3), 3),
            (("trials", 0, "live", 1, 3, 0), True),
            (("trials", 1, "batch", 0, 0), 2),
            (("trials", 0, "batch", 1, 2), "0" * 64),
            (("trials", 0, "batch", 1, 4, 3), 0),
            (("trials", 1, "order"), "live_first"),
        ):
            data = deepcopy(trial)
            cursor = data
            for k in keys[:-1]:
                cursor = cursor[k]
            cursor[keys[-1]] = change
            with self.subTest(keys=keys), self.assertRaises(ValueError):
                audited(data)

    def test_collected_sources_counts_and_exclusive_storage(self):
        report = batch.read()
        summary = batch.grade(report)
        self.assertEqual(len(summary), 24)
        self.assertEqual(report["runtime"]["filesystem"], "tmpfs")
        self.assertEqual(report["runtime"]["nice"], 15)
        for row in summary:
            self.assertEqual(row["batch"][3], 4)
            self.assertEqual(row["live"][3], 8 * row["count"])
            self.assertGreater(row["post_bytes"], row["batch_bytes"])
            self.assertGreater(row["private_bytes"], 0)
            self.assertEqual(sum(r[0] for r in row["pairs_ns"]), row["live"][0])
            self.assertEqual(sum(r[1] for r in row["pairs_ns"]), row["batch"][0])
