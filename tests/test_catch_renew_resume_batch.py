"""Explicit consent, pinned scope, current quote and lock boundaries."""

import json
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from optional import catch_renew_resume_batch as bench
from optional import catch_renew_resume_kit as kit
from tools import offerwatch_renew_resume_batch as batch

f = batch.feed


class Approvals(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.files = kit.engine()
        cls.steps = []
        prev = None
        for i in range(1, 5):
            prev = f.publish(prev, cls.files[f"r{i}.csv"], 10 * i, 100)
            cls.steps.append(prev)

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.db = self.root / "personal"
        first = self.steps[0]
        batch.device.apply(
            self.db,
            "join",
            packet=first,
            head=f.marker(first),
            now=10,
            prefs=json.loads(self.files["skip.json"]),
            consent=True,
        )
        self.packet = self.steps[2]
        self.kw = {"packet": self.packet, "head": f.marker(self.packet), "now": 31}
        self.quote = self.files["quotes3.csv"]
        self.keys = ["OW-A", "OW-C"]

    def pending(self):
        return [
            r["sku"] for r in batch.device.apply(self.db, "check", **self.kw)["items"]
        ]

    def approve(self, keys=None, quote=None):
        return batch.accept(
            self.db,
            **self.kw,
            quote=self.quote if quote is None else quote,
            requested=self.keys if keys is None else keys,
        )["accepted"]

    def test_unknown_revision(self):
        with self.assertRaises(ValueError):
            self.approve()
        self.assertEqual(self.pending(), ["OW-A", "OW-C", "OW-G"])

    def test_lists(self):
        self.pending()
        for keys in ([], ["OW-C", "OW-C"], ["OW-G"], [True], ["other"]):
            with self.assertRaises(ValueError):
                self.approve(keys)
        self.assertEqual(len(self.pending()), 3)

    def test_omit_changed(self):
        self.pending()
        result = self.approve(quote=self.quote.replace(b"96000", b"96001", 1))
        self.assertEqual([v["sku"] for v in result], ["OW-C"])
        self.assertEqual(self.pending(), ["OW-A", "OW-G"])

    def test_revoke(self):
        self.pending()
        batch.device.apply(self.db, "revoke", sku="OW-A", now=31)
        self.assertEqual([v["sku"] for v in self.approve()], ["OW-C"])
        self.assertEqual(self.pending(), ["OW-G"])

    def test_race(self):
        self.pending()

        def single():
            return batch.device.apply(
                self.db, "accept", **self.kw, sku="OW-A", quote=self.quote
            )["accepted"]

        with ThreadPoolExecutor(max_workers=4) as pool:
            one = pool.submit(single)
            many = [pool.submit(self.approve) for _ in range(3)]
            events = [v for task in many for v in task.result()]
            if one.result():
                events.append(one.result())
        self.assertEqual(sorted(v["sku"] for v in events), self.keys)
        self.assertEqual(self.pending(), ["OW-G"])

    def test_expire_under_lock(self):
        self.pending()
        with (
            patch.object(batch.device, "clock", side_effect=[31, 32, 100]),
            self.assertRaises(ValueError),
        ):
            batch.accept(self.db, self.packet, self.kw["head"], self.quote, self.keys)
        self.assertEqual(len(self.pending()), 3)

    def test_measurement(self):
        result = bench.read()
        self.assertEqual(list(result), ["first", "repeat"])
        for group in result.values():
            for n in (1, 4, 16, 47):
                self.assertEqual(len(group[n]), 10)

    def test_cold_cli(self):
        for name, raw in self.files.items():
            (self.root / name).write_bytes(raw)
        self.pending()
        batch.device.apply(self.db, "revoke", sku="OW-A", now=31)
        # Use the constant fixture clock just for the offline replay.
        script = """import runpy,sys
from unittest.mock import patch
sys.argv=sys.argv[1:]
with patch("time.time_ns",return_value=31000000):
 runpy.run_path("batch.py",run_name="__main__")
"""
        (self.root / "p").write_bytes(self.packet)
        (self.root / "h").write_bytes(self.kw["head"])
        output = subprocess.check_output(
            [
                sys.executable,
                "-I",
                "-B",
                "-S",
                "-c",
                script,
                "batch.py",
                self.db,
                "p",
                "h",
                "quotes3.csv",
                "requested.json",
            ],
            cwd=self.root,
            timeout=12,
        )
        self.assertEqual([r["sku"] for r in json.loads(output)["accepted"]], ["OW-C"])
