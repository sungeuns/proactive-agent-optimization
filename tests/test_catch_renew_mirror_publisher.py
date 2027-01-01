import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from optional import catch_renew_mirror_http as net
from tools import offerwatch_renew_mirror as seller

HEADER = ",".join(seller.HEADER)
BASE = "1,1,A,10900,0,1"
SALE = "2,1,A,9000,6000,1"


def csv(*rows):
    return ("\n".join((HEADER, *rows)) + "\n").encode()


class SellerJournal(unittest.TestCase):
    def test_same_bytes_as_origin_for_every_cursor(self):
        timeline = net.advance(net.initial(), "RP-02", 105000, 0, 1)
        timeline = net.advance(timeline, "RP-02", 100000, 1798627781000, 2)
        source = seller.sample().splitlines()
        for fmt in net.FORMATS:
            for last in (1, 2, 3):
                raw = b"\n".join(source[: last + 12])
                for since in range(last + 1):
                    packet = f"GET /journal.{fmt}?since={since} HTTP/1.1\r\nHost: demo\r\n\r\n".encode()
                    expected = net.response(timeline[:last], 0, 3, packet)
                    head, body = expected.split(b"\r\n\r\n", 1)
                    self.assertEqual(
                        seller.publish(raw, fmt, since=since, expect=last), body
                    )
                    self.assertEqual(
                        head.split()[1], b"204" if since == last else b"200"
                    )
                baseline = seller.publish(raw, fmt)
                pages = net.split(baseline, fmt)
                self.assertEqual(len(pages), 1)
                self.assertEqual(
                    net.wire.parse(pages[0], fmt),
                    (0, last, list(timeline[last - 1][2].values())),
                )

    def test_late_signup_is_a_single_baseline(self):
        source = csv("1,2,C,7777,0,1", "1,2,A,10900,0,1", SALE, "3,1,C,12000,0,0")
        current = json.loads(seller.publish(source))
        self.assertEqual(len(current), 1)
        self.assertEqual(current[0]["base"], 0)
        self.assertEqual(current[0]["revision"], 3)
        self.assertEqual([p["sku"] for p in current[0]["products"]], ["A", "C"])
        self.assertEqual([p["price"] for p in current[0]["products"]], [9000, 12000])
        visible = seller.publish(source, "html").decode()
        self.assertIn("품절", visible)
        self.assertNotIn("10900", visible)
        self.assertNotIn("7777", visible)
        changes = json.loads(seller.publish(source, since=1))
        self.assertEqual(
            [(r["base"], r["revision"]) for r in changes], [(1, 2), (2, 3)]
        )
        self.assertEqual([len(r["products"]) for r in changes], [1, 1])
        self.assertEqual(
            seller.publish(source),
            seller.publish(b"\xef\xbb\xbf" + source.replace(b"\n", b"\r\n")),
        )

    def test_missing_revision_and_conflicting_records(self):
        for raw in (
            csv(),
            csv(SALE),
            csv(BASE, SALE.replace("2,", "3,")),
            csv(BASE, SALE, BASE),
            csv(BASE, BASE),
            csv(BASE, SALE, SALE),
            csv("1,2,A,10900,0,1"),
            csv("1,2,A,10900,0,1", SALE),
            csv("1,2,A,10900,0,1", "1,2,A,12000,0,1"),
            csv("1,2,A,10900,0,1", "1,1,B,12000,0,1"),
            csv(BASE, SALE.replace(",A,", ",B,")),
            csv(BASE, "2,2,A,9000,6000,1"),
        ):
            for since in (None, 1):
                with self.subTest(raw=raw, since=since), self.assertRaises(ValueError):
                    seller.publish(raw, since=since)
        good = csv(BASE, SALE)
        for key, values in {
            "since": (-1, 3, True, "1", 1.0),
            "expect": (1, 3, False, "2", 2.0),
        }.items():
            for value in values:
                with self.assertRaises(ValueError):
                    seller.publish(good, **{key: value})
        with self.assertRaises(ValueError):
            seller.publish(good, "xml")

    def test_untrusted_input(self):
        for bad in (
            b"",
            b"\xff",
            csv(BASE).replace(b"available", b"available,recipient"),
            csv(BASE + ",reader"),
            csv(BASE, ""),
            csv('"bad'),
            b"x" * (seller.MAX_BYTES + 1),
            None,
        ):
            with self.assertRaises(ValueError):
                seller.publish(bad)
        for index, values in enumerate(
            (
                ("-1", "0", "1.0", "01"),
                ("0", "10001", "2"),
                (
                    "<script>",
                    "=A2",
                    "a b",
                    "../A",
                    "A&B",
                    "A\x00",
                    "상품",
                    "x" * 65,
                    "",
                ),
                ("1.1", "0", "0001", "-1", "10e1", "1000000000"),
                ("-1", "0.0", "-0", "253402300800000"),
                ("True", "no", "2", ""),
            )
        ):
            for text in values:
                fields = BASE.split(",")
                fields[index] = text
                with (
                    self.subTest(index=index, text=text),
                    self.assertRaises(ValueError),
                ):
                    seller.publish(csv(",".join(fields)), "html")

    def test_standalone_stdin_csv_file_and_exclusive_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            cmd = [sys.executable, "-I", "-B", "-S", "publish.py"]
            base = Path(tmp)
            (base / "publish.py").write_bytes(Path(seller.__file__).read_bytes())

            def run(*args, raw=None):
                return subprocess.run(
                    [*cmd, *args],
                    cwd=base,
                    input=raw,
                    capture_output=True,
                    timeout=10,
                    check=False,
                )

            exported = run("--sample-csv", "--output", "가격.csv")
            self.assertEqual(exported.returncode, 0, exported.stderr)
            self.assertEqual((base / "가격.csv").read_bytes(), seller.sample())
            self.assertEqual(run().stdout, seller.publish(seller.sample()))
            for fmt in ("json", "html"):
                expected = seller.publish(seller.sample(), fmt, since=1)
                options = ("--format", fmt, "--since", "1", "--expect", "3")
                self.assertEqual(
                    run("-", *options, raw=seller.sample()).stdout, expected
                )
                self.assertEqual(run("가격.csv", *options).stdout, expected)
                path = fmt + ".txt"
                self.assertEqual(
                    run("가격.csv", *options, "--output", path).returncode, 0
                )
                self.assertEqual((base / path).read_bytes(), expected)
                self.assertNotEqual(run("--output", path).returncode, 0)
                self.assertEqual((base / path).read_bytes(), expected)
            failed = run(
                "-", "--output", "bad.json", raw=csv(BASE, SALE + ",private-marker")
            )
            self.assertEqual(failed.returncode, 2)
            self.assertEqual(failed.stdout, b"")
            self.assertNotIn(b"private-marker", failed.stderr)
            self.assertFalse((base / "bad.json").exists())
            self.assertEqual(run("--since", "3").stdout, b"")
            self.assertEqual(run("--expect", "4").returncode, 2)
            self.assertEqual(run("--sample-csv", "가격.csv").returncode, 2)
