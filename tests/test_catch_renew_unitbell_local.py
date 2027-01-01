"""The local projection must be accepted unchanged by both replay readers."""

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from itertools import product
from pathlib import Path

from tools import offerwatch_renew_unitbell_compare as replay
from tools import offerwatch_renew_unitbell_local as local

ROOT = Path(__file__).resolve().parents[1]
INPUT = (ROOT / "examples/renew-unitbell/local.tsv").read_bytes()
FIRST = 1735689600000
END = FIRST + 7000


def convert(raw, fee=4000, end=END):
    return local.convert(raw, "SHOP", "OW-Q", fee, end, now=FIRST + 2 * local.DAY)


def data(*rows):
    return (local.HEADER + "\n" + "\n".join(rows) + "\n").encode()


def row(ms, store="SHOP", sku="OW-Q"):
    return f"{FIRST + ms}\t{store}\t{sku}\t96000 KRW\tin_stock\t3"


class LocalProjection(unittest.TestCase):
    def test_sample(self):
        output = convert(INPUT)
        self.assertEqual(
            output, convert(b"\xef\xbb\xbf" + INPUT.replace(b"\n", b"\r\n"))
        )
        rows = replay.parse(output)
        self.assertEqual(
            [r[3] for r in rows], [3, 1, 2, 3, None, 2, None, 3, 0, 2, 3, "end"]
        )
        self.assertEqual(rows[0], (0, 97000, 4000, 3))
        self.assertEqual(rows[-1], (7000, None, None, "end"))
        methods = replay.compare(rows, 2, 196000, 100, 0)["methods"]
        for name, expected in [("units", (2, 0, 0)), ("flag", (1, 1, 900))]:
            self.assertEqual(
                tuple(methods[name][k] for k in ("timely", "unsupported", "stale")),
                expected,
            )
        self.assertEqual([x["start"] for x in methods["units"]["events"]], [1500, 5500])

    def test_only_consistent_amounts(self):
        states = (
            "in_stock",
            "out_of_stock",
            "limited_availability",
            "on_display_to_order",
            "unknown",
            "",
        )
        for state, count in product(states, ("", "0", "1", "2", "3", "999999")):
            with self.subTest(state=state, count=count):
                result = convert(data(f"{FIRST}\tSHOP\tOW-Q\t1 KRW\t{state}\t{count}"))
                known = (
                    state == "in_stock"
                    and count in ("3", "999999")
                    or state == "out_of_stock"
                    and count == "0"
                    or state == "limited_availability"
                    and count in ("1", "2")
                )
                self.assertEqual(
                    replay.parse(result)[0][3], int(count) if known else None
                )

    def test_full_snapshots_and_keys(self):
        other = row(0, "shop")
        self.assertEqual(convert(data(other, row(0))), convert(data(row(0))))
        for raw in [
            data(row(0), row(0)),
            data(row(0), other, other),
            data(row(0), row(1, "shop")),
            data(other, row(1)),
            data(row(0), row(1, sku="OW-S"), row(2)),
            data(row(1), row(0)),
            data(row(0), row(7000)),
            data(row(0), row(0, sku="A" * 51)),
            data(row(0), row(0, store="X" * 65)),
            data(row(0), row(0, sku="=unsafe")),
        ]:
            with self.assertRaises(ValueError):
                convert(raw)

    def test_limits_and_time(self):
        self.assertEqual(
            replay.parse(convert(data(row(0)), 0, FIRST + local.DAY))[-1][0], local.DAY
        )
        for fee, end in [
            (0, FIRST + local.DAY + 1),
            (False, END),
            (30000001, END),
            (-1, END),
            (0, FIRST),
        ]:
            with self.assertRaises(ValueError):
                convert(data(row(0)), fee, end)
        with self.assertRaises(ValueError):
            local.convert(INPUT, "SHOP", "OW-Q", 4000, END, now=END - 1)
        full = data(*(row(i) for i in range(4095)))
        self.assertEqual(len(replay.parse(convert(full))), 4096)
        with self.assertRaises(ValueError):
            convert(full + row(4095).encode())
        many = data(row(0), *(row(0, sku=str(i)) for i in range(9999)))
        self.assertEqual(convert(many), convert(data(row(0))))
        with self.assertRaises(ValueError):
            convert(many + row(0, sku="X").encode())

    def test_strict_projection(self):
        for raw in [
            b"",
            b"\xff",
            INPUT + b"\n",
            INPUT + b"x" * local.LIMIT,
            INPUT.replace(b"quantity\n", b"quantity\textra\n"),
            INPUT.replace(b"95000 KRW", b"95 USD"),
            INPUT.replace(b"in_stock", b"unexpected"),
            INPUT.replace(b"96000 KRW", b"0 KRW"),
            INPUT.replace(b"96000 KRW", b"30000001 KRW"),
            INPUT.replace(b"\t3\n", b"\t1000000\n"),
            INPUT.replace(b"\t3\n", b"\t03\n"),
            INPUT.replace(b"\t3\n", b"\t?\n"),
        ]:
            with self.assertRaises(ValueError):
                convert(raw)

    def test_flat_script_and_private_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            shutil.copyfile(local.__file__, path / "local.py")
            cmd = [
                sys.executable,
                "-I",
                "-B",
                "-S",
                "local.py",
                "private-path.tsv",
                "SHOP",
                "OW-Q",
                "4000",
                str(END),
            ]
            for raw in (INPUT, INPUT + b"sensitive-data\n", None):
                source = path / "private-path.tsv"
                if raw is None:
                    source.unlink()
                else:
                    source.write_bytes(raw)
                proc = subprocess.run(
                    cmd, cwd=path, env={}, capture_output=True, timeout=5, check=False
                )
                if raw == INPUT:
                    self.assertEqual(proc.returncode, 0, proc.stderr)
                    self.assertEqual(proc.stdout, convert(INPUT))
                else:
                    self.assertNotEqual(proc.returncode, 0)
                    self.assertEqual(proc.stdout, b"")
                    for secret in (
                        b"private-path",
                        b"sensitive-data",
                        b"SHOP",
                        b"OW-Q",
                        b"Traceback",
                    ):
                        self.assertNotIn(secret, proc.stderr)

    @unittest.skipUnless(shutil.which("node"), "Local Node required")
    def test_page_parser(self):
        js = """
const fs=require('node:fs');
const code=fs.readFileSync('docs/renew-unitbell.ko.html','utf8').split('<script id="model">')[1].split('</script>')[0];
console.log(JSON.stringify(new Function('text',code+';return parse(text);')(fs.readFileSync(0,'utf8'))));
"""
        raw = convert(INPUT)
        result = subprocess.run(
            ["node", "-e", js],
            cwd=ROOT,
            input=raw,
            capture_output=True,
            check=True,
            timeout=6,
        )
        self.assertEqual(
            json.loads(result.stdout), [list(row) for row in replay.parse(raw)]
        )


if __name__ == "__main__":
    unittest.main()
