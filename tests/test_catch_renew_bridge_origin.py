"""A visible price and deadline carry the same information as the JSON offer."""

import json
import shutil
import subprocess
import unittest
from pathlib import Path

from tools import offerwatch_renew_bridge_origin as origin

ROOT = Path(__file__).resolve().parents[1]
LOCAL = ROOT / "artifacts/woo/runtime/usr"
SALE = [2, 1_798_627_776_728, 100000, 1]
BEFORE = [1, 1_798_627_775_068, 105000, 1]
END = 1_798_627_781_000
FORMATS = ("html", "json")
CASES = (
    (SALE, BEFORE, END),
    (SALE, None, END),
    ([1, 1, 1, 1], None, 2),
    ([999999999, origin.MAX_MS - 1, 999999999, 1], None, origin.MAX_MS),
    ([5, 1_709_164_800_000, 25, 1], [4, 1_709_164_799_999, 27, 1], 1_709_251_200_000),
)


def invalid():
    for bad in ([], [2], [2, 8, 8, 1, 0], [2, 8, 8, 0], [0, 8, 8, 1]):
        yield bad, None, END
    for field in range(4):
        for value in (None, True, False, -1, 0, "1", 1.0, 10**15):
            row = SALE.copy()
            row[field] = value
            yield row, None, END
    for bad in (SALE, [], [1, SALE[1], 10, 1], [1, SALE[1] + 1, 10, 1]):
        yield SALE, bad, END
    yield [3, SALE[1], 10, 1], BEFORE, END
    for deadline in (SALE[1], SALE[1] - 1, origin.MAX_MS + 1, True, str(END)):
        yield SALE, BEFORE, deadline


class PublicOffer(unittest.TestCase):
    def test_round_trip(self):
        for current, prior, end in CASES:
            for fmt in FORMATS:
                raw = origin.render(current, prior, end, fmt)
                self.assertIsInstance(raw, bytes)
                self.assertLessEqual(len(raw), 1024)
                self.assertEqual(
                    origin.parse(raw, fmt),
                    {"record": current, "prior": prior, "end": end},
                )

    def test_visible_time_and_amount(self):
        page = origin.render(SALE, BEFORE, END, "html").decode()
        self.assertIn("Demo RP-01 · 배송지 63122", page)
        self.assertIn("2026-12-30 10:49:36.728 UTC · 배송 포함 100000원", page)
        self.assertIn("2026-12-30 10:49:35.068 UTC · 배송 포함 105000원", page)
        self.assertIn("마감 2026-12-30 10:49:41.000 UTC", page)
        self.assertNotIn("script", page)
        leap = origin.render(*CASES[-1], "html").decode()
        self.assertIn("2024-02-29 00:00:00.000 UTC", leap)
        self.assertIn("2024-02-28 23:59:59.999 UTC", leap)

    def test_missing_history_remains_missing(self):
        page = origin.render(SALE, None, END, "html")
        self.assertNotIn("직전".encode(), page)
        self.assertNotIn(b"105000", page)
        obj = json.loads(origin.render(SALE, None, END, "json"))
        self.assertIsNone(obj["prior"])
        self.assertEqual(obj["current"]["revision"], 2)

    def test_invalid_publications(self):
        for args in invalid():
            for fmt in FORMATS:
                with self.subTest(args=args, fmt=fmt), self.assertRaises(ValueError):
                    origin.render(*args, fmt)
        with self.assertRaises(ValueError):
            origin.render(SALE, BEFORE, END, "text")

    def test_reject_changed_scope_and_unknown_encoding(self):
        for fmt in FORMATS:
            raw = origin.render(SALE, BEFORE, END, fmt)
            other = "html" if fmt == "json" else "json"
            with self.assertRaises(ValueError):
                origin.parse(raw, other)
            for data in (
                b"",
                raw.decode(),
                bytearray(raw),
                b"x" * 1025,
                raw + b"\n",
                b"\xef\xbb\xbf" + raw,
                raw[:-1],
                b"\xff" + raw,
                raw.replace(b"Demo", b"Other"),
                raw.replace(b"RP-01", b"RP-02"),
                raw.replace(b"63122", b"63123"),
                raw.replace(b"100000", b"0100000"),
            ):
                with self.assertRaises(ValueError):
                    origin.parse(data, fmt)

    def test_reject_altered_markup(self):
        page = origin.render(SALE, BEFORE, END, "html").decode()
        for old, new in (
            ("12-30", "02-30"),
            ("UTC", "KST"),
            ("728 UTC", "72 UTC"),
            ("직전 1차", "직전 2차"),
            ("35.068", "36.728"),
            ("41.000", "36.728"),
            ("<p>", "<p hidden>"),
            ("재고 있음", "품절"),
        ):
            with self.assertRaises(ValueError):
                origin.parse(page.replace(old, new).encode(), "html")

    def test_reject_ambiguous_json(self):
        raw = origin.render(SALE, BEFORE, END, "json")
        for data in (
            b"null",
            b"{}",
            b"[" * 1024,
            raw.replace(b",", b", "),
            raw.replace(b'"revision":2', b'"revision":3,"revision":2'),
            raw.replace(b'"revision":2', b'"revision":2.0'),
            raw.replace(b'"revision":2', b'"revision":true'),
            raw.replace(b'"in_stock":1', b'"in_stock":true'),
            raw.replace(b'"total_krw":100000', b'"total_krw":1e5'),
            raw.replace(b'"shop"', b'"extra":123,"shop"'),
        ):
            with self.assertRaises(ValueError):
                origin.parse(data, "json")

    def test_php_parity(self):
        local = LOCAL / "bin/php8.5"
        env = {"TZ": "Asia/Seoul", "LANG": "C"}
        php = shutil.which("php")
        if local.is_file():
            php = str(local)
            env["LD_LIBRARY_PATH"] = str(LOCAL / "lib/x86_64-linux-gnu")
        if not php:
            self.skipTest("Optional PHP CLI not installed")
        vectors = [[*args, fmt] for args in CASES for fmt in FORMATS]
        expected = [origin.render(*v).decode() for v in vectors]
        vectors.extend([*args, fmt] for args in invalid() for fmt in FORMATS)
        vectors.append([SALE, BEFORE, END, "text"])
        expected.extend([None] * (len(vectors) - len(expected)))
        code = r"""
        declare(strict_types=1);
        require 'tools/offerwatch_renew_bridge_origin.php';
        $answers = [];
        foreach (json_decode(stream_get_contents(STDIN), true, 32, JSON_THROW_ON_ERROR) as $args) {
            try {
                $answers[] = \OfferWatch\Bridge\render(...$args);
            } catch (\InvalidArgumentException|\TypeError $error) {
                $answers[] = null;
            }
        }
        echo json_encode($answers, JSON_THROW_ON_ERROR);
        """
        run = subprocess.run(
            [php, "-n", "-r", code],
            input=json.dumps(vectors).encode(),
            cwd=ROOT,
            env=env,
            capture_output=True,
            timeout=10,
            check=True,
        )
        self.assertEqual(run.stderr, b"")
        self.assertEqual(json.loads(run.stdout), expected)
