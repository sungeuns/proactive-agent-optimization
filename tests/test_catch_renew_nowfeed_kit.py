"""The installed-free replay uses public articles and separate local confirmations."""

import io
import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from xml.etree import ElementTree

from optional import catch_renew_nowfeed_kit as kit
from tools import offerwatch_renew_nowfeed_cli as cli

BUILD = ["build", kit.BASE, "Demo", "--approve-public-history"]
WATCH = ["watch", "Demo", "280000"]
FILTER = ["filter", "Demo", "280000"]


def unpack(raw):
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        names = z.namelist()
        if (
            z.testzip()
            or len(names) != len(set(names))
            or any(Path(n).name != n for n in names)
        ):
            raise ValueError
        return {n: z.read(n) for n in names}


def store(*amounts):
    return cli.jsonl(
        {"at": 1798675965747 + i, "amount": v} for i, v in enumerate(amounts)
    )


class Standalone(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = kit.bundle()
        cls.files = unpack(cls.raw)

    def call(self, args, raw, ok=True):
        with tempfile.TemporaryDirectory() as folder:
            p = Path(folder) / "NowFeed.pyz"
            p.write_bytes(self.files[p.name])
            proc = subprocess.run(
                [sys.executable, "-I", "-B", "-S", p.name, *args],
                input=raw,
                capture_output=True,
                cwd=folder,
                timeout=20,
                check=False,
            )
            self.assertEqual(
                (proc.returncode, proc.stderr), (0, b"") if ok else (2, b"hold\n")
            )
            self.assertEqual(list(Path(folder).iterdir()), [p])
            if not ok:
                self.assertEqual(proc.stdout, b"")
            return proc.stdout

    def test_kit(self):
        self.assertEqual(kit.bundle(), self.raw)
        if kit.KIT.exists():
            self.assertEqual(kit.KIT.read_bytes(), self.raw)
        self.assertEqual(len(self.files), 8)
        self.assertEqual(
            self.files["NowFeed.html"], kit.source("docs/renew-nowfeed.ko.html")
        )
        self.assertIn(b"](NowFeed.html)", self.files["README.ko.md"])
        self.assertIn(b"--approve-public-history", self.files["README.ko.md"])

    def test_measured_round_trip(self):
        raw = self.files["store.jsonl"]
        self.assertEqual(len(raw.splitlines()), 86)
        blob = self.call([*BUILD, "--drops"], raw)
        self.assertEqual(
            blob, cli.run([*BUILD, "--drops"], raw.replace(b"\n", b"\r\n"))
        )
        site = unpack(blob)
        self.assertEqual(
            set(site),
            {"atom.xml", "drops.jsonl"} | {f"offer-{i}.html" for i in range(1, 69)},
        )
        self.assertEqual(site["drops.jsonl"], self.files["drops.jsonl"])
        self.assertEqual(len(site["drops.jsonl"].splitlines()), 33)
        articles = [cli.wire.read(site[f"offer-{i}.html"]) for i in range(1, 69)]
        self.assertEqual([a["rev"] for a in articles], list(range(1, 69)))
        self.assertEqual(len({a["at"] for a in articles}), 68)
        out = self.call(FILTER, site["drops.jsonl"])
        self.assertEqual(out, self.files["expected-filter.jsonl"])
        self.assertEqual(len(out.splitlines()), 21)
        self.assertTrue(
            all(row["amount"] <= 280000 < row["previous"] for row in cli.lines(out))
        )
        watched = self.call(WATCH, self.files["readings.jsonl"])
        self.assertEqual(watched, self.files["expected-watch.jsonl"])
        records = list(cli.lines(watched))
        self.assertEqual(len(records), 29)
        self.assertEqual(sum(r["candidate"] for r in records), 13)
        self.assertEqual(
            [r["decision"] for r in records[:4]],
            ["registered", "drop", "continuing", "return"],
        )
        self.assertEqual(sum(r["decision"] == "return" for r in records), 5)
        self.assertEqual(sum(r["decision"] == "repeat" for r in records), 1)

    def test_append_only_and_atom(self):
        base = "http://127.0.0.1:8080/demo/"
        args = ["build", base, *BUILD[2:]]
        first = unpack(self.call(args, store(4000000000, 4000000000)))
        second = unpack(self.call(args, store(4000000000, 4000000000, 1)))
        self.assertEqual(set(first), {"atom.xml", "offer-1.html"})
        self.assertEqual(second["offer-1.html"], first["offer-1.html"])
        for i, site in enumerate((first, second), 1):
            doc = ElementTree.fromstring(site["atom.xml"])
            ns = {"a": "http://www.w3.org/2005/Atom"}
            self.assertEqual(doc.findtext("a:id", namespaces=ns), base + "id/Demo/feed")
            entries = doc.findall("a:entry", ns)
            self.assertEqual(len(entries), 1)
            self.assertEqual(
                entries[0].findtext("a:id", namespaces=ns), base + "id/Demo/" + str(i)
            )
            self.assertEqual(
                entries[0].find("a:link", ns).get("href"), base + f"offer-{i}.html"
            )
        no_drops = unpack(cli.run([*args, "--drops"], store(3, 4)))
        self.assertEqual(no_drops["drops.jsonl"], b"")
        self.assertEqual(self.call(FILTER, b""), b"")

    def test_approval_and_addresses(self):
        for args in (
            BUILD[:-1],
            [*BUILD[:-1], "--drops"],
            [*BUILD, "--other"],
            ["build", kit.BASE, "../A", cli.APPROVE],
        ):
            self.call(args, store(1), False)
        for base in (
            "http://shop.example/",
            "https://a.example/../",
            "https://a.example/a?api_key=secret/",
            "https://a.example#x/",
            "https://a.example:99999/",
            "https://a.example",
            "https://test@a.example/",
            "http://127.0.0.1/",
            "http://127.0.0.1:0/",
            "http://127.0.0.2:8080/",
            "https://a..example/",
        ):
            with self.assertRaises(ValueError):
                cli.run(["build", base, *BUILD[2:]], store(1))

    def test_closed_inputs(self):
        valid = store(4)
        self.call(
            BUILD,
            valid + b'{"amount":1,"at":1798675965748,"account":"secret"}\n',
            False,
        )
        for raw in (
            valid + valid,
            valid + b"\n",
            b"",
            b"\xff",
            valid + b'{"amount":2,"amount":1,"at":1798675965748}',
            store(0),
            store(4000000001),
            store(True),
            store(1.0),
            b" " * 65536 + valid,
            b"x" * (cli.MAX + 1),
            store(*range(1, 4098)),
        ):
            with self.assertRaises(ValueError):
                cli.run(BUILD, raw)
        self.assertEqual(len(unpack(cli.run(BUILD, store(*([1] * 4096))))), 2)

    def test_filter_is_local_and_ordered(self):
        hints = unpack(cli.run([*BUILD, "--drops"], store(11, 10, 8)))["drops.jsonl"]
        values = list(cli.lines(hints))
        for cap, expected in [(7, []), (8, [3]), (10, [2]), (11, [])]:
            out = cli.select(hints, "Demo", cap)
            self.assertEqual(
                [json.loads(line)["rev"] for line in out.splitlines()], expected
            )
        for raw in (
            hints + hints,
            cli.jsonl(reversed(values)),
            hints.replace(b"Demo", b"Other"),
            cli.jsonl([values[0], values[1] | {"at": values[0]["at"]}]),
            cli.jsonl([values[0] | {"cap": 9}]),
        ):
            with self.assertRaises(ValueError):
                cli.run(FILTER, raw)
        self.call(FILTER, hints + hints, False)
        self.call([*FILTER[:-1], "01"], hints, False)

    def test_new_confirmation_and_history(self):
        rows = list(cli.lines(self.files["readings.jsonl"]))
        a, b, c, d = rows[:4]
        bad = b | {"confirmed": b["confirmed"] + 1}
        result = self.call(WATCH, cli.jsonl([a, bad, b, b, bad, a, c, d]))
        self.assertEqual(
            [r["decision"] for r in cli.lines(result)],
            [
                "registered",
                "hold",
                "drop",
                "repeat",
                "hold",
                "old",
                "continuing",
                "return",
            ],
        )
        for bad in (
            b | {"confirmed": None},
            b | {"confirmed": True},
            b | {"article": b["article"] + "<script>"},
            b | {"article": b["article"].replace("Demo", "Other")},
            b | {"account": "private"},
            b | {"article": b["article"].replace("279400", "279401")},
        ):
            with self.assertRaises(ValueError):
                cli.run(WATCH, cli.jsonl([a, b, bad]))
        self.call(WATCH, cli.jsonl([a, b, {"article": "secret"}]), False)
