"""The repository and a standalone unpacked kit must run the same seller pipe."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from optional.catch_renew_quietbell_kit import components

ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / "examples/renew-cartbell"
EXPECTED = [
    {"revision": 2, "action": "display", "total": 100000, "mcpReads": 3},
    {"revision": 3, "action": "withdraw", "entry": 2},
    {"revision": 6, "action": "no-crossing", "reason": "withdrawn-baseline"},
    {"revision": 8, "action": "skipped", "reason": "revoked", "mcpReads": 3},
    {"frames": 8, "reviews": 2, "displays": 1, "visible": 0, "external": 0},
]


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
    shutil.copyfile(ROOT / "tools/offerwatch_renew_cartbell.py", folder / "cartbell.py")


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
class CartBellDemo(unittest.TestCase):
    def test_source_and_flat_kit(self):
        with tempfile.TemporaryDirectory(prefix="cartbell kit ") as tmp:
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
            (folder / "cartbell.py").write_text(
                "import sys\nsys.stdin.readline()\nprint('broken\\n',flush=True)\n"
            )
            result = exercise(folder, "pipe_demo.py")
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(result.stdout, b"")
            self.assertFalse(any(p.is_dir() for p in folder.iterdir()))


if __name__ == "__main__":
    unittest.main()
