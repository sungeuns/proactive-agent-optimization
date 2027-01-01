"""Offline publisher regressions using the recorded 100-product Woo shop."""

import json
import subprocess
import sys
import tempfile
import time
import unittest
from copy import deepcopy
from pathlib import Path

from tools import board, card_kit, delivery_check
from tools.woo_watch import Invalid

KEY = "offerwatch-delivery"
HTTP = "http://offerwatch.invalid"
HTTPS = "https://offerwatch.invalid"
PRIVATE = "private-test-987"
PHASES = json.loads(
    (Path(__file__).resolve().parents[1] / "results/board-woo.json").read_bytes()
)["phases"]


def fixture(name="base"):
    phase = PHASES[name]
    rows = deepcopy(phase["products"])
    for p in rows:
        # Only model the TLS origin used in the browser experiment.
        link = p["permalink"]
        if not link.startswith(HTTP + "/"):
            raise ValueError("Unexpected archived host")
        p["permalink"] = HTTPS + link[len(HTTP) :]
    return rows, phase["check"], phase["end_ms"] // 1000


def quote(p):
    return p["extensions"][KEY]


class PublisherTests(unittest.TestCase):
    def test_seven_archived_responses_and_independent_guest_cart_amounts(self):
        for name, count in {
            "base": 100,
            "sparse": 100,
            "broad": 100,
            "shipping": 100,
            "stock": 97,
            "closing": 93,
            "expired": 97,
        }.items():
            with self.subTest(phase=name):
                rows, marker, now = fixture(name)
                result = board.build(rows, marker, now)
                expected = sorted(
                    [
                        p["id"],
                        p["sku"],
                        int(p["prices"]["price"]),
                        quote(p)["shipping"],
                        quote(p)["until"],
                    ]
                    for p in rows
                    if p["is_in_stock"] and quote(p)["until"] >= now + 62
                )
                self.assertEqual(len(expected), count)
                self.assertEqual(
                    result,
                    {
                        "format": "offerwatch-kr-1",
                        "origin": HTTPS,
                        "read": min(
                            quote(p)["read"]
                            for p in rows
                            if quote(p) and quote(p)["until"] >= now + 62
                        ),
                        "rows": expected,
                    },
                )
                body = board.encode(result)
                self.assertLessEqual(len(body), 16384)
                self.assertEqual(json.loads(body), result)
                self.assertNotIn(marker.encode(), body)
                self.assertEqual(
                    body, board.encode(board.build(rows[::-1], marker, now))
                )
                carts = {
                    c["sku"]: c for c in PHASES[name]["carts"] if c["status"] == "ready"
                }
                if name == "closing":
                    self.assertTrue(carts.keys().isdisjoint(x[1] for x in expected))
                    continue
                self.assertEqual(set(carts), {r[1] for r in expected})
                for _, sku, unit, shipping, _ in expected:
                    self.assertEqual(
                        (unit + shipping, shipping),
                        (carts[sku]["total"], carts[sku]["shipping"]),
                    )

    def test_request_binding_product_identity_and_arithmetic(self):
        rows, marker, now = fixture()
        for reason, changes in [
            ("wrong_request", {"check": "f" * 32}),
            ("wrong_request", {"profile": "other"}),
            ("product", {"id": True}),
            ("product", {"id": 10}),
            ("product", {"sku": "BOARD-1000"}),
            ("product", {"unit": True}),
            ("product", {"unit": 111099, "total": 111099}),
            ("estimate", {"shipping": False}),
            ("estimate", {"shipping": -1, "total": 111099}),
            ("estimate", {"shipping": 3000}),
            ("estimate", {"total": "111100"}),
        ]:
            with self.subTest(changes=changes):
                p = deepcopy(rows[0])
                quote(p).update(changes)
                self.assertEqual(delivery_check.estimate(p, marker, now), reason)
                with self.assertRaises(Invalid):
                    board.build([rows[1], p], marker, now)
        for patch in [
            {"type": "variable"},
            {"is_in_stock": 1},
            {"is_on_backorder": True},
            {"is_purchasable": False},
            {"prices": dict(rows[0]["prices"], currency_code="USD")},
        ]:
            with self.assertRaises(Invalid):
                board.build([dict(rows[0], **patch)], marker, now)

    def test_freshness_deadline_and_unavailable_rows(self):
        rows, marker, now = fixture()
        p = rows[0]
        for age in (-1, 0, 15, 16, 20, 21):
            quote(p)["read"] = now - age
            expected = "ok" if 0 <= age <= 20 else "window"
            self.assertEqual(delivery_check.estimate(p, marker, now), expected)
            result = board.build([p, rows[1]], marker, now)
            self.assertEqual(len(result["rows"]), 2 if 0 <= age <= 15 else 1)
        quote(p).update(read=now, until=now + 62, sale_from=now, sale_end=now + 62)
        self.assertEqual(board.build([p], marker, now)["rows"][0][-1], now + 62)
        for patch in [
            {"until": now + 61},
            {"until": now + 86401, "sale_end": 0},
            {"sale_from": now + 1},
            {"sale_end": now + 61},
            {"sale_end": False},
        ]:
            q = deepcopy(p)
            quote(q).update(patch)
            self.assertEqual(delivery_check.estimate(q, marker, now), "window")
            with self.assertRaises(Invalid):
                board.build([q], marker, now)
        with self.assertRaises(Invalid):
            board.build([dict(p, extensions={})], marker, now)

    def test_ambiguity_and_size(self):
        rows, marker, now = fixture()
        for group in [[], {}, rows + [rows[0]], [rows[0], rows[0]]]:
            with self.assertRaises(Invalid):
                board.build(group, marker, now)
        for sku in ["0", "A" * 65, "A\n" + PRIVATE, "<img>", rows[1]["sku"].lower()]:
            p = deepcopy(rows[0])
            p["sku"] = quote(p)["sku"] = sku
            with self.assertRaises(Invalid):
                board.build([rows[1], p], marker, now)
        with self.assertRaises(Invalid):
            board.encode({"rows": ["x" * 16384]})

    def test_unsafe_or_mixed_origins(self):
        rows, marker, now = fixture()
        for link in [
            HTTP + "/p",
            "https://other.invalid/p",
            "https://127.0.0.1/p",
            "https://user:private@offerwatch.invalid/p",
            HTTPS + ":443/p",
            HTTPS + "/p#token",
            HTTPS + "\\@other.invalid/p",
            "https://offerwatch.inv\talid/p",
            HTTPS + "\n/p",
            HTTPS + "/p q",
            HTTPS + "/p\x00q",
            HTTPS + "/p\x1fq",
            HTTPS + "/p\x7fq",
            HTTPS + "/p\u3000q",
        ]:
            with self.subTest(link=link), self.assertRaises(Invalid):
                board.build([rows[1], dict(rows[0], permalink=link)], marker, now)


class PackagedPublisherTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.archive = self.root / "OfferWatch-Card.zip"
        self.archive.write_bytes(card_kit.package())
        self.path = self.root / (PRIVATE + ".json")

    def launch(self, *args):
        return subprocess.run(
            [sys.executable, "-I", "-B", self.archive, "board", self.path, *args],
            cwd=self.root,
            capture_output=True,
            check=False,
            timeout=10,
        )

    def test_zip_success_exposes_only_board_fields(self):
        rows, marker, then = fixture("shipping")
        now = int(time.time())
        for p in rows:
            d = quote(p)
            for field in ("read", "until", "sale_from", "sale_end"):
                if d[field]:
                    d[field] += now - then
            p["customer"] = {"email": PRIVATE + "@example.invalid"}
            d["notes"] = PRIVATE
        expected = board.encode(board.build(rows, marker, now))
        self.path.write_text(json.dumps(rows))
        result = self.launch(marker)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, expected)
        self.assertEqual(result.stderr, b"")
        for secret in [
            PRIVATE,
            marker,
            "example-board",
            "customer",
            "notes",
            "permalink",
        ]:
            self.assertNotIn(secret.encode(), result.stdout)
        self.assertEqual(set(self.root.iterdir()), {self.path, self.archive})

    def test_zip_rejects_bad_input_without_echo_or_partial_output(self):
        rows, marker, _ = fixture()
        quote(rows[0]).update(read=int(time.time()), until=int(time.time()) + 600)
        valid = json.dumps(rows[:1]).encode()
        invalid = valid.replace(b'"id": 109', b'"id": 109, "id": 109', 1)
        for data, args in [
            (None, [marker]),
            (valid, []),
            (valid, [PRIVATE]),
            (valid, [marker, PRIVATE]),
            (valid, [marker.upper()]),
            (invalid, [marker]),
            (b"\xff", [marker]),
            (b"[" * 3000, [marker]),
            (b" " * (2 * 1024 * 1024) + valid, [marker]),
            (json.dumps([rows[0], {"address": PRIVATE}]).encode(), [marker]),
            (
                json.dumps(
                    [
                        dict(
                            rows[0],
                            permalink="https://" + PRIVATE + "@offerwatch.invalid/p",
                        )
                    ]
                ).encode(),
                [marker],
            ),
        ]:
            if data is not None:
                self.path.write_bytes(data)
            r = self.launch(*args)
            self.assertIn(r.returncode, (1, 2))
            self.assertEqual(r.stdout, b"")
            self.assertTrue(r.stderr)
            if len(args) != 1:
                self.assertEqual(r.returncode, 2)
                self.assertIn(b"products.json", r.stderr)
                self.assertIn(b"request marker", r.stderr)
                self.assertNotIn(b"cart", r.stderr)
            else:
                self.assertEqual(r.returncode, 1)
            for secret in [PRIVATE, marker, "Traceback", "BOARD-100"]:
                self.assertNotIn(secret.encode(), r.stderr)
