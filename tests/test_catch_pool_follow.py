"""One newer read, including silence, withdrawal, partial failure and timeouts."""

import asyncio
import io
import json
import unittest
import zipfile
from pathlib import Path

from optional import catch_batch_kit as kit
from optional import catch_pool_follow as trial


class Follow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = json.loads(trial.live.FILE.read_bytes())

    def run_pair(self, **kw):
        return asyncio.run(trial.run(self.doc, join=True, **kw))

    def test_delay_boundary(self):
        for path in (trial.live.FILE, trial.live.REPEAT):
            out = asyncio.run(trial.sweep(json.loads(path.read_bytes())))
            for name, success in (("steady", 6), ("changed", 3)):
                for delay, early, late in out[name]:
                    self.assertEqual(
                        (early, late), (success, success) if delay <= 600 else (0, 0)
                    )

    def test_no_new_request_when_alone(self):
        a, b, calls = self.run_pair(later=0)
        self.assertEqual((a, b, calls), (["matched"] * 6, [], 1))

    def test_cannot_use_first_after_invalidation(self):
        a, b, calls = self.run_pair(invalid=True)
        self.assertEqual(a, ["hold"] * 6)
        self.assertEqual(tuple(b), trial.EXPECTED)
        self.assertEqual(calls, 2)

    def test_cancelled_all_never_reverts_or_refetches(self):
        a, b, calls = self.run_pair(stopped=range(6))
        self.assertEqual((a, calls), (["hold"] * 6, 1))
        self.assertTrue(all(isinstance(e, asyncio.CancelledError) for e in b))

    def test_partial_cancellation(self):
        a, b, calls = self.run_pair(stopped=(1, 3, 5))
        self.assertEqual(tuple(a), trial.EXPECTED)
        self.assertEqual(tuple(b[::2]), trial.EXPECTED[::2])
        self.assertEqual(calls, 2)

    def test_empty_followup(self):
        a, b, calls = self.run_pair(broken=True)
        self.assertEqual((a, b, calls), (["unavailable"] * 6, ["unavailable"] * 6, 2))

    def test_kit(self):
        with zipfile.ZipFile(io.BytesIO(kit.package())) as z:
            self.assertEqual(
                z.read("tools/offerwatch_catch_pool_follow.py"),
                Path(trial.follow.__file__).read_bytes(),
            )
