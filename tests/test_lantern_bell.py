"""Independently check the two timed runs and the user-facing replay."""

import io
import json
import shlex
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from optional import lantern_bell_kit as kit
from optional import lantern_bell_trial as trial
from tools import lantern_bell as agent
from tools import lantern_bell_plugin as plugin


class Trial(unittest.TestCase):
    def test_events(self):
        for repeat, expected in enumerate(
            (
                (
                    [9, 17, 0, 10, 19, 19],
                    [66, 117, 27, 77, 122, 84],
                    [9, 17, 0, 10, 19, 19],
                    [26, 26, 27, 27, 27, 1],
                ),
                (
                    [11, 19, 0, 19, 19, 19],
                    [84, 134, 27, 144, 122, 84],
                    [11, 19, 0, 39, 19, 19],
                    [26, 26, 27, 0, 27, 1],
                ),
            )
        ):
            stats = trial.verify(trial.load(again=repeat), repeat)
            for key, totals in zip(
                ("shown", "reads", "cart"), expected[:3], strict=True
            ):
                self.assertEqual(
                    [trial.totals(rows[1:])[key] for rows in stats.values()], totals
                )
            self.assertEqual([rows[0]["reads"] for rows in stats.values()], expected[3])
            for rows in stats.values():
                self.assertEqual(len(rows), 28)
                self.assertEqual(sum(v["new"] for v in rows), 19)
                for v in rows:
                    self.assertFalse(v["wrong"])
                    self.assertLessEqual(len(v["choices"]), 26 if v is rows[0] else 2)
                    if v["shown"]:
                        self.assertTrue(v["new"])
                        self.assertGreaterEqual(v["visible"], 500)
                        self.assertLess(v["cleared"], 6500)
                        self.assertLessEqual(v["gap"], 100)
            local = stats["local"]
            self.assertEqual(sum(x["shown"] for x in local if x["sku"] == "LOC01"), 8)
            self.assertEqual(sum(x["stale"] for x in stats["stored"]), 20)
            self.assertEqual(
                [
                    t
                    for t, v in enumerate(stats["cap"][1:])
                    if v["new"] and not v["shown"]
                ],
                [] if repeat else [14, 22],
            )

    def test_corruption(self):
        for fault in (
            "list",
            "304",
            "order",
            "id",
            "size",
            "late",
            "screen",
            "backlog",
            "surplus",
            "deny",
            "cart",
        ):
            doc = trial.load(again=True)
            case = doc["cases"][0]
            r = case["reads"][2]
            ticket = r["native"][0]
            if fault == "list":
                r["snapshot"][1]["list"]["tag"] = None
            elif fault == "304":
                case["reads"][3]["snapshot"][1]["list"]["raw"] = "x"
            elif fault == "order":
                doc["orders"]["count"] = 1
            elif fault == "id":
                ticket["cart"][1]["after"]["id"] += 1
            elif fault == "size":
                ticket["cart"][1]["sizes"][2][2] += 1
            elif fault == "late":
                ticket["decision"] += 6500
            elif fault == "screen":
                ticket["screen"][1][0][1] = "other"
            elif fault == "backlog":
                r["backlog"]["cap"] = ["LOC01"]
            elif fault == "surplus":
                r["users"].extend([None, {}])
            elif fault == "deny":
                case["denied"]["off"]["code"] = 200
            else:
                ticket["cart"][1]["after"]["packages"][0]["rates"][0]["selected"] = (
                    False
                )
            with self.subTest(fault=fault), self.assertRaises(ValueError):
                trial.verify(doc, True)

    def test_formats(self):
        for body in (
            b"{}",
            b'{"v":1,"items":{"a":[1,0],"a":[1,0]}}',
            b'{"v":1,"items":{"B":[1,0],"A":[1,0]}}',
            b'{"v":1,"items":{"A":[true,0]}}',
            b'{"v":1,"items":{"A":[1,-1]}}',
            b'{"v":1, "items":{}}',
            b'{"v":1,"items":{"A":[1,0.0]}}',
            b'{"v":1,"items":{"A":[1,0]},"extra":0}',
            b"+" * 16385,
        ):
            with self.assertRaises(ValueError):
                agent.parse(body, agent.etag(body))

    def test_packaged_exercise(self):
        data, html, archive = kit.build()
        self.assertEqual(data, kit.DATA.read_bytes())
        self.assertIn(b"script-src 'sha256-", html)
        self.assertNotIn(b"<script defer", html)
        with (
            tempfile.TemporaryDirectory() as dest,
            zipfile.ZipFile(io.BytesIO(archive)) as z,
        ):
            self.assertIsNone(z.testzip())
            z.extractall(dest)
            root = Path(dest) / kit.NAME
            self.assertEqual((root / "docs/lantern-bell.ko.html").read_bytes(), html)
            self.assertEqual((root / plugin.ZIP.name).read_bytes(), plugin.package())
            with zipfile.ZipFile(root / plugin.ZIP.name) as p:
                self.assertEqual(set(p.namelist()), set(plugin.FILES))
                src = p.read("offerwatch-tag/offerwatch-tag.php")
                self.assertIn(b"Version: 0.2.0", src)
                self.assertIn(b"require_once __DIR__ . '/list.php'", src)
                self.assertIn(b"$current ?? tariff()", src)
            commands = (
                (root / "START.ko.md")
                .read_text()
                .split("```sh\n")[1]
                .split("```")[0]
                .strip()
                .splitlines()
            )
            events = []
            for c in commands:
                args = shlex.split(c)
                self.assertEqual(
                    args[:4], ["python3", "-I", "-B", "tools/lantern_bell_local.py"]
                )
                events.append(
                    json.loads(
                        subprocess.check_output([sys.executable, *args[1:]], cwd=root)
                    )
                )
            self.assertEqual(len(events), 9)
            self.assertEqual(
                [e["check"] for e in events if "check" in e],
                [[], ["LOC01"], ["LOC01"], [], ["LOC01"]],
            )
            self.assertEqual(events[4]["matched_krw"], 100000)
            self.assertEqual(events[-1]["watching"], 0)
