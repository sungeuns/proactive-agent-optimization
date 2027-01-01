"""Screen coverage and worksheet compatibility, with no real alerts or network."""

import csv
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tools import offerwatch_renew_cartbell_observe as observe


def readings():
    def lane():
        return [
            [a, a + 1000, "exact" if a < 650000 else "blank"]
            for a in range(0, 1100000, 25000)
        ]

    return {
        "run": 1,
        "id": 7,
        "name": '가격, "인하"',
        "cause": "한도 초과",
        "start": 0,
        "stop": 600000,
        "after": 600000,
        "until": 1100000,
        "lanes": [lane() for _ in range(4)],
    }


def encode(obj):
    return (json.dumps(obj, ensure_ascii=False) + "\r\n").encode()


class Observations(unittest.TestCase):
    def test_csv(self):
        row = readings()
        row["lanes"][1][12][2] = "unknown"
        for x in row["lanes"][2]:
            x[2] = "blank"
        data = observe.convert(encode(row))
        table = list(csv.reader(data.decode().splitlines()))
        self.assertEqual(table[0], observe.HEADER.split(","))
        self.assertEqual(
            [r[5] for r in table[1:]], ["hook", "full", "check", "withdraw"]
        )
        self.assertEqual(
            table[1],
            [
                "1",
                "7",
                row["name"],
                "600",
                row["cause"],
                "hook",
                "1",
                "574",
                "24",
                "25",
            ],
        )
        self.assertEqual(table[2][7], "274")
        self.assertEqual(table[3][6:], ["", "0", "0", ""])

    def test_blind_or_inconsistent_lanes(self):
        for change in (
            lambda l: l.__delitem__(slice(-5, None)),
            lambda l: l.__delitem__(slice(0, 5)),
            lambda l: l.__delitem__(slice(7, 10)),
            lambda l: l.__setitem__(
                slice(5, 8), [[a, b, "unknown"] for a, b, _ in l[5:8]]
            ),
            lambda l: l[2].__setitem__(2, "wrong"),
            lambda l: l[2].__setitem__(2, False),
            lambda l: l[0].__setitem__(0, False),
            lambda l: l[1].__setitem__(0, 999),
            lambda l: l[0].__setitem__(1, 0),
            lambda l: l[-1].__setitem__(1, 1100000),
            lambda l: l.reverse(),
        ):
            obj = readings()
            change(obj["lanes"][-1])
            with self.assertRaises(ValueError):
                observe.convert(encode(obj))

    def test_untrusted_fields(self):
        valid = encode(readings())
        for data in (
            b"",
            valid + valid,
            valid + b"\n",
            valid.replace(b"{", b'{"run":2,'),
            b"\xff",
        ):
            with self.assertRaises(ValueError):
                observe.convert(data)
        for key, val in [
            ("name", "=A1"),
            ("name", "-9"),
            ("name", "@cmd"),
            ("cause", "＋1"),
            ("name", "\ufeff=1"),
            ("name", " a"),
            ("name", "<tag>"),
            ("cause", "a\rb"),
            ("name", "😀" * 61),
            ("run", True),
            ("run", 3),
            ("id", 7.0),
            ("until", 1099999),
            ("after", 599999),
            ("start", -1),
            ("lanes", [[]] * 3),
            ("extra", 1),
        ]:
            with self.subTest(key=key, value=val), self.assertRaises(ValueError):
                observe.convert(encode({**readings(), key: val}))

    @unittest.skipUnless(shutil.which("node"), "Local Node required")
    def test_worksheet_round_trip(self):
        page = observe.HERE.parents[1] / "docs/renew-cartbell.ko.html"
        model = (
            page.read_text(encoding="utf-8")
            .split('<script id="model">')[1]
            .split("</script>")[0]
        )
        js = (
            model
            + "\nprocess.stdout.write(csv(parse(require('node:fs').readFileSync(0,'utf8'))));"
        )
        raw = observe.convert(encode(readings()) + encode({**readings(), "run": 2}))
        result = subprocess.run(
            ["node", "-e", js], input=raw, capture_output=True, timeout=5, check=True
        )
        self.assertEqual(result.stdout, raw)

    def test_flat_script_and_no_partial_output(self):
        valid = encode(readings())
        with tempfile.TemporaryDirectory() as tmp:
            shutil.copyfile(observe.HERE, Path(tmp) / "observe.py")
            shutil.copyfile(observe.SCORE, Path(tmp) / "score.py")
            for raw, success in [(valid, True), (valid + b"{}", False)]:
                out = subprocess.run(
                    [sys.executable, "-I", "-B", "-S", "observe.py"],
                    cwd=tmp,
                    capture_output=True,
                    timeout=5,
                    input=raw,
                    check=False,
                )
                self.assertEqual(out.returncode == 0, success, out.stderr)
                self.assertEqual(out.stdout, observe.convert(raw) if success else b"")


if __name__ == "__main__":
    unittest.main()
