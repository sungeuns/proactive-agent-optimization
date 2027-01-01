"""The repository and a standalone unpacked kit must run the same seller pipe."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from optional.catch_renew_quietbell_kit import components
from tools import offerwatch_renew_stockbell as stock

ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / "examples/renew-stockbell"
EXPECTED = [
    {
        "revision": 3,
        "action": "display",
        "reason": "return",
        "total": 100000,
        "mcpReads": 3,
    },
    {"revision": 4, "action": "withdraw", "entry": 3},
    {"revision": 5, "action": "no-crossing", "reason": "unknown"},
    {"revision": 7, "action": "skipped", "reason": "returns-revoked", "mcpReads": 3},
    {
        "revision": 9,
        "action": "display",
        "reason": "price",
        "total": 99000,
        "mcpReads": 3,
    },
    {"revision": 10, "action": "withdraw", "entry": 9},
    {"frames": 10, "reviews": 3, "displays": 2, "visible": 0, "external": 0},
]


class Expiration(unittest.TestCase):
    def test_identical_total_cannot_extend_an_expired_offer(self):
        market = {
            "shop": "store",
            "zone": "east",
            "block": "q",
            "codes": ["OW-Q"],
            "until": 1900000000000,
        }
        for fmt in ("html", "json"):
            for kind in ("held", "ready"):
                for gap, lag, late in [
                    (2999, 0, False),
                    (3000, 0, False),
                    (2000, 1000, False),
                    (2, 0, True),
                ]:
                    with self.subTest(fmt=fmt, kind=kind, gap=gap):
                        publisher = stock.Publisher(market, fmt)
                        gate = stock.Gate(
                            market, [["OW-Q", 100000]], "confirmed-" + fmt
                        )
                        frames = [
                            (0, 101000 if kind == "ready" else None),
                            (1, 100000),
                            (1 + gap, 100000),
                        ]
                        for i, (ms, value) in enumerate(frames, 1):
                            at = 1800000000000 + ms
                            wall = at + (lag if i == 3 else 0)
                            mono = 1000 * ms + (4000000 if late and i == 3 else 0)
                            with (
                                patch.object(stock.fg, "clock", return_value=wall),
                                patch.object(stock.prior, "us", return_value=mono),
                            ):
                                gate.release(
                                    publisher.issue(
                                        i,
                                        at,
                                        value,
                                        kind if i == 1 else "ready",
                                        now=at,
                                    )
                                )
                                stop, wake = gate.step(mono)
                                if i == 2:
                                    self.assertTrue(gate.snapshot(0, 2, True))
                        expired = gap + lag >= 3000 or late
                        self.assertEqual(stop, [[0, 2]] if expired else [])
                        self.assertEqual(gate.showing, [None] if expired else [2])
                        self.assertEqual(wake, [])


def stage(folder):
    for name, data in components().items():
        if name not in (
            "deadline.cjs",
            "compare.py",
            "sample.csv",
            "stream.csv",
            "watch.cjs",
            "pipe_demo.py",
        ):
            (folder / name).write_bytes(data)
    for name in ("watch.cjs", "pipe_demo.py"):
        shutil.copyfile(DEMO / name, folder / name)
    (folder / "gate.py").rename(folder / "prior.py")
    shutil.copyfile(ROOT / "tools/offerwatch_renew_stockbell.py", folder / "gate.py")
    shutil.copyfile(ROOT / "tools/offerwatch_renew_stockbell.cjs", folder / "stock.cjs")


def exercise(folder, program):
    return subprocess.run(
        [sys.executable, "-I", "-B", "-S", str(program)],
        cwd=folder,
        timeout=18,
        capture_output=True,
        check=False,
        env={"PATH": os.environ["PATH"], "TMPDIR": str(folder)},
    )


@unittest.skipUnless(
    shutil.which("node") and Path("/usr/bin/python3").exists(),
    "Local Node and system Python required",
)
class StockBellDemo(unittest.TestCase):
    def test_source_and_flat_kit(self):
        with tempfile.TemporaryDirectory(prefix="stockbell kit ") as tmp:
            folder = Path(tmp)
            source = exercise(folder, DEMO / "pipe_demo.py")
            self.assertEqual(source.returncode, 0, source.stderr)
            self.assertEqual(
                [json.loads(x) for x in source.stdout.splitlines()], EXPECTED
            )
            self.assertEqual(list(folder.iterdir()), [])
            stage(folder)
            before = {p.name: p.read_bytes() for p in folder.iterdir()}
            kit = exercise(folder, "pipe_demo.py")
            self.assertEqual(kit.returncode, 0, kit.stderr)
            self.assertEqual(kit.stdout, source.stdout)
            self.assertEqual({p.name: p.read_bytes() for p in folder.iterdir()}, before)

    def test_broken_seller_cannot_produce_a_display(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            stage(folder)
            gate = folder / "gate.py"
            gate.write_text(
                "import sys\nif '--publish' in sys.argv:\n    sys.stdin.readline()\n    print('broken\\n',flush=True)\n    sys.exit()\n"
                + gate.read_text()
            )
            result = exercise(folder, "pipe_demo.py")
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(result.stdout, b"")
            self.assertFalse(any(p.is_dir() for p in folder.iterdir()))


if __name__ == "__main__":
    unittest.main()
