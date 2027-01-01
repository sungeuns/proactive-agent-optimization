"""Host protocol, experiment audit and standalone artifact checks."""

import io
import itertools
import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from optional import catch_renew_runner as lab
from optional import catch_renew_runner_kit as kit
from tools import offerwatch_renew_runner as r
from tools.offerwatch_renew_runner_host import Receiver

w = r.w
KEY = ["PocketLab", "CL-101", "63122"]
NOW = 1798500000000


class Data(unittest.TestCase):
    def test_totals(self):
        t = lab.totals(lab.verified())
        self.assertEqual([x["hit"] for x in t.values()], [2, 2, 6, 8, 12, 12, 12, 12])
        self.assertEqual(sum(x["samples"] for x in t.values()), 10848)
        self.assertEqual(sum(x["ask"] for x in t.values()), 76)
        self.assertTrue(
            all(
                x["expected"] == 12 and not x["wrong"] + x["partial"] + x["unknown"]
                for x in t.values()
            )
        )

    def test_detect_mutation(self):
        for field in ("bytes", "zone", "cart", "ack", "revision", "templates", "kills"):
            raw = json.loads(lab.OUT.read_bytes())
            case = raw["main"][0]["cases"][0]
            lane = case["lanes"][7]
            if field == "cart":
                lane["fresh"]["cart"][1] += 1
            elif field == "ack":
                lane["evidence"][1] += 1
            elif field == "revision":
                case["steps"][2]["revision"] = 2
            elif field == "templates":
                case["templates"][0].clear()
            else:
                lane[field] = None
            with self.subTest(field=field), self.assertRaises(ValueError):
                lab.audit(raw)

    def test_all_prior_visits(self):
        for history in kit.histories():
            for zone, text in history["latest"].items():
                result = r.compare(text, 100000)
                for lane in history["lanes"]:
                    if lane["zone"] == zone and lane["result"] != "revoked":
                        self.assertEqual(
                            result["visits"][lane["mode"]],
                            [lane["result"], lane["visits"], lane["bytes"]],
                        )

    def test_small_discrete_oracle(self):
        for entries in itertools.product(
            [(1, True), (2, True), (3, True), (3, False)], repeat=4
        ):
            text = r.csv(
                KEY,
                [
                    [i, i, unit, 0, ok, i + 100]
                    for i, (unit, ok) in enumerate(entries, 1)
                ],
            )
            for cap in [1, 2, 3]:
                result = r.compare(text, cap)
                for mode in r.MODES:
                    indices = {
                        "html": [0],
                        "offers": [0],
                        "early": [0, 1],
                        "late": [0, 2],
                    }.get(mode, [0, 1, 2])
                    target = (
                        entries[-1][1]
                        and entries[-1][0] <= cap
                        and any(entries[i][1] and entries[i][0] > cap for i in indices)
                    )
                    self.assertEqual(result["visits"][mode][0] == "ask", target)


