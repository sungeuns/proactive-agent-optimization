"""Check independent evidence, recovery at idle sale boundaries and the portable kit."""

import io
import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import Mock, patch

from optional import lantern_route_kit as kit
from optional import lantern_route_trial as trial
from tools import lantern_route as route


class RouteTest(unittest.TestCase):
    def test_tradeoffs(self):
        m = trial.metrics(trial.load())
        self.assertEqual(
            [v["correct"] for v in m["methods"].values()], [113, 163, 236, 250]
        )
        self.assertEqual(
            m["methods"]["latest"], {"correct": 250, "missed": 0, "wrong": 0}
        )
        self.assertEqual(m["totals"]["only_routes"], 12)
        self.assertEqual(m["totals"]["requested"], 22)
        self.assertEqual(m["totals"]["checks"], 24)
        self.assertEqual(sum(len(s["screens"]) for s in m["trace"]), 15)

    def test_mismatch_in_independent_evidence(self):
        for field in ("zone", "price", "late", "priority", "screen", "withdrawn"):
            with self.subTest(field=field):
                record = trial.load()
                row = record["rows"][1]
                truth = row["truth"][0][1]
                if field == "zone":
                    truth["zone"] = 4
                elif field == "price":
                    truth["cart"]["totals"]["total_price"] = "1"
                elif field == "late":
                    row["agent"][2] = row["public"][1][0]["expires"]
                elif field == "priority":
                    row["public"][1][0]["state"]["zones"].reverse()
                elif field == "screen":
                    row["screens"] = {}
                else:
                    record["faults"]["missed_two"] = False
                with self.assertRaises(ValueError):
                    trial.metrics(record)

    def test_restart_does_not_extend_or_shorten_a_packet(self):
        with (
            tempfile.TemporaryDirectory() as temp,
            patch.object(route, "now", return_value=1000) as clock,
        ):
            path = Path(temp) / "test.db"
            reader = Mock(pid=10, sku="LOC01")
            state = trial.state(trial.SCHEDULE[0])
            data = reader.call.return_value = dict(
                state, signal=["", ""], queries=90, until=10
            )
            first, _ = route.publish(path, reader)
            clock.return_value = 2000
            self.assertIsNone(route.publish(path, reader)[0])
            self.assertEqual(route.publish(path, reader, resume=True)[0], first)
            data["until"] = 5
            self.assertIsNone(route.publish(path, reader, resume=True)[0])
            clock.return_value = first["expires"]
            data["until"] = 100
            self.assertIsNone(route.publish(path, reader, resume=True)[0])

    def test_consumed_boundary_does_not_allow_unmarked_edit(self):
        with (
            tempfile.TemporaryDirectory() as temp,
            patch.object(route, "now", return_value=1000) as clock,
        ):
            path = Path(temp) / "test.db"
            reader = Mock(pid=10, sku="LOC01")
            data = reader.call.return_value = dict(
                trial.state(trial.SCHEDULE[0]), signal=["", ""], queries=90, until=2
            )
            first, _ = route.publish(path, reader)
            self.assertEqual(first["expires"], 2000)
            clock.return_value = 2500
            data["until"] = 100
            self.assertIsNone(route.publish(path, reader, resume=True)[0])
            clock.return_value = 3500
            data["unit"] += 1
            with self.assertRaises(ValueError):
                route.publish(path, reader)
            data["unit"] -= 1
            data["zones"][0]["fee"] += 1
            with self.assertRaises(ValueError):
                route.publish(path, reader)

    def test_portable_demo(self):
        web, archive = kit.build()
        with (
            zipfile.ZipFile(io.BytesIO(archive)) as z,
            tempfile.TemporaryDirectory() as temp,
        ):
            z.extractall(temp)
            root = Path(temp) / kit.NAME
            self.assertEqual((root / "docs/lantern-route.ko.html").read_bytes(), web)
            self.assertEqual(len(json.loads((root / "sample.json").read_bytes())), 25)
            self.assertFalse(any("panel" in name for name in z.namelist()))
            for code, n in (("04524", 6), ("63122", 9), ("4524", None)):
                p = subprocess.run(
                    [
                        sys.executable,
                        "-I",
                        "-B",
                        "tools/lantern_route_demo.py",
                        code,
                        "100000",
                    ],
                    cwd=root,
                    capture_output=True,
                    check=False,
                    timeout=20,
                )
                if n is None:
                    self.assertNotEqual(p.returncode, 0)
                    continue
                self.assertEqual(p.returncode, 0, p.stderr)
                self.assertEqual(len(json.loads(p.stdout)["matches"]), n)
