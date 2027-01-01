"""Consent stays private when reading one offer for a group."""

import io
import json
import tempfile
import unittest
from pathlib import Path

from optional import catch_renew_lotsync_kit as kit
from tests.test_catch_renew_lotsync import frames, sample
from tools import offerwatch_renew_lotsync_group as cohort


class Sharing(unittest.TestCase):
    def test_real_process(self):
        with tempfile.TemporaryDirectory() as tmp:
            app = Path(tmp) / "LotSync.pyz"
            app.write_bytes(kit.app())
            row = cohort.demo(app, io.BytesIO(kit.sample()), kit.profiles())
        self.assertEqual(row["reads"], 6)
        self.assertEqual(
            [x[1:] for x in row["observations"]],
            [[0, 0], [64, 64], [128, 64], [0, 64], [64, 0], [0, 0]],
        )

    def test_consent_and_identity(self):
        data = kit.profiles()
        first = data["watches"][0]
        for rows in (
            [],
            [first, first],
            [first | {"repeat": False}],
            [first | {"repeat": 1}],
            [first | {"id": " "}],
        ):
            with self.assertRaises(ValueError):
                cohort.Group(data | {"watches": rows})

    def test_cancel_and_single_watch_change(self):
        data = kit.profiles()
        g = cohort.Group(data)
        a, b, c, d, e, _ = frames(sample())
        g.apply(a["observed"], a)
        start = g.apply(b["observed"], b)
        self.assertEqual(start["visible"], 64)
        out = g.apply(b["observed"], cancel=["w11_0", "w21_0"])
        self.assertEqual(out["actions"], {"w11_0": ["withdraw", None]})
        self.assertEqual(out["visible"], 63)
        out = g.apply(c["observed"], c)
        self.assertNotIn("w21_0", out["actions"])
        self.assertEqual(out["visible"], 63)
        self.assertFalse(g.apply(d["observed"], d)["actions"])
        self.assertEqual(g.apply(e["observed"], e)["visible"], 0)

    def test_reject_unknown_cancel_and_corrupt_frame_before_apply(self):
        g = cohort.Group(kit.profiles())
        a, b, *_ = frames(sample())
        g.apply(a["observed"], a)
        for cancel in (["stranger"], ["w21_0", "w21_0"]):
            with self.assertRaises(ValueError):
                g.apply(b["observed"], b, cancel=cancel)
        with self.assertRaises(ValueError):
            g.apply(b["observed"], b | {"seq": False}, cancel=["w11_0"])
        self.assertEqual(g.apply(b["observed"], b)["visible"], 64)
        self.assertEqual(g.apply(b["observed"] + 3000)["visible"], 0)

    def test_public_rows_have_no_identifiers(self):
        for packet in frames(sample()):
            self.assertNotIn("w21_", json.dumps(packet))
            self.assertNotIn("cap", json.dumps(packet))
