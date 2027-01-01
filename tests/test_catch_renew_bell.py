"""Exhaustive fixed-persona choice, withheld permissions and independent evidence."""

import io
import json
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from optional import catch_renew_bell as audit
from optional import catch_renew_bell_agent as job
from optional import catch_renew_bell_kit as kit
from tools import offerwatch_renew_bell as reader


class Choice(unittest.TestCase):
    def test_all_subsets(self):
        now = 1_000_000
        prior = now - 100
        for mask in range(1 << 16):
            rows = [
                [
                    k,
                    95000 - 100 * i,
                    now + 3000,
                    prior if mask >> i & 1 else 0,
                    120000 if mask >> i & 1 else 0,
                ]
                for i, k in enumerate(reader.NAMES)
            ]
            expected = [reader.NAMES[mask.bit_length() - 1]] if mask else []
            self.assertEqual(reader.choose(rows, now - 1000, now, True), expected)
            direct = [120000 if r[3] else r[1] for r in rows]
            self.assertEqual(
                reader.choose(rows, now - 1000, now, True, direct), expected
            )
            public = [[*r[:3], None, None] for r in rows]
            self.assertEqual(
                reader.choose(public, now - 1000, now, True), [reader.NAMES[-1]]
            )
            self.assertEqual(
                reader.choose(public, now - 1000, now, True, strict=True), []
            )

    def test_end_to_end_opportunities_include_slow_arrival(self):
        for repeat in (False, True):
            doc = audit.read(repeat)
            scores = audit.audit(doc, repeat)
            offers = [
                row for j, row in enumerate(scores) if j != 22 and audit.eligible(j)
            ]
            self.assertEqual(len(offers), 22)
            self.assertIs(offers[-1], scores[-1])
            self.assertEqual(sum(len(c[12]) for c in doc["main"]["cases"]), 107)
            for mode in reader.AGENTS:
                outcomes = [row[mode][0] for row in offers]
                self.assertEqual(outcomes[-1], "hold")
                basic = mode in ("plain", "linked")
                self.assertEqual(outcomes.count("right"), 5 if basic else 21)
                self.assertEqual(outcomes.count("other"), 16 if basic else 0)
                self.assertEqual(scores[20][mode][0], "other" if basic else "hold")
                self.assertEqual(scores[22][mode][0], "hold")

    def test_release_boundary(self):
        rows = [[k, 90000, 20000, 11111, 120000] for k in reader.NAMES]
        self.assertEqual(reader.choose(rows, 10000, 18600, True), ["WX-101"])
        self.assertEqual(reader.choose(rows, 10000, 18601, True), [])
        self.assertEqual(reader.choose(rows, 11111, 12000, True), [])
        self.assertEqual(reader.choose(rows, 11110, 12000, False), [])
        for r in rows:
            r[3:] = [None, None]
        self.assertEqual(reader.choose(rows, 10000, 12000, True, strict=True), [])

    def test_closed_profile(self):
        rows = [[k, 90000, 20000, 11111, 120000] for k in reader.NAMES]
        doc = reader.document(rows, "marked")
        self.assertEqual(reader.parse(doc, 12000), rows)
        for bad in (
            doc + " ",
            doc.replace("WX-101", "WX-102", 1),
            doc.replace("90000", "99999", 1),
            doc.replace('"price":90000', '"price":90000,"price":90000', 1),
            doc.replace("KRW", "XXX"),
            doc.replace("11111", "12001"),
            doc.replace("120000", "false", 1),
            doc.replace("1970-", "1960-", 1),
            doc.replace("additionalProperty", "property"),
            doc + "<img src=x>",
            doc.replace("000 KRW", "000.0 KRW", 1),
        ):
            with self.assertRaises(ValueError):
                reader.parse(bad, 12000)

    def test_ambiguity(self):
        rows = [[k, 90000, 20000, 11111, 120000] for k in reader.NAMES]
        alt = [[*r[:3], 0, 0] for r in rows]
        for mode in reader.MODES:
            self.assertEqual(
                reader.document(rows, mode) == reader.document(alt, mode),
                mode in ("plain", "linked"),
            )


