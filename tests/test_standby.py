"""Independently reconstruct every approved row, rendered price and delivery time."""

import copy
import hashlib
import io
import json
import posixpath
import re
import shutil
import subprocess
import sys
import unittest
import zipfile
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory

from optional import standby, standby_lag, standby_near
from optional.woo import runtime
from tests.test_dispatch_screen import amounts, catalog, publication, unique
from tools import standby_kit, standby_page
from tools.sale_times import Invalid


class Traces(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.panels = [
            lab.load()["stores"] for lab in (standby, standby_lag, standby_near)
        ]
        cls.rows = [r for d in cls.panels for shop in d for r in shop["cases"]]

    def ordered(self, *times):
        self.assertEqual(list(times), sorted(times))
        self.assertTrue(all(type(t) is int for t in times))

    def test_rebuild_catalog_deadline_and_serialized_announcement(self):
        self.assertEqual(len(self.rows), 118)
        for panel in self.panels:
            for shop in panel:
                swap = shop["swap"]
                self.assertEqual(shop["before"][2], catalog(swap, 0))
                self.assertEqual(shop["after"][2], catalog(swap, 2))
                self.assertEqual(shop["versions"], shop["startup"]["versions"])
                self.assertEqual(shop["orders"], 0)
                last = shop["before"][1]
                for c in shop["cases"]:
                    self.assertEqual(c["sample"][2], catalog(swap, 2))
                    self.assertEqual((c["width"], c["n"]), (2000, 512))
                    self.ordered(
                        last,
                        c["invoked"],
                        c["start"],
                        c["sample"][1],
                        c["received"],
                        c["built"],
                        c["begin"],
                        c["finish"],
                    )
                    # After the eighth response the writer closes independently
                    # of any remaining agent commits and screen observations.
                    # The host timestamps receipt after reading the pipe, so the
                    # final reply can arrive after the server timestamped EOF.
                    calls = list(c["carts"].values())
                    cutoff = (
                        calls[-1][0] if len(calls) == 8 else max(v[1] for v in calls)
                    )
                    self.assertGreaterEqual(c["closed"], cutoff)
                    last = max(c["closed"], c["finish"])
                    mode = c["standby"]
                    text = publication(
                        c | {"mode": "shared" if mode == "json" else mode}
                    ).encode()
                    self.assertEqual(
                        (len(text), hashlib.sha256(text).hexdigest()),
                        (c["bytes"], c["sha256"]),
                    )
                self.assertLess(last, shop["after"][0])

    def test_receipts_and_guest_boundaries(self):
        self.assertEqual(sum(len(c["carts"]) for c in self.rows), 480)
        self.assertEqual(sum(c["guests"] for c in self.rows), 360)
        for c in self.rows:
            self.assertEqual(c["checks"], len(c["carts"]))
            self.assertEqual(c["approved"], 4)
            self.assertEqual(c["replay"]["closed"], c["checks"])
            self.assertEqual(c["replay"]["duplicate"], c["outcomes"]["held"])
            self.assertEqual(c["writes"], 2 * c["checks"] + c["outcomes"]["held"])
            self.assertEqual(c["outcomes"]["reported"], 4)
            rows = amounts(c)
            approved = {sku for sku, (v, f) in rows.items() if v + f <= 10000}
            checked = {
                sku
                for sku, (v, f) in rows.items()
                if v + (0 if c["standby"] == "unit" else f) <= 10000
            }
            self.assertEqual(len(approved), 4)
            self.assertEqual(set(c["carts"]), checked)
            prior = 0
            for sku, (a, b, row) in c["carts"].items():
                unit, fee = rows[sku]
                self.assertEqual(row, [sku, unit, unit + fee, fee])
                events = c["events"][sku]
                reservation, quote, save = events[:3]
                self.assertEqual(
                    [reservation[0], *reservation[2:]], ["write", 1, False]
                )
                self.assertEqual(quote[0], "quote")
                self.assertEqual([save[0], *save[2:]], ["write", 1, sku in approved])
                self.ordered(
                    c["begin"], reservation[1], quote[1], a, b, save[1], c["finish"]
                )
                if c["kind"] == "same":
                    self.assertLessEqual(prior, a)
                    prior = b
                if sku in approved:
                    self.assertEqual(
                        [events[3][0], events[3][2]], ["report", unit + fee]
                    )
                    self.ordered(save[1], events[3][1], c["until"] - 1)
                else:
                    self.assertEqual(len(events), 3)
            if "log" in c:
                self.assertEqual(
                    c["log"]["single"] + sum(c["log"]["groups"]), c["writes"]
                )

    def test_visible_and_suppressed(self):
        self.assertEqual(sum(len(c["screen"]["runs"]) for c in self.rows), 465)
        self.assertEqual(sum(c["outcomes"].get("late", 0) for c in self.rows), 2480)
        for c in self.rows:
            screen = c["screen"]
            self.assertEqual(screen["remaining"] + screen["late"], 0)
            self.assertLess(screen["cleared"], c["duration"])
            observed = set()
            for sku, price, a, b, frames in screen["runs"]:
                self.assertNotIn(sku, observed)
                observed.add(sku)
                money = c["carts"][sku][2][2]
                self.assertLessEqual(money, 10000)
                self.assertEqual(price, f"{money:,}원")
                self.assertGreater(frames, 0)
                self.ordered(
                    c["events"][sku][-1][1] - c["start"], a, b, screen["cleared"]
                )
            if c.get("cancel"):
                self.assertEqual(len(observed), 2)
                self.assertEqual(
                    {k for k, v in c["transfers"].items() if v["status"] == "accepted"},
                    observed,
                )
                self.assertEqual(
                    {v["status"] for v in c["transfers"].values()},
                    {"accepted", "superseded", "revoked"},
                )

    def test_time_and_delivery_claims(self):
        def hit(c):
            return sum(b - a >= 500 for _, _, a, b, _ in c["screen"]["runs"])

        main = [
            c
            for s in self.panels[0]
            for c in s["cases"]
            if c["dense"] and c["standby"] == "json"
        ]
        for key, cost, first in [
            ("file", 221, 346),
            ("pool", 124, 248.5),
            ("same", 18, 166),
        ]:
            cases = [c for c in main if c["kind"] == key]
            self.assertEqual(
                median(b - a for c in cases for a, b, _ in c["carts"].values()), cost
            )
            self.assertEqual(
                median(r[2] for c in cases for r in c["screen"]["runs"]), first
            )
        for arm, hits in [
            (("pool", "json"), [5, 0, 0]),
            (("same", "json"), [24, 12, 0]),
            (("same", "html"), [24, 11, 0]),
        ]:
            subset = [
                c
                for s in self.panels[1]
                for c in s["cases"]
                if (c["kind"], c["standby"]) == arm
            ]
            self.assertEqual(
                [sum(hit(c) for c in subset if c["leg"] == d) for d in [0, 20, 50]],
                hits,
            )
        for flag, hits in [(False, [4, 0, 0, 0]), (True, [16, 15, 3, 0])]:
            subset = [
                c
                for s in self.panels[2]
                for c in s["cases"]
                if c["near"] == flag and not c["cancel"]
            ]
            self.assertEqual(
                [
                    sum(hit(c) for c in subset if c["leg"] == d)
                    for d in [20, 50, 100, 150]
                ],
                hits,
            )

    def test_retired_editions_and_no_subscriber(self):
        for shops in self.panels:
            for shop in shops:
                for i, state in enumerate(shop["negative"]):
                    self.assertEqual(state["guests"], 0)
                    if i == 2:
                        self.assertNotIn("attempted", state)
                    else:
                        self.assertIsNone(state["obsolete"])
                        self.assertEqual(
                            state["fresh"]["rows"][0][1:],
                            ["9700", str(10000 + i), str(300 + i)],
                        )
                        self.ordered(
                            state["received"],
                            state["attempted"],
                            state["sample"][0] + 2999,
                        )

    def test_screen_validation_refuses_modified_receipts(self):
        for fault in ("duplicate", "price", "extra", "late", "total"):
            c = copy.deepcopy(self.rows[0])
            sku = c["screen"]["runs"][0][0]
            if fault == "duplicate":
                c["screen"]["runs"] *= 2
            if fault == "price":
                c["screen"]["runs"][0][1] = "9원"
            if fault == "extra":
                c["screen"]["writes"][0][0] = "S8"
            if fault == "late":
                c["screen"]["runs"][0][3] = c["duration"]
            if fault == "total":
                c["carts"][sku][2][2] += 1
            with self.assertRaises(Invalid):
                standby.validate_frames(c)


class Pilot(unittest.TestCase):
    def test_guard(self):
        base, _, php = runtime.binaries()
        if not shutil.which(str(php[0])):
            self.skipTest("optional local PHP unavailable")
        with TemporaryDirectory() as d:
            result = subprocess.run(
                [*php, Path(__file__).with_name("standby.php")],
                cwd=d,
                env=runtime.cli_env(Path(d), base),
                capture_output=True,
                check=True,
                timeout=10,
            )
            self.assertEqual(result.stdout, b"76 checks passed\n")
            self.assertFalse(result.stderr)

    def test_packaged_report_round_trip(self):
        page = standby_page.build()
        for path, contents in page.items():
            self.assertEqual(path.read_bytes(), contents)
        with (
            zipfile.ZipFile(io.BytesIO(standby_kit.package())) as archive,
            TemporaryDirectory() as d,
        ):
            self.assertEqual(len(archive.namelist()), 7)
            for name in archive.namelist():
                if name.endswith(".md"):
                    for link in re.findall(
                        r"\]\(([^)]+)\)", archive.read(name).decode()
                    ):
                        self.assertIn(
                            posixpath.normpath(
                                posixpath.join(posixpath.dirname(name), link)
                            ),
                            archive.namelist(),
                        )
            archive.extractall(d)
            root = Path(d) / standby_kit.NAME
            out = subprocess.check_output(
                [
                    sys.executable,
                    "-I",
                    "-B",
                    "tools/standby_report.py",
                    "examples/standby/lag.json",
                    "--json",
                ],
                cwd=root,
                timeout=10,
            )
            report = json.loads(out, object_pairs_hook=unique)
            self.assertEqual(
                (
                    report["paired"]["gained"],
                    report["paired"]["lost"],
                    report["gate"]["status"],
                ),
                (31, 0, "hold"),
            )