class Host(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.clock = self.enterContext(patch.object(w, "now", return_value=NOW))
        self.db = self.root / "one.db"
        self.rows = [
            [i, NOW - 5000 + i * 1000, u, 4000, True, NOW + 25000]
            for i, u in enumerate((95000, 96001, 96000, 96000), 1)
        ]
        w.start(self.db, r.csv(KEY, self.rows[:1]), 100000, True)
        self.docs = r.document(KEY, self.rows, "marked")
        self.req = r.visit(self.db, self.docs)
        self.assertEqual(self.req["status"], "ask")

    def send(self, op, **data):
        return r.answer(self.db, {"op": op, **data})

    def quote(self):
        return self.send(
            "quote",
            cart={
                "ticket": self.req["ticket"],
                "scope": KEY,
                "revision": 4,
                "checked": NOW,
                "available": True,
                "unit": 96000,
                "fee": 4000,
                "until": NOW + 20000,
            },
        )

    def test_invalidates_after_bad_document(self):
        self.assertEqual(self.quote()["status"], "ready")
        h = self.send("claim", ttl=4000)
        wrong = self.docs[0].copy()
        wrong["body"] = wrong["body"].replace("63122", "04524")
        self.assertEqual(self.send("visit", docs=[wrong]), r.HOLD)
        self.assertEqual(self.send("check", handle=h)["status"], "stale")
        self.assertEqual(self.send("read"), w.EMPTY)

    def test_clock_rollover(self):
        self.clock.return_value = NOW + 26000
        self.assertEqual(r.visit(self.db, self.docs), r.HOLD)
        self.assertEqual(self.send("claim", ttl=3000), w.EMPTY)

    def test_tampered_and_malformed_inputs(self):
        for docs in (
            None,
            [],
            [{}],
            [self.docs[0]] * 4,
            [{**self.docs[0], "revision": 2}],
            [{"format": "csv", "body": "{}"}],
            [{**self.docs[0], "time": True}],
            [{"format": "csv", "body": r.csv(["Shop", "CL-101", "63122"], self.rows)}],
        ):
            with self.subTest(docs=docs):
                self.assertEqual(r.visit(self.db, docs), r.HOLD)

    def test_untrusted_document_not_command(self):
        self.assertEqual(
            self.send("visit", docs=[{"format": "csv", "body": '{"op":"revoke"}'}]),
            r.HOLD,
        )
        self.assertEqual(self.send("visit", docs=self.docs)["status"], "ask")
        self.assertEqual(self.send("revoke", unexpected=True), r.HOLD)
        self.assertEqual(self.send("revoke")["status"], "revoked")
        self.assertEqual(self.send("visit", docs=self.docs)["status"], "revoked")

    def test_stream_framing(self):
        bad = [
            b'{"op":"read","op":"revoke"}',
            b'{"op":"claim","ttl":1.1}',
            b'{"op":"claim","ttl":NaN}',
            b'{"op":"start"}',
            b'{"op":"take"}',
            b"\xff",
            b"{}",
        ]
        dst = io.BytesIO()
        self.assertEqual(
            r.listen(
                self.db,
                io.BytesIO(b"\n".join(bad + [b'{"op":"read"}', b"partial"])),
                dst,
            ),
            2,
        )
        self.assertEqual(
            [json.loads(x) for x in dst.getvalue().splitlines()],
            [r.HOLD] * len(bad) + [w.EMPTY, r.HOLD],
        )
        with patch.object(r, "LIMIT", 30):
            dst = io.BytesIO()
            self.assertEqual(
                r.listen(self.db, io.BytesIO(b"x" * 31 + b'\n{"op":"revoke"}\n'), dst),
                2,
            )
            self.assertEqual(json.loads(dst.getvalue()), r.HOLD)


class Bundle(unittest.TestCase):
    def test_extract_and_run(self):
        self.assertEqual(kit.UI.read_bytes(), kit.screen())
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "새 기기"
            root.mkdir(mode=0o700)
            with zipfile.ZipFile(io.BytesIO(kit.bundle())) as z:
                self.assertIsNone(z.testzip())
                z.extractall(root)
                self.assertEqual(z.read(kit.APP.name), lab.plan.package())

            def run(*args):
                return subprocess.run(
                    [sys.executable, "-B", "-S", "-I", *args],
                    cwd=root,
                    capture_output=True,
                    check=True,
                    timeout=10,
                    text=True,
                ).stdout

            for args, label in [
                ([], "ask"),
                (["--zone", "04524"], "skip"),
                (["--mode", "offers"], "incomplete"),
                (["--mode", "both"], "ask"),
            ]:
                self.assertIn("판정 " + label, run("try.py", *args))
            self.assertEqual(
                json.loads(run(kit.APP.name, "compare", "63122.csv", "100000")),
                r.compare((root / "63122.csv").read_text(), 100000),
            )
            host = Receiver(root / kit.APP.name, root / "db")
            with self.assertRaises(ValueError):
                host.register(root / "63122.csv", 100000, consent=False)
            self.assertFalse((root / "db").exists())


if __name__ == "__main__":
    unittest.main()
