"""Check shared seller histories from raw catalogs through the isolated reader."""

import json
import re
import shlex
import subprocess
import sys
import unittest
import zipfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from optional import lantern_latch_pulse_pool_kit as kit
from tools import lantern_latch_pulse_history as h
from tools import lantern_latch_pulse_pool_cli as cli

START = datetime(2020, 1, 1, tzinfo=UTC)


def sheet(second, totals, *, tab=False):
    stamp = (START + timedelta(seconds=second)).isoformat()
    rows = ["id,price,shipping,availability,observed_at,mpn,title"]
    rows.extend(
        f"{sku},{total - 4} KRW,KR:::4 KRW,in_stock,{stamp},private-id-{sku},private-copy"
        for sku, total in totals.items()
    )
    text = "\n".join(rows) + "\n"
    return (text.replace(",", "\t") if tab else text).encode()


def publish(rows, **opts):
    return h.publish(rows, **({"series": "Cafe"} | opts))


def split(rows, **opts):
    first = publish(rows[:1], **opts)
    return first, publish(rows[1:], previous=first, **opts)


def restamp(doc):
    # Exercise schema checks independently of accidental-damage checks.
    return h.p.encode({"doc": doc, "stamp": h.p.digest(doc)})


class History(unittest.TestCase):
    def test_one_publication_many_private_budgets(self):
        before = sheet(0, {"A": 99, "B": 120})
        rows = [
            before,
            sheet(1, {"B": 120, "A": 110}, tab=True),
            sheet(2, {"A": 100, "B": 119}),
        ]
        first, latest = split(rows)
        a = h.review(first, latest, {"A": 100})
        b = h.review(first, latest, {"A": 110, "B": 119})
        self.assertEqual(
            a,
            {
                "pending": {"A": {"origin": 3, "through": 3, "total": 100}},
                "through": 3,
                "unknown": [],
                "current_only": [],
                "observed_at_ms": 1577836802000,
                "may_display": False,
                "sent": False,
            },
        )
        self.assertEqual(b["pending"], {"B": {"origin": 3, "through": 3, "total": 119}})
        self.assertEqual(b["current_only"], ["B"])
        self.assertEqual(h.review(first, latest, {"A": 100}), a)
        self.assertEqual(h.review(first, latest, {"A": 314159})["pending"], {})
        for raw in (first, latest):
            self.assertNotRegex(
                raw, rb"private-|314159|budget|caps|pending|watcher|agent"
            )
            self.assertEqual(set(json.loads(raw)), {"doc", "stamp"})
            data = h.inspect(raw)
            self.assertEqual(
                set(data),
                {
                    "format",
                    "series",
                    "identity",
                    "seq",
                    "at",
                    "policy",
                    "slots",
                    "parents",
                    "terms",
                    "prices",
                    "history",
                },
            )
            self.assertRegex(data["identity"], r"^[0-9a-f]{64}$")
            self.assertEqual(
                (data["format"], data["policy"], data["slots"]),
                ("kr-guest-history-1", "shared", 4),
            )
        self.assertEqual(data["terms"], {"A": [96, 4, None], "B": [115, 4, None]})
        self.assertEqual(
            data["history"], [[0, [[110, 2], [100, 3]]], [0, [[120, 2], [119, 3]]]]
        )
        self.assertEqual(data["parents"], [[1, h.p.digest(h.inspect(first))]])
        self.assertEqual(latest, publish(rows[1:], previous=first))

    def test_last_reentry_current_only_and_uncertainty_are_distinct(self):
        rows = [
            sheet(i, {"A": a, "B": b, "C": c})
            for i, (a, b, c) in enumerate(
                (
                    (105, 99, 105),
                    (98, 104, 99),
                    (110, 100, 98),
                    (100, 99, 97),
                    (99, 98, 110),
                )
            )
        ]
        caps = dict.fromkeys("ABC", 100)
        # K=2 loses the witnesses for A and B, C is currently over budget.
        report = h.review(*split(rows, policy="fixed", slots=2), caps)
        self.assertEqual(report["unknown"], ["A", "B"])
        self.assertEqual(report["current_only"], ["A"])
        self.assertFalse(report["pending"])
        report = h.review(*split(rows, slots=4), caps)
        self.assertEqual(report["unknown"], [])
        self.assertEqual(report["current_only"], ["A"])
        self.assertEqual(
            report["pending"],
            {
                "A": {"origin": 4, "through": 5, "total": 99},
                "B": {"origin": 3, "through": 5, "total": 98},
            },
        )

    def test_expired_old_evidence_never_authorizes_display(self):
        earlier = (
            sheet(0, {"A": 124})
            .replace(b",price,", b",price,sale_price,sale_price_effective_date,")
            .replace(
                b",120 KRW,",
                b",120 KRW,95 KRW,2020-01-01T00:00:01Z/2020-01-01T00:00:03Z,",
            )
        )
        sale = earlier.replace(b"T00:00:00+00:00", b"T00:00:01+00:00")
        expired = earlier.replace(b"T00:00:00+00:00", b"T00:00:04+00:00")
        first, latest = split([earlier, sale])
        self.assertEqual(h.inspect(first)["terms"]["A"], [120, 4, None])
        self.assertEqual(h.inspect(latest)["terms"]["A"], [95, 4, 1577836803000])
        report = h.review(first, latest, {"A": 100})
        self.assertEqual(report["pending"]["A"]["origin"], 2)
        self.assertIs(report["sent"], False)
        self.assertIs(report["may_display"], False)
        after = publish([expired], previous=latest)
        self.assertEqual(h.review(first, after, {"A": 100})["pending"], {})
        with patch.object(h.p.f, "now", return_value=1577836800999):
            with self.assertRaises(ValueError):
                h.inspect(latest)
            with self.assertRaises(ValueError):
                publish([sale])

    def test_ancestry_counts_publications_instead_of_observations(self):
        rows = [sheet(i, {"A": 110 if i == 0 else 90}) for i in range(36)]
        chain = [publish(rows[:1])]
        for i in range(1, 34):
            chain.append(publish(rows[i : i + 1], previous=chain[-1]))
        self.assertEqual(
            h.review(chain[0], chain[32], {"A": 100})["pending"]["A"]["origin"], 2
        )
        self.assertEqual(
            [seq for seq, _ in h.inspect(chain[33])["parents"]], list(range(33, 1, -1))
        )
        with self.assertRaises(ValueError):
            h.review(chain[0], chain[33], {"A": 100})
        self.assertFalse(h.review(chain[1], chain[33], {"A": 100})["pending"])
        batched = publish(rows[1:], previous=chain[0])
        self.assertEqual(
            h.review(chain[0], batched, {"A": 100})["pending"]["A"]["through"], 36
        )
        # Same prices and sequence number but a different checkpoint lineage.
        unrelated = publish(rows[:2])
        with self.assertRaises(ValueError):
            h.review(unrelated, chain[2], {"A": 100})

    def test_fail_closed_on_mixed_sources_or_invalid_caps(self):
        rows = [sheet(i, {"A": 110 - i, "B": 85}) for i in range(3)]
        first, latest = split(rows)
        for settings in ({"series": "Other"}, {"slots": 8}, {"policy": "fixed"}):
            with self.assertRaises(ValueError):
                publish(rows[1:], previous=first, **settings)
            with self.assertRaises(ValueError):
                h.review(first, split(rows, **settings)[1], {"A": 100})
        for settings in (
            {"series": "bad/path"},
            {"policy": "oldest"},
            {"slots": True},
            {"slots": 3},
        ):
            with self.assertRaises(ValueError):
                publish(rows, **settings)
        for caps in ({}, {"A": False}, {"A": 100.0}, {"B": 0}, {"A": 100, "C": 99}):
            with self.assertRaises(ValueError):
                h.review(first, latest, caps)
        for pair in ((first, first), (latest, first), (first, publish(rows))):
            with self.assertRaises(ValueError):
                h.review(*pair, {"A": 100})
        for bad in (
            rows[0],
            sheet(-1, {"A": 104, "B": 86}),
            sheet(1, {"A": 90}),
            rows[1].replace(b"private-id-A", b"another"),
            rows[1].replace(b"in_stock", b"out_of_stock"),
            rows[1].replace(b" KRW", b" USD"),
            rows[1].replace(b"KR:::", b"US:::"),
            rows[1].replace(b"B,", b"a,"),
            b"unparseable",
        ):
            with self.assertRaises(ValueError):
                publish([bad], previous=first)
            with self.assertRaises(ValueError):
                h.plan([rows[0], bad])
        with self.assertRaises(ValueError):
            publish([], previous=first)

    def test_malformed_bodies_even_with_recomputed_stamp(self):
        first, latest = split([sheet(i, {"A": 105 - i}) for i in range(3)])
        doc = h.inspect(latest)
        for bad in (
            b"",
            latest[:-1],
            latest.replace(b"Cafe", b"Shop"),
            b'{"doc":{},"doc":{}}',
            b"[]",
        ):
            with self.assertRaises(ValueError):
                h.inspect(bad)
        for edits in (
            {"format": "unrecognized"},
            {"extra": True},
            {"identity": "z" * 64},
            {"at": doc["at"] + 1},
            {"seq": True},
            {"slots": 1},
            {"policy": "oldest"},
            {"terms": {}},
            {"terms": {"A": [100, 3, doc["at"]]}},
            {"terms": {"A": [100, 3, doc["at"] + 1]}},
            {"terms": {"A": [104, -1, None]}},
            {"terms": {"A": [99, 3, None]}},
            {"prices": {"A": 103.0}},
            {"history": [[0, [[103, 1], [103, 3]]]]},
            {"history": [[0, [[104, 3]]]]},
            {"parents": [[True, "0" * 64]]},
            {"parents": [[3, "0" * 64]]},
            {"parents": [[2, "0" * 64], [2, "0" * 64]]},
            {"parents": [[1, "bad"]]},
            {"parents": [[1, "0" * 64]] * 33},
        ):
            with self.subTest(edits=edits), self.assertRaises(ValueError):
                h.inspect(restamp(doc | edits))
        with self.assertRaises(ValueError):
            h.review(first, restamp(doc | {"parents": [[1, "0" * 64]]}), {"A": 104})

    def test_plan_uses_peak_simultaneous_space_at_any_prefix(self):
        # Different products need space at different times. Both finish flat.
        paths = (
            [106, 105, 104, 103, 102, 120, 120],
            [120, 120, 120, 120, 120, 119, 121],
        )
        rows = [
            sheet(i, dict(zip("AB", pair, strict=True)))
            for i, pair in enumerate(zip(*paths, strict=True))
        ]
        self.assertEqual(
            h.plan(rows),
            {
                "fixed_required": 10,
                "shared_required": 6,
                "fixed_slots": 8,
                "shared_slots": 4,
                "items": 2,
                "observations": 7,
                "may_display": False,
                "sent": False,
            },
        )
        for batch in ([], rows[:1]):
            with self.assertRaises(ValueError):
                h.plan(batch)
        long = [sheet(i, {"BOOK": 200 - i}) for i in range(33)]
        plan = h.plan(long)
        self.assertEqual((plan["fixed_required"], plan["shared_required"]), (33, 33))
        self.assertIsNone(plan["fixed_slots"])
        self.assertIsNone(plan["shared_slots"])

    def test_plan_scope_limits(self):
        # Bypass repeated CSV parsing to exercise just the planner's two guardrails.
        def fake(i):
            return i, {"A": 100}, None, "batch"

        with patch.object(h.local, "_read", fake):
            self.assertEqual(h.plan(range(1, 10001))["observations"], 10000)
            with self.assertRaises(ValueError):
                h.plan(range(1, 10002))

        def descending(i):
            return i, {str(k): 2000 - i for k in range(1000)}, None, "batch"

        with patch.object(h.local, "_read", descending), self.assertRaises(ValueError):
            h.plan(range(1, 1002))
        excessive = sheet(1, {f"A{k}": 110 for k in range(2001)})
        with self.assertRaises(ValueError):
            publish([excessive])


