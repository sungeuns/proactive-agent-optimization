"""Offline ledger and screen audit against independently sampled time slots."""

import io
import json
import subprocess
import sys
import tempfile
import unittest
from itertools import pairwise, product
from pathlib import Path
from zipfile import ZipFile

from optional import lantern_latch_pulse_gap_window_resume_kit as kit
from tools import lantern_latch_pulse_gap_window_recheck_fit as fit

WEEK = 604800000
HOUR = 3600000
FIRST = HOUR // 2
LIMIT = 100000
SKU = "PRIVATE_BOOK"
CATALOG = {SKU: (98000, 102000)}
HEADER = b"kind,start_ms,end_ms\n"
WATCH = b"item,limit_krw,revoke_ms\nPRIVATE_BOOK,100000,"
APPLIED = b"item,rev,at_ms,total_krw,in_stock\n"
FIELDS = (
    "opportunities",
    "direct",
    "possible",
    "added",
    "hourly_current",
    "hourly_history",
    "reads",
)


def ledger(changes):
    return APPLIED + b"".join(
        f"{SKU},{i},{at},{price},1\n".encode()
        for i, (at, price) in enumerate(changes, 1)
    )


def screens(primary=(), backup=()):
    return HEADER + b"".join(
        f"{kind},{a},{b}\n".encode()
        for kind, spans in (("PRIMARY", primary), ("BACKUP", backup))
        for a, b in spans
    )


def check(changes, intervals, revoke=None):
    watch = WATCH + (str(revoke).encode() if revoke is not None else b"") + b"\n"
    result = fit.audit(CATALOG, ledger(changes), watch, intervals)
    for key in FIELDS:
        if type(result[key]) is not int:
            raise TypeError(key)
    return tuple(result[k] for k in FIELDS)


