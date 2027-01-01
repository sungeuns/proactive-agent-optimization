"""The agent should wake only after the delivered amount qualifies."""

import copy
import json
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from optional.woo import live, trigger_replay


def unpack(source):
    observed = json.loads(source.read_bytes())
    origin = observed["origin_ms"]
    rows = [
        row | {"from": row["from"] + origin, "to": row["to"] + origin}
        for row in observed["observations"]
    ]
    events = [observed[k] + origin for k in ("sale_ms", "free_shipping_ms", "end_ms")]
    gateway = {
        "states": observed["trigger_states"],
        "counts": observed["provider_counts"],
        "called_ms": observed["provider_ms"] + origin,
        "calls": [True],
    }
    return observed, rows, events, gateway


class GatewayLive(unittest.TestCase):
    def test_cart_change_without_item_change(self):
        for source in [live.FIRST, live.REPORT]:
            observed, rows, events, gateway = unpack(source)
            self.assertEqual(observed["orders"], 0)
            self.assertEqual(observed["versions"]["woocommerce"], "11.4.1")
            expected = live.summarize(rows, events, gateway)
            self.assertEqual(
                expected,
                {k: v for k, v in observed.items() if k not in ("orders", "versions")},
            )
            self.assertEqual(gateway["states"], [140000, 105000, 90000])
            self.assertEqual(gateway["counts"], [0, 0, 1])
            self.assertFalse(expected["delivery"])
            self.assertEqual(expected["provider_tool_calls"], 0)
            self.assertEqual(expected["model_schema"], trigger_replay.TOOL)
            self.assertEqual(rows[1]["item"], rows[2]["item"])
            self.assertEqual(rows[1]["total"] - rows[2]["total"], 15000)
            self.assertTrue(rows[2]["to"] <= gateway["called_ms"] < events[2])
        self.assertNotEqual(
            unpack(live.FIRST)[0]["origin_ms"], unpack(live.REPORT)[0]["origin_ms"]
        )

    def test_late_incomplete_or_inconsistent_evidence(self):
        _, rows, events, gateway = unpack(live.FIRST)
        for patch_ in (
            {"called_ms": events[2]},
            {"called_ms": None},
            {"calls": []},
            {"counts": [0, 1, 1]},
            {"states": [140000, 90000, 90000]},
        ):
            with self.assertRaises(ValueError):
                live.summarize(rows, events, gateway | patch_)
        for idx, key in ((1, "shipping"), (2, "discount"), (2, "total"), (0, "item")):
            altered = copy.deepcopy(rows)
            altered[idx][key] += 1
            with self.assertRaises(ValueError):
                live.summarize(altered, events, gateway)
        with self.assertRaises(ValueError):
            live.summarize(rows[:2], events, gateway)

    @unittest.skipUnless(hasattr(os, "mkfifo"), "POSIX FIFO required")
    def test_only_a_private_named_pipe_is_mounted(self):
        with (
            TemporaryDirectory() as folder,
            patch.object(
                trigger_replay.shutil, "which", return_value="/runtime/bin/openclaw"
            ),
        ):
            src = Path(folder)
            os.mkfifo(src / "amount", 0o600)
            args = trigger_replay.sandbox(source=src)
            self.assertIn("--unshare-net", args)
            self.assertIn("--clearenv", args)
            self.assertEqual(args[args.index(folder) - 1], "--ro-bind")
            self.assertIn("/feed", args)
            self.assertNotIn(str(Path.home()), args)
            (src / "not-allowed").write_text("extra")
            with self.assertRaises(ValueError):
                trigger_replay.sandbox(source=src)