class Archive(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(TemporaryDirectory())
        self.root = Path(tmp).resolve()
        self.archive = self.root / kit.NAME
        self.archive.write_bytes(kit.build())

    def command(self, *args, ok=True):
        result = subprocess.run(
            [sys.executable, "-I", "-B", kit.NAME, *args],
            cwd=self.root,
            input=b"",
            env={
                "HOME": str(self.root),
                "TMPDIR": str(self.root),
                "PATH": "/usr/bin:/bin",
            },
            capture_output=True,
            check=False,
            timeout=8,
        )
        if ok:
            self.assertEqual(result.returncode, 0, result.stderr[:300])
            self.assertFalse(result.stderr)
            self.assertTrue(result.stdout.endswith(b"\n"))
            return result.stdout
        self.assertEqual(result.returncode, 2)
        self.assertFalse(result.stdout)
        self.assertNotRegex(result.stderr, rb"Traceback|private-id|314159")

    def test_actual_guide_and_embedded_example_in_empty_folder(self):
        built = self.archive.read_bytes()
        self.assertEqual(kit.build(), built)
        kit.verify(built)
        with zipfile.ZipFile(self.archive) as z:
            self.assertIsNone(z.testzip())
            self.assertEqual(z.read("START.ko.md"), kit.GUIDE.read_bytes())
            self.assertEqual(z.namelist(), sorted(set(z.namelist())))
            guide = z.read("START.ko.md").decode()
            for path in z.namelist():
                self.assertFalse(Path(path).is_absolute() or ".." in Path(path).parts)
                if path.startswith("example/"):
                    (self.root / Path(path).name).write_bytes(z.read(path))
        actual = [(self.root / f"day{i}.csv").read_bytes() for i in range(1, 7)]
        self.assertEqual(actual, list(cli.examples()))
        self.assertEqual(actual[0], guide.split("```csv\n")[1].split("```")[0].encode())
        lines = [
            line
            for group in re.findall(r"```sh\n(.*?)```", guide, re.DOTALL)
            for line in group.splitlines()
            if line
        ]
        outputs = []
        for line in lines:
            cmd, _, target = line.partition(" > ")
            args = shlex.split(cmd)
            self.assertEqual(args[:4], ["python3", "-I", "-B", kit.NAME])
            raw = self.command(*args[4:])
            outputs.append(json.loads(raw))
            if target:
                self.assertIn(target, ("first.json", "latest.json"))
                with (self.root / target).open("xb") as stream:
                    stream.write(raw)
        demo, plan, first, latest, review = outputs
        self.assertEqual(plan, demo["plan"])
        self.assertEqual((plan["shared_required"], plan["fixed_required"]), (6, 10))
        self.assertEqual((plan["shared_slots"], plan["fixed_slots"]), (4, 8))
        self.assertEqual((first["doc"]["seq"], latest["doc"]["seq"]), (1, 6))
        self.assertEqual(demo["fixed"]["unknown"], ["BOOK"])
        self.assertFalse(demo["fixed"]["pending"])
        self.assertEqual(demo["shared"], review)
        self.assertEqual(
            review["pending"], {"BOOK": {"origin": 3, "through": 6, "total": 98000}}
        )
        self.assertFalse(
            review["unknown"]
            or review["current_only"]
            or review["sent"]
            or review["may_display"]
        )
        self.assertFalse((self.root / "tools").exists())

    def test_malformed_or_mixed_files_produce_no_partial_output(self):
        for i, price in enumerate((110, 100)):
            (self.root / f"row{i}").write_bytes(sheet(i, {"A": price}))
        opts = ("publish", "--series", "Cafe")
        first = self.command(*opts, "row0")
        (self.root / "first").write_bytes(first)
        self.command(*opts, "--previous", "first", "row0", ok=False)
        self.command(
            *opts, "--previous", "first", "--policy", "fixed", "row1", ok=False
        )
        self.command("plan", "row1", "row0", ok=False)
        self.command("plan", "row0", "missing", ok=False)
        self.command(*opts, "--slots", "3", "row0", ok=False)
        self.command(*opts, "--ser", "Other", "row0", ok=False)
        latest = self.command(*opts, "--previous", "first", "row1")
        (self.root / "latest").write_bytes(latest)
        self.assertNotRegex(first + latest, rb"private-id|private-copy|314159")
        for raw in (
            b'{"A":314159,"A":100}',
            b'{"A":true}',
            b'{"B":314159}',
            b'{"A":314159}' + b" " * 196608,
        ):
            (self.root / "limits").write_bytes(raw)
            self.command("review", "first", "latest", "limits", ok=False)
        self.assertEqual(first, (self.root / "first").read_bytes())
        self.assertEqual(latest, (self.root / "latest").read_bytes())
