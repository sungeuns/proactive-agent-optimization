"""Independent offline distribution, journal and public filter checks."""

import io
import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from copy import deepcopy
from pathlib import Path

from optional import lantern_latch_pulse_gap_band as panel
from optional import lantern_latch_pulse_gap_band_kit as kit
from optional import lantern_latch_pulse_gap_band_range as cents
from tools import lantern_latch_pulse_gap_band as b
from tools import lantern_latch_pulse_gap_band_cli as cli


class Ranges(unittest.TestCase):
    def test_all_integer_boundaries_and_jumps(self):
        for old in range(1, 13):
            for new in range(1, 13):
                for lower in range(1, 13):
                    for upper in range(lower, 13):
                        self.assertEqual(
                            b.intersects(old, new, lower, upper),
                            any(old > x >= new for x in range(lower, upper + 1)),
                        )
        self.assertEqual(b.range_pct(100003, 4, 6), (94002, 96002))
        for args in (
            (0, 4, 6),
            (23, 95, 99),
            (50, 5, 4),
            (50, True, 5),
            (50, -1, 0),
            (100, 4, 100),
        ):
            with self.assertRaises(ValueError):
                b.range_pct(*args)

    def test_range_can_cover_intermediate_totals_omitted_by_percentage_boundaries(self):
        rows = [(10, 0, 9599, 9550), (30, 0, 9550, 9000)]
        subset, _ = cents.old.filter_drops(rows, [10000])
        self.assertEqual(subset["band"], rows[1:])
        self.assertEqual(b.publish(rows, [b.range_pct(10000, 4, 6)]), rows)

    def test_filter_can_delay_timer_even_if_it_retains_every_entry(self):
        full = [(1, 1, 100, 99), (50, 0, 100, 95)]
        edits = full + [(4202, 0, 95, 100)]
        band = b.publish(full, [(94, 96)] * 2)
        n, arms = b.compare(edits, [95, 0], {"full": full, "band": band})
        self.assertEqual(
            (n, arms["full_hour"]["within3h"], arms["band_hour"]["missed"]), (1, 1, 1)
        )

    def test_replay_has_no_duplicate_tickets_or_unsupported_coverage(self):
        count, opening, changes, closing, caps = cli.example()
        feed = cli.publish(count, opening, changes, closing)
        self.assertEqual(len(json.loads(feed)["doc"]["rows"]), 4)
        for cap, want in ((94000, 1), (95000, 2), (96000, 2)):
            r = cli.review(opening, feed, {"BOOK": cap})
            self.assertEqual(r["extra_checks"], want)
            self.assertFalse(r["sent"] or r["may_display"] or r["scheduled"])
        for k in (93999, 96001, 120000):
            self.assertEqual(
                cli.review(opening, feed, caps | {"TEA": k}),
                cli.FLAGS | {"status": "needs_full_feed"},
            )
        replay = cli.replay(count, opening, changes, closing, caps)
        self.assertEqual(replay["arms"]["band_instant"]["within3h"], 2)
        self.assertEqual(replay["arms"]["band_hour"]["missed"], 1)

    def test_checkpoints_are_revalidated_even_with_new_checksums(self):
        n, a, raw, z, caps = cli.example()
        doc = json.loads(cli.publish(n, a, raw, z))["doc"]
        for edit in (
            lambda d: d.update(weeks=True),
            lambda d: d.update(deep=1),
            lambda d: d.update(rows={}),
            lambda d: d["rows"].reverse(),
            lambda d: d["rows"][0].__setitem__(0, False),
            lambda d: d["rows"][0].__setitem__(0, 0),
            lambda d: d["rows"][0].__setitem__(1, 3),
            lambda d: d["rows"][0].__setitem__(2, 92000),
            lambda d: d["rows"][0].__setitem__(3, 97000),
            lambda d: d["rows"].append(d["rows"][-1]),
        ):
            bad = deepcopy(doc)
            edit(bad)
            raw2 = cli.p.encode({"doc": bad, "stamp": cli.p.digest(bad)})
            with self.assertRaises(ValueError):
                cli.review(a, raw2, caps)
        for count, events in (
            (n - 1, raw),
            (n, raw.replace(b"98000 KRW", b"98001 KRW", 1)),
            (n, raw.replace(b"01-03T08:00", b"01-01T08:00")),
        ):
            with self.assertRaises(ValueError):
                cli.publish(count, a, events, z)


