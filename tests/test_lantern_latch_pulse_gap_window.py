"""Exercise the two programs from the standalone ZIP in a clean directory."""

import io
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from itertools import product
from pathlib import Path
from zipfile import ZipFile

from optional import lantern_latch_pulse_gap_window_kit as kit
from optional import lantern_latch_pulse_gap_window_notice as notice
from tools.lantern_latch_pulse_gap_window import choose

NAME = "OfferWatch-Window"
WINDOW = NAME + ".cjs"
DISPLAY = "OfferWatch-Display.cjs"
OFF = {"scheduled": False, "sent": False, "may_display": False}
CASES = ("long", "short", "hold", "breach")


class WindowArchive(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # A fresh checkout can rebuild the ignored artifact. Check every copy
        # that actually exists before extracting any member.
        copies = (kit.FILE, kit.ROOT / kit.NAME)
        archive = next((p.read_bytes() for p in copies if p.is_file()), None)
        if archive is None:
            archive = kit.build()
        kit.verify(archive)
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.root = Path(cls.tmp.name) / NAME
        cls.node = shutil.which("node")
        cls.expected = {WINDOW, DISPLAY, "START.ko.md", "requests.csv"} | {
            f"{case}/{key}.csv"
            for case, key in product(CASES, ("watch", "prices", "screen", "terms"))
        }
        with ZipFile(io.BytesIO(archive)) as bundle:
            if sorted(bundle.namelist()) != sorted(
                f"{NAME}/{key}" for key in cls.expected
            ):
                raise AssertionError("Unexpected archive content")
            bundle.extractall(cls.tmp.name)
        cls.original = cls.snapshot()

    @classmethod
    def snapshot(cls):
        return {
            p.relative_to(cls.root).as_posix(): p.read_bytes()
            for p in cls.root.rglob("*")
            if p.is_file()
        }

    def tearDown(self):
        self.assertEqual(self.snapshot(), self.original)

    def node_json(self, *args, code=0, stdin=None):
        output = subprocess.run(
            [self.node, *map(str, args)],
            cwd=self.root,
            check=False,
            env={"HOME": self.tmp.name, "PATH": os.path.dirname(self.node)},
            capture_output=True,
            text=True,
            input=json.dumps(stdin) if stdin is not None else "",
            timeout=8,
        )
        self.assertEqual(output.returncode, code, output.stderr)
        self.assertEqual(output.stderr, "")
        self.assertEqual(output.stdout.count("\n"), 1)
        data = json.loads(output.stdout)
        if code:
            self.assertEqual(data, {"status": "hold", **OFF})
        elif isinstance(data, dict):
            for key in OFF:
                self.assertIs(data[key], False)
        return data

    def test_exact_three_start_commands_and_merchant_quote(self):
        guide = self.original["START.ko.md"].decode()
        self.assertEqual(set(self.original), self.expected)
        self.assertIn(self.original["requests.csv"].decode(), guide)
        commands = [
            line.split()[1:]
            for line in guide.splitlines()
            if line.startswith("node OfferWatch-")
        ]
        self.assertEqual(
            commands[:3],
            [
                [WINDOW, "project", "requests.csv", "6000", "5", "20000"],
                [
                    WINDOW,
                    "audit",
                    "short/watch.csv",
                    "short/prices.csv",
                    "short/terms.csv",
                    "130",
                    "420",
                ],
                [
                    DISPLAY,
                    "compare",
                    "short/watch.csv",
                    "short/prices.csv",
                    "short/screen.csv",
                    "420",
                ],
            ],
        )
        result = self.node_json(*commands[0])
        self.assertEqual(result["status"], "simulation")
        self.assertEqual(
            result["items"],
            [{"item": "BOOK", "rev": 2, "total_krw": 95000, "firm_until_ms": 9000}],
        )

    def test_every_real_window_matches_choice_and_observation(self):
        captured = {row["case"]: row for row in kit.shop.read()["cases"]}
        outcomes = {
            "long": ("hit", "hit"),
            "short": ("stale", "hit"),
            "hold": ("stale", "miss"),
            "breach": ("stale", "stale"),
        }
        for key in CASES:
            with self.subTest(case=key):
                watch, prices, screen, terms = [
                    f"{key}/{name}.csv"
                    for name in ("watch", "prices", "screen", "terms")
                ]
                result = self.node_json(WINDOW, "audit", watch, prices, terms, 130, 420)
                shown = self.node_json(DISPLAY, "compare", watch, prices, screen, 420)
                self.assertEqual(
                    (result["status"], shown["status"]), ("retrospective", "graded")
                )
                self.assertEqual(
                    (
                        result["episodes"],
                        result["reviewed"],
                        result["without_check"],
                        shown["episodes"],
                    ),
                    (1, 1, 0, 1),
                )
                self.assertEqual(
                    result["commitments"]["broken" if key == "breach" else "honored"], 1
                )
                row = captured[key]
                zero = max(rec["end"] for rec in row["init"].values())
                _, at, duration = next(r for r in row["choices"] if r[0] == "B")
                sale, firm = (
                    row["terms"][1][field] for field in ("sale_end_ms", "firm_until_ms")
                )
                self.assertEqual(
                    self.original[terms].decode().splitlines()[1],
                    f"SKU0000,2,{at - zero},{sale - zero},{firm - zero}",
                )
                self.assertEqual(choose(at, sale, firm), duration)
                self.assertEqual(
                    result["arms"]["B"][
                        {0: "hold", 570: "short", 3500: "long"}[duration]
                    ],
                    1,
                )
                self.assertEqual(result["arms"]["A"]["long"], 1)
                for arm, reason in zip(("A", "B"), outcomes[key], strict=True):
                    self.assertEqual(shown["arms"][arm]["primary"][reason], 1)
                    self.assertEqual(
                        result["arms"][arm]["overrun"], int(reason == "stale")
                    )
                    self.assertEqual(result["arms"][arm]["fit"], int(reason == "hit"))
                for token in ("SKU0000", "SKU0001", "99000", "100000", "firm_until_ms"):
                    self.assertNotIn(token, json.dumps([result, shown]))

    def test_packed_functions_against_independent_python_timing_and_pending_order(self):
        durations = [
            [91, 91 + margin + left, 91 + margin + left + diff, margin, minimum]
            for margin, left, diff, minimum in product(
                (0, 130, 60000), (570, 571, 3500, 3501), (-1, 0, 1), (1, 420, 3000)
            )
        ]
        quotes = list(product((0, 1, 3, 4, 5, 6, 8, 9, 15, 19, 20, 21), notice.LEADS))
        script = """
        const fs=require("node:fs"), win=require("./OfferWatch-Window.cjs");
        const csv=fs.readFileSync("requests.csv","utf8");
        const [d,q]=JSON.parse(fs.readFileSync(0,"utf8"));
        console.log(JSON.stringify([
          d.map(x=>win.choose(...x)),
          q.map(([t,l])=>win.project(csv,t*1000,l,22000).items[0])
        ]));
        """
        times, results = self.node_json("-e", script, stdin=[durations, quotes])
        self.assertEqual(times, [choose(*x) for x in durations])
        path = ([1, 4, 15], [100000, 95000, 100000, 93000])
        for (at, lead), actual in zip(quotes, results, strict=True):
            price, until = notice.quote(path, at, lead)
            self.assertEqual(
                (actual["total_krw"], actual["firm_until_ms"]),
                (price, min(until, 22) * 1000),
            )

    def test_invalid_input_and_cli_errors_do_not_mutate_embedded_files(self):
        watch, prices, screen, terms = [
            f"short/{name}.csv" for name in ("watch", "prices", "screen", "terms")
        ]
        # A valid-looking header cannot substitute for the matching file.
        for args in (
            (WINDOW, "project", "requests.csv", 6000, 3, 20000),
            (WINDOW, "project", "requests.csv", 20000, 5, 20000),
            (WINDOW, "audit", watch, prices, screen),
            (WINDOW, "audit", watch, prices, terms, 130, 421),
            (WINDOW, "audit", watch, "requests.csv", terms),
            (DISPLAY, "compare", watch, prices, terms, 420),
            (DISPLAY, "compare", watch, prices, "missing.csv", 420),
        ):
            with self.subTest(args=args):
                self.node_json(*args, code=2)
        malformed = Path(self.tmp.name) / "invalid.csv"
        malformed.write_bytes(
            self.original[prices].replace(b"SKU0000,2,", b"SKU0000,5,")
        )
        self.node_json(WINDOW, "audit", watch, malformed, terms, code=2)
        self.node_json(DISPLAY, "compare", watch, malformed, screen, 420, code=2)
