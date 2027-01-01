"""The preserved tool output, private ranking and reader contract are distinct checks."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from optional import catch_renew_firstplan_field as study

reader = study.reader
lab = study.lab


def encode(value):
    return json.dumps(value, ensure_ascii=False).encode()


class Tool(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.result = study.check()
        cls.records = cls.result["paired"]

    def test_real_calls(self):
        totals = self.result["measured"]
        self.assertEqual(
            (totals["fetch"], totals["cacheHits"], totals["gets"], totals["reads"]),
            (1584, 448, 1136, 10),
        )
        self.assertEqual(
            self.result["adapter"],
            {"fetch": 16, "gets": 12, "exact": 8, "heldCache": 4, "heldTruncated": 4},
        )

    def test_fresh_addresses(self):
        for plan in lab.PLANS:
            for suffix in ("", "/fill"):
                live = self.records[plan + "/clock" + suffix]
                self.assertEqual(live, self.records[plan + "/off" + suffix])
                self.assertEqual(live["gets"], 14)
                self.assertEqual(live["correct"], 22)
                self.assertEqual(self.records[plan + "/same" + suffix]["gets"], 0)

    def test_correction(self):
        self.assertEqual(self.records["amend/hold"]["correct"], 8)
        self.assertEqual(self.records["amend/hold/fill"]["correct"], 16)
        self.assertEqual(self.records["amend/edge"]["correct"], 22)
        self.assertEqual(self.records["amend/edge"]["calls"], 34)
        self.assertEqual(self.records["all/hold"]["correct"], 24)
        self.assertEqual(self.records["all/hold"]["calls"], 26)
        self.assertEqual(self.records["one/edge"]["correct"], 22)
        self.assertEqual(self.records["one/edge"]["gets"], 10)

    def test_controls(self):
        self.assertEqual(
            self.result["priorOnly"],
            {
                "opportunities": 28,
                "correct": 11,
                "wrong": 0,
                "cartGets": 84,
                "errors": 3,
            },
        )
        for case, row in self.records.items():
            with self.subTest(case=case):
                self.assertEqual(row["opportunities"], 28)
                self.assertEqual(row["wrong"], 0)
                self.assertLessEqual(row["calls"], 84)
                self.assertEqual(row["calls"], row["fetch"] + row["cartGets"])
                self.assertEqual(row["enrollGets"], 2)
                if "/fill" in case:
                    self.assertEqual(row["calls"], 84)
                    self.assertGreaterEqual(
                        row["correct"],
                        self.records[case.removesuffix("/fill")]["correct"],
                    )

    def test_short_json_larger_tool_text(self):
        for mode in lab.MODES:
            a, b = [
                self.result["longCalendars"][f"{fmt}/{mode}/4096"]["32"]
                for fmt in lab.FORMATS
            ]
            self.assertLess(b["bodyBytes"], a["bodyBytes"])
            self.assertGreater(b["fullChars"], a["fullChars"])
            self.assertEqual((a["read"], b["read"]), (0, 1))

    def test_caches_must_return_observed_documents(self):
        raw = json.loads(study.RAW.read_bytes())
        raw["out"][1]["text"] = raw["out"][10]["text"]
        self.assertRaises(ValueError, study.verify, raw, lab.stores())
        raw = json.loads(study.RAW.read_bytes())
        raw["out"][1]["gets"] = 1
        self.assertRaises(ValueError, study.verify, raw, lab.stores())

    def test_cart_retry_not_free(self):
        trial = study.cart_set(lab.stores()[0], 5)
        choices = sorted(trial[1])
        self.assertEqual(len(choices), 1)
        self.assertEqual(study.score_carts(trial, choices, 1)["correct"], 0)
        after = study.score_carts(trial, choices, 2)
        self.assertEqual(
            [after[k] for k in ("correct", "cartGets", "errors")], [1, 2, 1]
        )


class Message(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.frames = [
            r["message"] for r in json.loads(study.BRIDGE_RAW.read_bytes())["out"]
        ]
        cls.jobs = list(study.bridge.examples())

    def read(self, index, edits=None, **kwargs):
        msg = self.frames[index]
        doc = self.jobs[index][0]
        options = {
            "store": doc["store"],
            "url": msg["url"],
            "now": doc["asof"],
        } | kwargs
        return reader.consume(encode(msg | (edits or {})), **options)

    def test_equivalent_decoding(self):
        for i in (0, 2):
            for j in (0, 4, 8, 12):
                self.assertEqual(self.read(i + j), self.jobs[i][0])

    def test_cannot_reuse_cached_after_correction(self):
        self.assertRaises(ValueError, self.read, 1)
        first = self.read(0)
        self.assertEqual(self.read(1, allow_cache=True), first)
        newer = self.read(2, previous=first)
        self.assertNotEqual(first, newer)
        self.assertRaises(ValueError, self.read, 1, allow_cache=True, previous=newer)
        for i in (3, 7, 11, 15):
            self.assertRaises(ValueError, self.read, i, allow_cache=True)

    def test_binding_and_expiry(self):
        doc = self.jobs[0][0]
        for change in (
            {"store": "wrong"},
            {"url": "https://shop.example/other"},
            {"now": doc["asof"] - 1},
            {"now": doc["until"]},
        ):
            with self.subTest(change=change):
                self.assertRaises(ValueError, self.read, 0, **change)
        self.assertEqual(self.read(0, now=doc["until"] - 1), doc)

    def test_bad_envelopes(self):
        text = self.frames[0]["text"]
        for field, invalid in {
            "finalUrl": "https://shop.example/redirect",
            "status": 200.0,
            "truncated": 0,
            "spill": {},
            "externalContent": {},
            "contentType": "text/plain",
            "cached": 1,
            "extractMode": "plain",
            "text": text[:-7],
        }.items():
            with self.subTest(field=field):
                self.assertRaises(ValueError, self.read, 0, {field: invalid})
        for invalid in (
            text + text,
            text.replace("무료배송", "할인"),
            text.replace("원 이상", "원 미만"),
            text.replace("Web Fetch", "User"),
        ):
            self.assertRaises(ValueError, self.read, 0, {"text": invalid})

    def test_bad_calendar_or_duplicate(self):
        html = self.frames[0]["text"]
        for changed in (
            html.replace("96,000", "96,0"),
            html.replace("lab0", "lab0</p>"),
        ):
            self.assertRaises(ValueError, self.read, 0, {"text": changed})
        body = self.frames[8]["text"].replace('"store":', '"store":"lab0","store":')
        self.assertRaises(ValueError, self.read, 8, {"text": body})
        msg = encode(self.frames[0])
        self.assertRaises(
            ValueError,
            reader.consume,
            b'{"status":200,' + msg[1:],
            url=self.frames[0]["url"],
            now=self.jobs[0][0]["asof"],
            store="lab0",
        )

    def test_packaged_reader(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            for mod, name in (
                (study.app, "Plan.py"),
                (study.app.terms, "Terms.py"),
                (reader, "Reader.py"),
            ):
                (base / name).write_bytes(Path(mod.__file__).read_bytes())
            output = subprocess.check_output(
                [sys.executable, "-B", "-S", "Reader.py", "demo"], cwd=base
            )
            self.assertEqual(json.loads(output), reader.demo())
            # Replay the observed envelope against its own synthetic test clock.
            cmd = [
                "import Reader,json,sys",
                "msg=json.load(sys.stdin)",
                "Reader.time.time=lambda:1798696248",
                "sys.argv=['Reader.py','read','--url',msg['url'],'--store','lab0']",
                "import io",
                "sys.stdin=io.TextIOWrapper(io.BytesIO(json.dumps(msg).encode()))",
                "Reader.main()",
            ]
            output = subprocess.check_output(
                [sys.executable, "-B", "-S", "-c", ";".join(cmd)],
                input=encode(self.frames[0]),
                cwd=base,
            )
            self.assertEqual(json.loads(output), self.jobs[0][0])


if __name__ == "__main__":
    unittest.main()