class Pinned(unittest.TestCase):
    def test_band_study_cannot_claim_global_tenfold(self):
        doc = panel.read()
        for years in (panel.MAIN, panel.EXTRA):
            self.assertTrue(
                panel.totals(doc, 100, "all", years)["arms"]["band_long"]["hourly_10x"]
            )
            self.assertFalse(
                panel.totals(doc, 500, "all", years)["arms"]["band_long"]["hourly_10x"]
            )
            self.assertTrue(
                panel.totals(doc, 500, "dispersed", years)["arms"]["band_long"][
                    "hourly_10x"
                ]
            )
            self.assertGreater(
                panel.totals(doc, 500, "varied", years)["not_signaled"], 0
            )
        doc["panels"]["2019"]["100"]["all"]["arms"]["band_long"]["operations"] += 1
        with self.assertRaises(ValueError):
            panel.check(doc)

    def test_cents_preserve_all_five_percent_crossings(self):
        doc = cents.read()
        for year in cents.old.YEARS:
            rec = cents.totals(doc, year)
            self.assertGreaterEqual(rec["frames"], rec["discrete"])
            self.assertEqual(
                rec["checks28"],
                cents.old.totals(cents.old.read(), year)["arms"]["band_c28"][
                    "requests"
                ],
            )
        doc["panels"]["2014"]["eligible"]["band"]["checks28"] += 1
        with self.assertRaises(ValueError):
            cents.check(doc)


class Delivery(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.cwd = Path(temp.name)
        content = kit.build()
        kit.verify(content)
        (self.cwd / kit.NAME).write_bytes(content)
        with zipfile.ZipFile(io.BytesIO(content)) as z:
            for item in z.namelist():
                if item.startswith(("shop/", "device/")):
                    z.extract(item, self.cwd)
        self.args = ["14", "shop/opening.csv", "shop/changes.csv", "shop/closing.csv"]
        self.cmd = [
            "review",
            self.args[1],
            "public.json",
            "device/regular.json",
            "--brief",
        ]

    def do(self, *args, rc=0):
        out = subprocess.run(
            [sys.executable, "-I", "-B", "-S", kit.NAME, *args],
            check=False,
            capture_output=True,
            cwd=self.cwd,
        )
        self.assertEqual(out.returncode, rc, out.stderr[:350])
        self.assertEqual(out.stderr, b"")
        if rc:
            self.assertEqual(json.loads(out.stdout), cli.FLAGS | {"status": "hold"})
        return out.stdout

    def test_private_replay_after_public_delivery(self):
        doc = self.do("publish", *self.args)
        self.assertNotIn(b"BOOK", doc)
        self.assertNotIn(b"budgets", doc)
        (self.cwd / "public.json").write_bytes(doc)
        brief = self.do(*self.cmd)
        self.assertEqual(
            json.loads(brief),
            cli.FLAGS | {"status": "review", "extra_checks": 2, "skipped": 0},
        )
        self.assertNotIn(b"95000", brief)
        for arg in ("--delay=-2", "--wait=15", "--limit=15", "--unknown=PRIVATE"):
            self.do(*self.cmd, arg, rc=2)
        self.assertEqual(self.do(*self.cmd), brief)
        (self.cwd / "public.json").write_bytes(doc[:110])
        self.do(*self.cmd, rc=2)

    def test_merchant_and_device_input_failures(self):
        doc = self.do("publish", *self.args)
        (self.cwd / "public.json").write_bytes(doc)
        self.do("publish", "13", *self.args[1:], rc=2)
        self.do("publish", *self.args, "--min-pct=7", rc=2)
        self.do("review", "shop/closing.csv", *self.cmd[2:], rc=2)
        bad = self.cwd / "device/regular.json"
        for raw in (
            b'{"BOOK":95000,"BOOK":94000}',
            b'{"PRIVATE":95000}',
            b'{"BOOK":true}',
            b"[]",
        ):
            bad.write_bytes(raw)
            self.do(*self.cmd, rc=2)
