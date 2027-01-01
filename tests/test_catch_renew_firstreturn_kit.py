import io
import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from optional import catch_renew_firstreturn_kit as kit


class Kit(unittest.TestCase):
    def test_extract(self):
        self.assertEqual(kit.bundle(), kit.bundle())
        with (
            zipfile.ZipFile(io.BytesIO(kit.bundle())) as z,
            tempfile.TemporaryDirectory() as folder,
        ):
            self.assertIsNone(z.testzip())
            self.assertEqual(len(z.namelist()), 9)
            self.assertTrue(all(Path(n).name == n for n in z.namelist()))
            z.extractall(folder)
            out = json.loads(
                subprocess.check_output(
                    [sys.executable, "-I", "-B", "-S", "Try.py"], cwd=folder, timeout=25
                )
            )
            self.assertEqual(out["messages_sent"], 0)
            self.assertEqual(out["recovered"]["amount"], 110000)
            self.assertEqual(
                out["states"][-5:], ["upsert", "recorded", "acknowledged", "off", "off"]
            )
            self.assertEqual(
                set(z.namelist()), {p.name for p in Path(folder).iterdir()}
            )