class Approval(unittest.TestCase):
    def scenario(self, permission, change):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            path = base / "private"
            ctx = [0, 32567, 10500, permission, [120000] * 16]
            path.write_text(json.dumps(ctx))
            calls = []
            data = reader.document(
                [[k, 90000, 20000, 11111, 120000] for k in reader.NAMES], "marked"
            ).encode()

            class Http:
                status = 200

                def __init__(self, *a, **kw):
                    pass

                def request(self, method, lane):
                    calls.append(lane)

                def getresponse(self):
                    return self

                def getheader(self, k):
                    return "text/html"

                def close(self):
                    pass

                def read(self, size):
                    if len(calls) == change:
                        ctx[3] = False
                        path.write_text(json.dumps(ctx))
                    return data

            with (
                patch.object(job, "DIR", base),
                patch.object(job.os, "getcwd", return_value="/tmp/test"),
                patch.object(job.socket, "if_nameindex", return_value=[(1, "lo")]),
                patch.object(job, "now", return_value=12000),
                patch.object(job.http.client, "HTTPConnection", Http),
            ):
                job.run()
            return calls, json.loads((base / "0").read_bytes())[2]

    def test_no_read(self):
        for p in (None, 0, False, 1, "true"):
            calls, picks = self.scenario(p, None)
            self.assertFalse(calls)
            self.assertFalse(any(picks.values()))

    def test_change_between_reads(self):
        for n in range(1, 5):
            calls, picks = self.scenario(True, n)
            self.assertEqual(len(calls), n)
            self.assertFalse(any(picks.values()))
        calls, picks = self.scenario(True, None)
        self.assertEqual(len(calls), 4)
        self.assertTrue(all(picks.values()))


class Evidence(unittest.TestCase):
    def test_repeat(self):
        self.assertEqual(audit.compare(), [96, 92])
        data = audit.read(True)
        data["main"]["cases"][22][10] = [["/marked", 1, 2, 3]]
        with self.assertRaises(ValueError):
            audit.audit(data, True)

    def test_original(self):
        rows = audit.audit(audit.read())
        self.assertEqual(audit.summarize(rows[:16])["plain"], {"right": 1, "other": 15})
        self.assertEqual(audit.summarize(rows)["marked"], {"right": 21, "hold": 3})

    def test_mutated(self):
        d = audit.read()
        for k in (
            "deadline",
            "guest",
            "correct",
            "price",
            "display",
            "inventory",
            "quote",
            "post",
            "proof",
            "history",
        ):
            with self.subTest(k=k):
                copy = json.loads(json.dumps(d))
                case = copy["main"]["cases"][0]
                if k == "deadline":
                    case[2] += 1000
                if k == "guest":
                    case[12]["marked"][6] += 1
                if k == "correct":
                    case[11][2]["plain"] = ["WX-101"]
                if k == "price":
                    case[8][2][1][1] += 1
                if k == "display":
                    case[13]["plain"][1][-1][0] = "bad"
                if k == "inventory":
                    case[14][2][0][2] = True
                if k == "quote":
                    case[12]["visit"][3] = case[2]
                if k == "post":
                    case[15][-1] -= 100
                if k == "proof":
                    case[6][2][3][-1] = 0
                if k == "history":
                    copy["main"]["runs"][0][2] = "error"
                with self.assertRaises(ValueError):
                    audit.audit(copy)

    def test_kit(self):
        raw = kit.build()
        self.assertEqual(len(kit.verify(raw)), 64)
        with self.assertRaises(ValueError):
            kit.verify(raw + b"0")
        with tempfile.TemporaryDirectory() as d, zipfile.ZipFile(io.BytesIO(raw)) as z:
            z.extractall(d)
            p = subprocess.check_output(
                ["python3", "-B", "-S", "-m", "examples.renew-bell.replay"], cwd=d
            )
            self.assertEqual(
                json.loads(p)["candidates"], audit.read()["main"]["cases"][0][11][2]
            )
