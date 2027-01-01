"""One versioned seller fee on one catalog snapshot, offline."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tools import offerwatch_renew_charge_notice as notice

FEE = {
    "sku": "OW-F",
    "zone": "04524",
    "quantity": 1,
    "fee": 1,
    "revision": 7,
    "at": 120,
}
CARD = '<p data-revision="7" data-at="120">상품 OW-F · 구역 04524 · 1개 포장료 1원</p>'.encode()


def catalog():
    items = [{"sku": k, "available": True, "price": 99000} for k in ("OW-A", "OW-F")]
    return {"shop": "demo", "zone": "04524", "at": 120, "items": items}


class TestChargeNotice(unittest.TestCase):
    def test_same_fee_and_revision_gate(self):
        self.assertEqual(notice.encode(FEE, "html"), CARD)
        for fmt in ("json", "html"):
            for amount in (0, 1, 999999999):
                fee = FEE | {"fee": amount}
                raw = notice.encode(fee, fmt) + b"\n"
                self.assertEqual(notice.decode(raw, fmt, 7), fee)
                for revision in (6, 8):
                    self.assertIsNone(notice.decode(raw, fmt, revision))
                for revision in (True, 0, 7.0, 2**53):
                    with self.assertRaises(ValueError):
                        notice.decode(raw, fmt, revision)

    def test_invalid_notice_even_if_outdated(self):
        bad = [
            {"sku": "<x>"},
            {"zone": "4524"},
            {"quantity": 2},
            {"quantity": True},
            {"fee": 1.0},
            {"fee": -1},
            {"fee": 10**9},
            {"revision": 0},
            {"at": False},
            {"at": 0},
            {"at": 253402300800000},
            {"extra": 0},
        ]
        raw = notice.encode(FEE, "json")
        for data in [
            b"{}",
            b'{"fee":1,' + raw[1:],
            b"\xff",
            raw.ljust(4097),
            *(json.dumps(FEE | change).encode() for change in bad),
        ]:
            with self.subTest(data=data[:80]), self.assertRaises(ValueError):
                notice.decode(data, "json", 8)
        for data in (CARD * 2, CARD.replace(b"120", b"0120"), CARD + b"<p/>", raw):
            with self.assertRaises(ValueError):
                notice.decode(data, "html", 7)

    def test_only_one_matching_item_and_no_future_fee(self):
        row = catalog()
        for change in (
            {"sku": "OW-X"},
            {"zone": "04525"},
            {"at": 121},
            {"fee": 999999999},
        ):
            with self.assertRaises(ValueError):
                notice.apply_fee(row, FEE | change)
        self.assertEqual(row, catalog())
        row["items"] *= 2
        with self.assertRaises(ValueError):
            notice.apply_fee(row, FEE)

    def test_portable_cli(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / "notice.py").write_bytes(Path(notice.__file__).read_bytes())
            source = base / "catalog.json"
            original = json.dumps([catalog()]).encode()
            source.write_bytes(original)

            def run(fmt, revision):
                (base / "fee").write_bytes(notice.encode(FEE, fmt))
                return subprocess.run(
                    [
                        sys.executable,
                        "-I",
                        "-B",
                        "-S",
                        "notice.py",
                        source.name,
                        "fee",
                        "--format",
                        fmt,
                        "--revision",
                        str(revision),
                    ],
                    cwd=tmp,
                    capture_output=True,
                    timeout=6,
                    check=False,
                )

            expected = catalog()
            expected["items"][1]["price"] = 99001
            for fmt in ("html", "json"):
                ok = run(fmt, 7)
                self.assertEqual((ok.returncode, ok.stderr), (0, b""))
                self.assertEqual(json.loads(ok.stdout), [expected])
                stale = run(fmt, 8)
                self.assertEqual(stale.returncode, 0)
                self.assertTrue(stale.stderr)
                self.assertEqual(json.loads(stale.stdout), [catalog()])
            self.assertEqual(source.read_bytes(), original)
            source.write_bytes(original.replace(b'"price":', b'"price":1,"price":'))
            rejected = run("json", 7)
            self.assertEqual((rejected.returncode, rejected.stdout), (2, b""))
