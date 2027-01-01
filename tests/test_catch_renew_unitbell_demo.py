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
from tools import offerwatch_renew_unitbell as units

ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / "examples/renew-unitbell"
EXPECTED = [
    {
        "revision": 2,
        "action": "display",
        "reason": "price",
        "qty": 2,
        "total": 196000,
        "mcpReads": 3,
    },
    {"revision": 3, "action": "keep", "limit": 2, "entry": 2, "basis": 2},
    {"revision": 4, "action": "keep", "count": 2, "entry": 2, "basis": 4},
    {"revision": 5, "action": "withdraw", "limit": 1, "entry": 2},
    {"revision": 6, "action": "no-crossing", "reason": "limit-only", "limit": 3},
    {
        "revision": 7,
        "action": "display",
        "reason": "return",
        "qty": 2,
        "total": 196000,
        "mcpReads": 3,
    },
    {"revision": 8, "action": "withdraw", "reason": "unknown", "entry": 7},
    {"revision": 9, "action": "no-crossing", "reason": "unknown"},
    {"revision": 11, "action": "skipped", "reason": "quantity-changed", "mcpReads": 3},
    {"frames": 11, "reviews": 3, "displays": 2, "visible": 0, "external": 0},
]
BASE = 1800000000000
MARKET = {
    "shop": "seller",
    "zone": "north",
    "block": "fixed",
    "codes": ["OW-A"],
    "until": BASE + 60000,
}


def reader(fmt, qty):
    cap = 96000 * qty + 4000
    return units.Gate(MARKET, [["OW-A", cap]], [fmt, qty, True, False])


class SharedTape(unittest.TestCase):
    def test_same_public_frames_have_distinct_private_results(self):
        frames = [
            ("count", 97000, 4000, 3),
            ("count", 96000, 4000, 3),
            ("limit", None, None, 2),
            ("count", 96000, 4000, 2),
            ("limit", None, None, 1),
            ("limit", None, None, 3),
            ("pair", 96000, 4000, 2),
            ("unknown", None, None, None),
            ("pair", 96000, 4000, 2),
        ]
        for fmt in ("json", "html"):
            publisher = units.Publisher(MARKET, fmt)
            readers = [reader(fmt, 1), reader(fmt, 2)]
            results = [[], []]
            for rev, data in enumerate(frames, 1):
                at = BASE + rev
                packet = publisher.issue(rev, at, *data, now=at)
                with (
                    patch.object(units.fg, "clock", return_value=at),
                    patch.object(units.prior, "us", return_value=rev * 1000),
                ):
                    for gate, history in zip(readers, results, strict=True):
                        gate.release(packet)
                        stops, wakes = gate.step(rev * 1000)
                        for slot, entry in stops:
                            history.append((rev, "stop", entry))
                        for slot, entry, reason in wakes:
                            quote = gate.snapshot(slot, entry, True)
                            history.append((rev, reason, quote[2]))
            self.assertEqual(results[0], [(2, "price", 100000), (8, "stop", 2)])
            self.assertEqual(
                results[1],
                [
                    (2, "price", 196000),
                    (5, "stop", 2),
                    (7, "return", 196000),
                    (8, "stop", 7),
                ],
            )

    def test_nonbinding_ceiling_never_renews_the_price(self):
        publisher = units.Publisher(MARKET, "json")
        gate = reader("json", 2)
        with (
            patch.object(units.fg, "clock", return_value=BASE + 1),
            patch.object(units.prior, "us", return_value=0),
        ):
            gate.release(publisher.issue(1, BASE, "count", 97000, 4000, 3, now=BASE))
            gate.release(
                publisher.issue(2, BASE + 1, "count", 96000, 4000, 3, now=BASE + 1)
            )
            self.assertEqual(gate.step(0), ([], [[0, 2, "price"]]))
            self.assertTrue(gate.snapshot(0, 2, True))
            self.assertEqual(gate.deadline, 3000000)
        with (
            patch.object(units.fg, "clock", return_value=BASE + 3000),
            patch.object(units.prior, "us", return_value=2999000),
        ):
            gate.release(
                publisher.issue(3, BASE + 3000, "limit", None, None, 3, now=BASE + 3000)
            )
            self.assertEqual(gate.deadline, 3000000)
            self.assertEqual(gate.step(3000000), ([[0, 2]], []))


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
    shutil.copyfile(ROOT / "tools/offerwatch_renew_unitbell.py", folder / "gate.py")
    shutil.copyfile(ROOT / "tools/offerwatch_renew_unitbell.cjs", folder / "unit.cjs")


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
class UnitBellDemo(unittest.TestCase):
    def test_source_and_flat_kit(self):
        with tempfile.TemporaryDirectory(prefix="unitbell kit ") as tmp:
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
