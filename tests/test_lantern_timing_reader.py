"""Synthetic seller and host fixtures usable from an unpacked kit."""

import importlib.util
import json
import subprocess
import sys
import unittest
from itertools import product
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "tools" / "lantern_timing_reader.py"
spec = importlib.util.spec_from_file_location("lantern_timing_reader", SCRIPT)
reader = importlib.util.module_from_spec(spec)
spec.loader.exec_module(reader)

NOW = 1_800_000_000
LABEL = "DEMO-A"
CHECK = "0123456789abcdef" * 2


def sample(fmt="json", *, expires=None, last=None):
    offer = {
        "label": LABEL,
        "check": CHECK,
        "read": NOW,
        "until": NOW + 10,
        "expires": expires,
        "last": last,
    }
    body = json.dumps(offer)
    if fmt == "html":
        end = "none" if expires is None else expires
        stock = {True: "yes", False: "no", None: "unknown"}[last]
        body = (
            f'<span data-label="{LABEL}" data-check="{CHECK}" data-read="{NOW}"'
            f' data-until="{NOW + 10}" data-expires="{end}" data-last="{stock}">offer</span>'
        )
    return {
        "now": NOW,
        "at": NOW + 60,
        "lead": 2,
        "early": True,
        "limited": True,
        "label": LABEL,
        "check": CHECK,
        "format": fmt,
        "body": body,
    }


def encode(doc):
    return json.dumps(doc).encode()


class TimingReader(unittest.TestCase):
    def expect(self, doc, state="hold"):
        self.assertEqual(reader.run(encode(doc)), {"state": state}, doc)

    def test_format_parity(self):
        flags = [False, True]
        counts = {"now": 0, "later": 0, "hold": 0}
        for wait, lead, early, limited, end, last in product(
            [0, 1, 60, 86400],
            [1, 2, 3600],
            flags,
            flags,
            [None, 0, 1, 62, 63, 86401, 90001],
            [None, False, True],
        ):
            expected = "later"
            if early and limited and last:
                expected = "now"
            if early and end is not None and end - wait <= lead:
                expected = "now"
            if wait == 0:
                expected = "now"
            if end == 0:
                expected = "hold"
            for fmt in ("html", "json"):
                x = sample(fmt, expires=None if end is None else NOW + end, last=last)
                x.update(at=NOW + wait, lead=lead, early=early, limited=limited)
                self.expect(x, expected)
            counts[expected] += 1
        self.assertEqual(counts, {"now": 385, "later": 479, "hold": 144})

    def test_timing(self):
        for fmt in ("html", "json"):
            for last in (False, None):
                self.expect(sample(fmt, last=last), "later")
                self.expect(sample(fmt, last=last, expires=NOW + 63), "later")
                self.expect(sample(fmt, last=last, expires=NOW + 62), "now")
                self.expect(sample(fmt, last=last, expires=NOW + 1), "now")
            x = sample(fmt, last=True)
            self.expect(x, "now")
            self.expect(dict(x, limited=False), "later")
            urgent = sample(fmt, last=True, expires=NOW + 1)
            self.expect(dict(urgent, early=False), "later")
            self.expect(dict(urgent, early=False, limited=False, at=NOW), "now")
            self.expect(dict(urgent, limited=False), "now")
            self.expect(dict(sample(fmt, expires=NOW), at=NOW))

    def test_clock(self):
        for fmt in ("html", "json"):
            x = sample(fmt, expires=9_999_999_999)
            self.expect(dict(x, now=NOW + 9, at=NOW + 9 + 86400, lead=3600), "later")
            self.expect(dict(x, now=NOW + 10))
            self.expect(dict(x, now=NOW - 1))
            self.expect(dict(x, at=NOW - 1))
            self.expect(dict(x, at=NOW + 86401))
            self.expect(sample(fmt, expires=10_000_000_000))

    def test_scope_and_types(self):
        x = sample()
        for key in x:
            self.expect({k: v for k, v in x.items() if k != key})
        self.expect(dict(x, extra=0))
        for k, values in {
            "limited": [1, None],
            "early": [0, "true"],
            "check": ["0" * 32, CHECK.upper(), []],
            "label": ["OTHER", LABEL.lower(), None],
            "lead": [0, 3601, True, 1.0],
            "body": [json.loads(x["body"]), None],
            "format": ["JSON", "html", False],
        }.items():
            for bad in values:
                self.expect(dict(x, **{k: bad}))
        row = json.loads(x["body"])
        for k, bad in (
            ("label", "NOT-OURS"),
            ("check", "f" * 32),
            ("read", NOW + 1),
            ("until", NOW + 11),
            ("until", NOW),
            ("expires", True),
            ("expires", NOW + 1.0),
            ("last", 1),
            ("last", "unknown"),
            ("more", True),
        ):
            self.expect(dict(x, body=json.dumps(dict(row, **{k: bad}))))
        self.expect(dict(x, body=x["body"].replace("{", '{"la\\u0062el":"X",')))
        self.expect(dict(x, body=x["body"].replace("null", "NaN")))

    def test_html_is_one_fixed_tag(self):
        x = sample("html")
        body = x["body"]
        for bad in (
            body + "\n",
            body + body,
            body.replace("data-last=", 'data-last="yes" data-last='),
            body.replace("offer", "<b>offer</b>"),
            body.replace("unknown", "true"),
            body.replace("none", "0"),
            body.replace(str(NOW), "１800000000"),
            body.replace(" ", "  "),
        ):
            self.expect(dict(x, body=bad))

    def test_bytes_and_cli(self):
        raw = encode(sample("html", last=True))
        good = raw.ljust(8192)
        self.assertEqual(reader.run(good), {"state": "now"})
        for bad in (
            good + b" ",
            b"\xff",
            raw + raw,
            b'{"now":0,' + raw[1:],
            b"[" * 3000,
        ):
            self.assertEqual(reader.run(bad), {"state": "hold"})
        for data, expected in [
            (raw + b"\n", b'{"state":"now"}\n'),
            (b"", b'{"state":"hold"}\n'),
        ]:
            out = subprocess.check_output(
                [sys.executable, "-I", "-B", str(SCRIPT)], input=data
            )
            self.assertEqual(out, expected)


if __name__ == "__main__":
    unittest.main()
