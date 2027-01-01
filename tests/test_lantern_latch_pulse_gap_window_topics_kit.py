"""Exercise the archived seller, relay and device, without running guide text."""

import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile

from optional import lantern_latch_pulse_gap_window_topics_kit as kit
from tools import lantern_latch_pulse_gap_window_topics_cli as cli

NAME = "OfferWatch-Topics"
APP = NAME + ".pyz"
OFF = {"sent": False, "scheduled": False, "may_display": False}
STEPS = (
    ("demo", None, None),
    ("cost catalog.csv requests.csv", None, None),
    ("publish catalog.csv requests.csv 5", None, "public.json"),
    ("subscribe catalog.csv private.csv 5", None, None),
    ("route catalog.csv 0", "public.json", "group.json"),
    ("check catalog.csv private.csv 500", "group.json", None),
    ("check catalog.csv private.csv 870", "group.json", None),
    ("check catalog.csv lower.csv 500", "group.json", None),
    ("check catalog.csv revoked.csv 500", "group.json", None),
)


class TopicsKit(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = kit.build()
        kit.verify(cls.raw)
        cls.files = cli.example()
        cls.items = cli.catalog(cls.files["catalog.csv"])
        cls.edits = cli.parse_edits(cls.files["requests.csv"], cls.items)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cwd = Path(tmp.name) / NAME
        with ZipFile(io.BytesIO(self.raw)) as archive:
            expected = {
                "catalog.csv",
                "requests.csv",
                "private.csv",
                "lower.csv",
                "revoked.csv",
                "START.ko.md",
                APP,
            }
            self.assertEqual(
                sorted(archive.namelist()), sorted(NAME + "/" + p for p in expected)
            )
            archive.extractall(tmp.name)

    def invoke(self, *args, body=b"", hold=False):
        proc = subprocess.run(
            [sys.executable, "-I", "-B", "-S", APP, *args],
            cwd=self.cwd,
            env={},
            input=body,
            capture_output=True,
            check=False,
            timeout=5,
        )
        self.assertEqual(proc.stderr, b"")
        self.assertEqual(proc.returncode, 2 if hold else 0)
        self.assertEqual(proc.stdout.count(b"\n"), 1)
        if hold:
            self.assertEqual(json.loads(proc.stdout), {"status": "hold", **OFF})
        return proc.stdout

    def test_deterministic_outer_and_inner_archives(self):
        self.assertEqual(self.raw, kit.build())
        self.assertEqual(kit.FILE.name, NAME + ".zip")
        if kit.FILE.exists():
            self.assertEqual(self.raw, kit.FILE.read_bytes())
        with self.assertRaises(ValueError):
            kit.verify(self.raw + b"changed")
        for filename, raw in self.files.items():
            self.assertEqual((self.cwd / filename).read_bytes(), raw)
        self.assertEqual(
            (self.cwd / "START.ko.md").read_bytes(), kit.GUIDE.read_bytes()
        )
        with ZipFile(self.cwd / APP) as inner:
            modules = [
                "tools/lantern_latch_pulse_gap_window_topics" + x
                for x in (".py", "_cli.py")
            ]
            self.assertCountEqual(
                inner.namelist(), ["__main__.py", "tools/__init__.py", *modules]
            )
            for path in modules:
                self.assertEqual(inner.read(path), (kit.ROOT / path).read_bytes())

    def test_full_nine_step_guide_without_shell(self):
        guide = (self.cwd / "START.ko.md").read_text(encoding="utf8")
        fence = chr(96) * 3
        self.assertEqual(guide.count(fence), 2)
        commands = guide.split(fence + "sh\n")[1].split("\n" + fence)[0].splitlines()
        stdout = []
        for line, (command, src, dst) in zip(commands, STEPS, strict=True):
            expected = "python3 -I -B -S " + APP + " " + command
            if src:
                expected += " < " + src
            if dst:
                expected += " > " + dst
            self.assertEqual(line, expected)
            raw = self.invoke(
                *command.split(), body=(self.cwd / src).read_bytes() if src else b""
            )
            if dst:
                with (self.cwd / dst).open("xb") as output:
                    output.write(raw)
            stdout.append(json.loads(raw))
        demo, cost, public, subscription, group, *results = stdout
        self.assertEqual(demo, cli.demo())
        self.assertEqual(subscription, {"scope": 0})
        self.assertEqual(public, cli.publish(self.items, self.edits, 5))
        self.assertEqual(group, cli.route(public, self.items, 0))
        self.assertEqual(
            (cost["hourly"], cost["three"], cost["publications"]), (2197, 741, 3)
        )
        self.assertEqual(
            cost["widths"]["5"],
            {
                "smallest": 6,
                "largest": 6,
                "deliveries": 24,
                "filtered": 24,
                "full": 40,
                "selective": 205,
            },
        )
        self.assertEqual(results[:2], [demo["5"]["500"], demo["5"]["870"]])
        for row, (ready, fresh, none, stop) in zip(
            results,
            [(1, 0, 1, 0), (0, 1, 1, 0), (0, 0, 2, 0), (0, 0, 1, 1)],
            strict=True,
        ):
            self.assertEqual(
                row,
                dict(
                    status="simulation",
                    packets=3,
                    group_size=6,
                    other_only=1,
                    ready=ready,
                    needs_fresh=fresh,
                    no_entry=none,
                    withdrawn=stop,
                    **OFF,
                ),
            )
        for row in [public, group, cost, *results]:
            for field in OFF:
                self.assertIs(row[field], False)
        self.assertEqual(
            {p.name for p in self.cwd.iterdir()},
            {*self.files, APP, "START.ko.md", "public.json", "group.json"},
        )
        for name, original in self.files.items():
            self.assertEqual((self.cwd / name).read_bytes(), original)

    def test_same_public_packets_independent_private_caps_and_deadlines(self):
        raw = self.invoke("publish", "catalog.csv", "requests.csv", "5")
        group = self.invoke("route", "catalog.csv", "0", body=raw)
        self.assertNotIn(b"limit_krw", group)
        self.assertNotIn(b"revoke_ms", group)
        watch = self.cwd / "private.csv"
        for cap, delay, stop, ready in (
            (98123, 500, "", 0),
            (99000, 869, "", 1),
            (101000, 870, "", 0),
            (99678, 500, 2711630, 0),
            (99678, 500, 2711631, 1),
        ):
            watch.write_bytes(f"item,limit_krw,revoke_ms\nBOOK,{cap},{stop}\n".encode())
            result = self.invoke(
                "check", "catalog.csv", "private.csv", str(delay), body=group
            )
            self.assertEqual(json.loads(result)["ready"], ready)
            for secret in (b"BOOK", str(cap).encode(), b"271163", b"private.csv"):
                self.assertNotIn(secret, result)
        self.assertEqual(
            self.invoke("publish", "catalog.csv", "requests.csv", "5"), raw
        )
        self.assertNotIn(b"99678", raw)
        self.assertEqual(
            self.invoke("subscribe", "catalog.csv", "private.csv", "5"),
            b'{"scope":0}\n',
        )

    def test_routing_discloses_group_and_public_bounds_but_no_other_group_events(self):
        for width, size, packets in ((1, 1, 2), (5, 6, 3), (100, 12, 3)):
            doc = cli.publish(self.items, self.edits, width)
            group = cli.route(doc, self.items, 0)
            cli.load(cli.dump(group), self.items)
            self.assertEqual(group["bounds"], doc["bounds"])
            keys = {x[0] for _, block in group["packets"] for x in block}
            self.assertEqual(
                keys,
                {1: {"BOOK"}, 5: {"BOOK", "MUG"}, 100: {"BOOK", "MUG", "LAMP"}}[width],
            )
            counts = cli.check(group, self.items, self.files["private.csv"], 500)
            self.assertEqual(
                (counts["group_size"], counts["packets"], counts["ready"]),
                (size, packets, 1),
            )
        self.assertEqual(
            cli.subscribe(self.items, 5, b"item,limit_krw,revoke_ms\nLAMP,99500,"), 1
        )

    def test_packaged_errors_hold_without_echoing_secrets(self):
        public = cli.dump(cli.publish(self.items, self.edits, 5))
        group = self.invoke("route", "catalog.csv", "0", body=public)
        (self.cwd / "secret.csv").write_bytes(
            b"item,limit_krw,revoke_ms\nBOOK,99876,9999999999"
        )
        for args, body in (
            ("check catalog.csv secret.csv 500", group),
            ("check catalog.csv private.csv 500", public),
            ("check catalog.csv private.csv 500", group[:-4]),
            ("route catalog.csv 0", group),
            ("route catalog.csv 0", b'{"scope":null,' + public[1:]),
            ("publish catalog.csv requests.csv 2", b""),
            ("subscribe catalog.csv missing-private.csv 5", b""),
            ("send catalog.csv private.csv 500", group),
        ):
            self.invoke(*args.split(), body=body, hold=True)

    def test_invalid_shape_scope_order_and_stale_segments(self):
        original = cli.publish(self.items, self.edits, 5)

        def rejected(path, value):
            doc = json.loads(cli.dump(original))
            node = doc
            for k in path[:-1]:
                node = node[k]
            node[path[-1]] = value
            with self.assertRaises(ValueError):
                cli.load(cli.dump(doc), self.items)

        packets = original["packets"]
        offer = ("packets", 0, 1, 0)
        for path, value in (
            (("scope",), True),
            (("scope",), 0),
            (("sent",), True),
            (("width",), True),
            (("bounds",), original["bounds"][::-1]),
            (("bounds", 0, 1), 96999),
            (("packets",), packets[::-1]),
            (("packets",), packets[:1] * 2),
            (("packets", 1, 1), packets[1][1][::-1]),
            (("packets", 0, 1), packets[0][1] * 2),
            (offer + (2,), 2707000),
            (offer + (2,), 2712001),
            (offer + (3, 0, 0), 99001),
            (offer + (3, 0, 2), 6999),
            (offer + (3, 1, 0), 100000),
            (offer + (3, 1, 2), 9000),
        ):
            with self.subTest(path=path):
                rejected(path, value)
        with self.assertRaises(ValueError):
            cli.check(
                cli.route(original, self.items, 1),
                self.items,
                self.files["private.csv"],
                500,
            )

    def test_csv_bounds_revisions_and_availability(self):
        for item in (
            b"BOOK,0,200",
            b"BOOK,200,100",
            b"BOOK,1,2\nBOOK,3,4",
            b"+BOOK,1,2",
        ):
            with self.assertRaises(ValueError):
                cli.catalog(b"item,low_krw,high_krw\n" + item)
        for cap in ("96999", "101001", "099000", "100000.0", "1" * 13):
            with self.assertRaises(ValueError):
                cli.private(
                    f"item,limit_krw,revoke_ms\nBOOK,{cap},".encode(), self.items
                )
        raw = self.files["requests.csv"]
        for invalid in (
            b"BOOK,3,1000,102000,1",
            b"BOOK,2,0,102000,1",
            b"BOOK,2,1000,99000,1",
            b"BOOK,2,1000,102000,0",
            b"BOOK,2,604800001,102000,1",
        ):
            with self.assertRaises(ValueError):
                cli.parse_edits(
                    raw.replace(b"BOOK,2,1000,102000,1", invalid), self.items
                )
