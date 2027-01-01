"""Run both portable programs from a clean unpacked Display kit, offline."""

import io
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile

from optional import lantern_latch_pulse_gap_display_full as full
from optional import lantern_latch_pulse_gap_display_kit as kit
from optional import lantern_latch_pulse_gap_display_trace as partial
from tools import lantern_latch_pulse_gap_band_cli as band

PROGRAM = "OfferWatch-Display.cjs"
IMPORTER = "Band-to-Display.pyz"
BAND = (
    "14",
    "band/opening.csv",
    "band/changes.csv",
    "band/closing.csv",
    "band/budgets.json",
)
PARTS = ("watch", "prices", "screen")
OFF = {"sent": False, "scheduled": False, "may_display": False}


def paths(folder):
    return tuple(f"{folder}/{name}.csv" for name in PARTS)


class DisplayKit(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = kit.build()
        kit.verify(cls.raw)
        cls.node = shutil.which("node")
        if not cls.node:
            raise RuntimeError("Node is required for the portable Display test")

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cwd = Path(tmp.name) / "OfferWatch-Display"
        with ZipFile(io.BytesIO(self.raw)) as archive:
            archive.extractall(tmp.name)
        self.original = {p: p.read_bytes() for p in self.cwd.rglob("*") if p.is_file()}

    def tearDown(self):
        for path, raw in self.original.items():
            self.assertEqual(path.read_bytes(), raw)
        self.assertFalse(any(self.cwd.rglob("__pycache__")))

    def invoke(self, *args, python=False, hold=False):
        cmd = (
            [sys.executable, "-I", "-B", "-S", IMPORTER]
            if python
            else [self.node, PROGRAM]
        )
        proc = subprocess.run(
            [*cmd, *args],
            cwd=self.cwd,
            env={},
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=8,
            check=False,
        )
        self.assertEqual(proc.returncode, 2 if hold else 0, proc.stderr[:200])
        self.assertEqual(proc.stderr, b"hold\n" if python and hold else b"")
        if hold:
            if python:
                self.assertEqual(proc.stdout, b"")
            else:
                self.assertEqual(json.loads(proc.stdout), OFF | {"status": "hold"})
        return proc.stdout

    def report(self, *args):
        raw = self.invoke(*args)
        self.assertEqual(raw.count(b"\n"), 1)
        for token in (
            b"BOOK",
            b"SKU000",
            b"P000",
            b"95000",
            b"PRIVATE",
            b".csv",
            b"/tmp",
        ):
            self.assertNotIn(token, raw)
        result = json.loads(raw)
        self.assertEqual(result["status"], "graded")
        for flag in OFF:
            self.assertIs(result[flag], False)
        return result

    def test_reproducible_archive_is_self_contained(self):
        self.assertEqual(self.raw, kit.build())
        self.assertEqual(kit.FILE.name, "OfferWatch-Display.zip")
        if kit.FILE.exists():
            self.assertEqual(kit.FILE.read_bytes(), self.raw)
        with self.assertRaises(ValueError):
            kit.verify(self.raw + b"changed")
        with ZipFile(io.BytesIO(self.raw)) as archive:
            names = archive.namelist()
            self.assertEqual(len(names), len(set(names)))
            for name in names:
                self.assertTrue(name.startswith("OfferWatch-Display/"))
                self.assertNotIn("..", Path(name).parts)
        self.assertTrue((self.cwd / "START.ko.md").read_text(encoding="utf8").strip())
        self.assertIn(PROGRAM.encode(), self.invoke("--help"))
        self.assertIn(IMPORTER.encode(), self.invoke("--help", python=True))

    def test_packaged_sample_exactly_reproduces_demo(self):
        for part, path in zip(PARTS, paths("sample"), strict=True):
            self.assertEqual(
                self.invoke("sample", part), (self.cwd / path).read_bytes()
            )
        demo = self.report("demo")
        self.assertEqual(demo["episodes"], 6)
        self.assertEqual(demo["source"], "sample")
        self.assertEqual(demo["B_minus_A_count_bounds"], [0, 3])
        self.assertEqual(
            self.report("compare", *paths("sample")), demo | {"source": "local"}
        )
        self.assertEqual(self.report("demo", "420")["minimum_ms"], 420)

    def test_same_pair_has_complete_and_partial_price_traces(self):
        for folder, module, counts in (
            ("full", full, [2, 2]),
            ("partial", partial, [-2, 2]),
        ):
            files = paths(folder)
            original = module.read() if folder == "full" else module.shop.read()
            self.assertEqual(
                tuple((self.cwd / name).read_text("ascii") for name in files),
                module.inputs(original, "current", "both"),
            )
            result = self.report("compare", *files, "420")
            self.assertEqual(result["episodes"], 2)
            self.assertEqual(result["B_minus_A_count_bounds"], counts)
            self.assertEqual([result["arms"][arm]["visible"] for arm in "AB"], [0, 2])
            self.assertEqual(
                result["pairs"]["unresolved"], 0 if folder == "full" else 2
            )
        long = self.report("compare", *paths("full"), "3000")
        self.assertEqual(long["arms"]["B"]["primary"]["brief"], 2)
        self.assertEqual(long["pairs"]["neither"], 2)

    def test_band_conversion_preserves_timing_and_never_implies_coverage(self):
        n, opening, raw, closing, caps = band.example()
        self.assertEqual(str(n), BAND[0])
        self.assertEqual(
            [(self.cwd / p).read_bytes() for p in BAND[1:-1]], [opening, raw, closing]
        )
        self.assertEqual(json.loads((self.cwd / BAND[-1]).read_bytes()), caps)
        files = paths("converted")
        (self.cwd / "converted").mkdir()
        for part, path in zip(PARTS, files, strict=True):
            blob = self.invoke(part, *BAND, python=True)
            self.assertNotIn(b"BOOK", blob)
            (self.cwd / path).write_bytes(blob)
        watch, prices, screen = [
            (self.cwd / file).read_text("ascii").splitlines() for file in files
        ]
        self.assertEqual(watch[1:], ["P0000,95000,604800000,,7"])
        self.assertEqual(len(prices), 8)
        self.assertEqual(prices[4], "P0000,4,32400000,95000,1")
        self.assertEqual(prices[6], "P0000,6,201600000,92000,1")
        self.assertEqual(screen, ["arm,event,item,rev,from_ms,to_ms,total_krw"])
        empty = self.report("compare", *files)
        self.assertEqual((empty["episodes"], empty["pairs"]["unresolved"]), (2, 2))
        for side in empty["arms"].values():
            self.assertEqual(
                [side[k] for k in ("visible", "hits", "failed", "unknown")],
                [0, 0, 0, 2],
            )
        # A deliberately observed blank interval has a different interpretation.
        with (self.cwd / files[2]).open("ab") as stream:
            stream.write(b"A,covered,,,0,604800000,\n")
        observed = self.report("compare", *files)
        self.assertEqual(observed["arms"]["A"]["primary"]["miss"], 2)
        self.assertEqual(observed["arms"]["B"]["unknown"], 2)

    def test_private_invalid_inputs_hold_without_partial_stdout(self):
        watch, prices, screen = paths("sample")
        bad = "PRIVATE-95000.csv"
        (self.cwd / bad).write_bytes(
            (self.cwd / watch).read_bytes().replace(b",,9", b",,8")
        )
        for args in (
            ("demo", "0"),
            ("sample", "PRIVATE"),
            ("compare", watch, prices, "MISSING-PRIVATE"),
            ("compare", bad, prices, screen),
            ("compare", watch, prices, screen, "420", "PRIVATE"),
        ):
            self.invoke(*args, hold=True)
        for data in (
            b'{"PRIVATE":95000}',
            b'{"BOOK":95000,"BOOK":94000}',
            b'{"BOOK":true}',
        ):
            (self.cwd / bad).write_bytes(data)
            self.invoke("watch", *BAND[:-1], bad, python=True, hold=True)
        for args in (
            ("prices", "13", *BAND[1:]),
            ("screen", "014", *BAND[1:]),
            ("watch", *BAND[:-1], "MISSING-PRIVATE"),
            ("PRIVATE", *BAND),
        ):
            self.invoke(*args, python=True, hold=True)