class Fit(unittest.TestCase):
    def test_packaged_commands_do_not_write_or_disclose_input_on_error(self):
        with tempfile.TemporaryDirectory() as directory:
            with ZipFile(io.BytesIO(kit.build())) as archive:
                archive.extractall(directory)
            root = Path(directory) / kit.NAME

            def execute(*args):
                return subprocess.run(
                    [sys.executable, "-I", "-B", "-S", kit.NAME + ".pyz", *args],
                    cwd=root,
                    stdin=subprocess.DEVNULL,
                    capture_output=True,
                    check=False,
                    timeout=10,
                )

            example = execute("recheck-screens")
            self.assertEqual(example.returncode, 0)
            self.assertEqual(example.stdout, fit.EXAMPLE)
            path = root / "screens.csv"
            path.write_bytes(example.stdout)
            params = (
                "recheck-fit",
                "catalog.csv",
                "applied.csv",
                "private.csv",
                path.name,
            )
            original = {p.name: p.read_bytes() for p in root.iterdir()}
            success = execute(*params)
            self.assertEqual(success.returncode, 0)
            self.assertEqual(success.stderr, b"")
            row = json.loads(success.stdout)
            self.assertIs(row["sent"], False)
            self.assertEqual(tuple(row[k] for k in FIELDS), (1, 0, 1, 1, 0, 1, 1))
            self.assertEqual(row["extra_history"], 1)
            self.assertEqual(original, {p.name: p.read_bytes() for p in root.iterdir()})
            path.write_bytes(HEADER + b"DEAL,0,10000\n")
            refused = execute(*params)
            self.assertEqual(refused.returncode, 2)
            self.assertEqual(refused.stdout, b"")
            self.assertEqual(refused.stderr, b'{"status":"hold","sent":false}\n')

    def test_short_windows_per_millisecond_do_not_mix_screens(self):
        # Place the one visible hourly tick two ms after the crossing.
        t = FIRST - 2
        events = [(0, 102000), (t, LIMIT), (t + 4634, 100001)]
        slots = list(pairwise((0, 1, 2, 4630, 4631, 4633, 4634)))
        samples = []
        for mask in product((False, True), repeat=len(slots)):
            on = bytearray(4634)
            kept = []
            for (a, b), enabled in zip(slots, mask, strict=True):
                if enabled:
                    on[a:b] = b"1" * (b - a)
                    kept.append((a + t, b + t))
            valid = {i for i in range(4) if on[i : i + 4631] == b"1" * 4631}
            samples.append((kept, valid))
        for (main, a), (extra, b) in product(samples, repeat=2):
            starts = a | b
            direct, any_slot, tick = (
                int(0 in starts),
                int(bool(starts)),
                int(2 in starts),
            )
            self.assertEqual(
                check(events, screens(main, extra)),
                (1, direct, any_slot, any_slot - direct, tick, tick, tick),
                (main, extra),
            )

    def test_same_observed_amount_hides_new_crossings(self):
        events = [
            (0, 99000),
            (1000, 100001),
            (2000, 99000),
            (FIRST + 1, 98500),
            (FIRST + 10000, 100001),
            (FIRST + HOUR, 99000),
        ]
        self.assertEqual(check(events, screens([(0, WEEK)])), (2, 2, 2, 0, 0, 2, 168))
        self.assertEqual(check(events, HEADER), (2, 0, 0, 0, 0, 0, 0))
        self.assertEqual(check(events, HEADER, 2000), (0, 0, 0, 0, 0, 0, 0))
        # A registration already in budget is not a new entry, including
        # further reductions and moves up to the limit.
        baseline = [(0, 99000), (1000, 98000), (2000, LIMIT)]
        self.assertEqual(
            check(baseline, screens(backup=[(0, WEEK)])), (0, 0, 0, 0, 0, 0, 168)
        )

    def test_history_only_gains_for_missed_observations(self):
        events = [
            (0, 102000),
            (FIRST, LIMIT),
            (FIRST + HOUR, 100001),
            (FIRST + 2 * HOUR, LIMIT),
        ]
        visible = screens([(0, WEEK)])
        gap = screens([(0, HOUR)], [(2 * HOUR, WEEK)])
        self.assertEqual(check(events, visible), (2, 2, 2, 0, 2, 2, 168))
        self.assertEqual(check(events, gap), (2, 2, 2, 0, 1, 2, 167))

    def test_revoke_history_and_week_end_cutoffs_are_exclusive(self):
        full = screens([(0, WEEK)])
        for length in (4629, 4630, 4631):
            ok = int(length > 4630)
            events = [(0, 100001), (FIRST, LIMIT)]
            self.assertEqual(
                check(events, full, FIRST + length),
                (1, ok, ok, 0, ok, ok, ok),
            )
            self.assertEqual(
                check([(0, 100001), (WEEK - length, LIMIT)], full),
                (1, ok, ok, 0, 0, 0, 168),
            )
            # Fourth scheduled read is the only time with coverage.
            start = FIRST + 3 * HOUR
            late = screens(backup=[(start, start + 10000)])
            self.assertEqual(
                check([(0, 100001), (FIRST + length, LIMIT)], late),
                (1, 0, ok, ok, ok, ok, 1),
            )

    def test_other_products_and_output_do_not_expose_private_data(self):
        updates = ledger([(0, 101234), (15873, 99307)])
        other = b"OTHER,1,0,101000,1\nOTHER,2,15873,98000,1\n"
        result = fit.audit(
            {"OTHER": (98000, 102000), **CATALOG},
            updates + other,
            WATCH,
            screens(backup=[(18887, WEEK)]),
        )
        self.assertEqual(tuple(result[k] for k in FIELDS), (1, 0, 1, 1, 1, 1, 168))
        self.assertIs(result["sent"], False)
        raw = json.dumps(result)
        for secret in (SKU, "OTHER", "101234", "15873", "99307", "18887", str(LIMIT)):
            self.assertNotIn(secret, raw)

    def test_strict_inputs(self):
        data = ledger([(0, 101000), (2000, 99000)])
        for invalid in (
            b"",
            b"\n",
            HEADER + b"DEAL,0,5000",
            HEADER + b"UNRELATED,1,2",
            HEADER + b"PRIMARY,1,2\nPRIMARY,1,2",
            HEADER + b"BACKUP,1,2\nBACKUP,0,1",
            HEADER + b"BACKUP,1,1",
            HEADER + b"PRIMARY,0,604800001",
            HEADER + b"BACKUP,0,1000\n\n",
            HEADER + b"BACKUP,0,1000,PRIVATE_BOOK",
            HEADER + b"PRIMARY,01,1000",
            HEADER + b"PRIMARY,0,12000\n\xff",
        ):
            with self.assertRaises(ValueError):
                fit.audit(CATALOG, data, WATCH, invalid)
        for invalid in (
            data.replace(b",2,", b",3,"),
            data.replace(b",1,0,", b",1,1,"),
            data.replace(b",99000,1", b",99000,0"),
            data.replace(b",2000,", b",0,"),
            APPLIED,
        ):
            with self.assertRaises(ValueError):
                fit.audit(CATALOG, invalid, WATCH, HEADER)
        for invalid in (
            WATCH + b"604800001",
            WATCH.replace(b"100000", b"97999"),
            WATCH.replace(b"PRIVATE_BOOK", b"OTHER"),
            WATCH + b"\nPRIVATE_BOOK,100000,",
        ):
            with self.assertRaises(ValueError):
                fit.audit(CATALOG, data, invalid, HEADER)
