import io
import re
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from optional import catch_renew_firstpage_kit as kit


class Kit(unittest.TestCase):
    def test_portable(self):
        self.assertEqual(kit.bundle(), kit.bundle())
        with (
            zipfile.ZipFile(io.BytesIO(kit.bundle())) as z,
            tempfile.TemporaryDirectory() as directory,
        ):
            self.assertIsNone(z.testzip())
            self.assertEqual(len(z.namelist()), 9)
            self.assertTrue(all(Path(n).name == n for n in z.namelist()))
            for name in ("README.ko.md", "Burst.ko.md"):
                for link in re.findall(r"\]\(([^)]+)\)", z.read(name).decode()):
                    self.assertIn(link, z.namelist())
            z.extractall(directory)

            def run(arg):
                return subprocess.check_output(
                    [sys.executable, "-I", "-B", "-S", "Burst.py", arg],
                    cwd=directory,
                    timeout=15,
                )

            self.assertEqual(run("demo"), run("firstpage.csv"))
