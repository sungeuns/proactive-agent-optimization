"""Merchant preflight never needs a storefront, network, database or credentials."""

import csv
import io
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))

from tools import lantern_rescue as timer
from tools import lantern_rescue_merchant as merchant

SAMPLE = ROOT / "examples/lantern"
SCRIPT = ROOT / "tools/lantern_rescue_merchant.py"
NOW = "2026-12-28T19:00:00+09:00"
AT = 1798455605000
HTML = "<p>다시 확인할 시각 1798455605000밀리초 (Unix) · 할인 미확정</p>"
JSON = '<pre>{"revisit_ms":1798455605000}</pre>'


class Merchant(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.root = Path(self.folder.name)
        self.files = [
            self.root / f"rescue-{s}.csv" for s in ("current", "change", "approval")
        ]
        self.raw = [(SAMPLE / p.name).read_bytes() for p in self.files]
        self.reset()

    def reset(self):
        for path, data in zip(self.files, self.raw, strict=True):
            path.write_bytes(data)

    def edit(self, index, **updates):
        path = self.files[index]
        header, fields = list(csv.reader(path.read_text().splitlines()))
        for field, value in updates.items():
            fields[header.index(field)] = value
        with path.open("w", newline="") as stream:
            csv.writer(stream).writerows([header, fields])

    def read(self, now=NOW, fmt="html"):
        return merchant.advice(*self.files, now=now, fmt=fmt)

    def invoke(self, *args):
        return subprocess.run(
            [
                sys.executable,
                "-I",
                "-B",
                str(SCRIPT),
                *map(str, self.files),
                "--now",
                NOW,
                *args,
            ],
            cwd=self.root,
            capture_output=True,
            check=False,
            timeout=10,
        )

    def test_both_exact_snippets_and_existing_consumer(self):
        for fmt, expected in (("html", HTML), ("json", JSON)):
            with self.subTest(fmt=fmt):
                self.assertEqual(self.read(fmt=fmt), expected)
                page = "existing page\n" + expected
                self.assertEqual(timer.separate(page, fmt), ("existing page", AT))
                self.assertEqual(
                    timer.choose("both", AT - 8000, AT + 600, AT - 1000, AT), AT
                )
                self.assertEqual(
                    timer.choose("plan", AT - 8000, AT + 599, AT - 1000, AT), AT - 1000
                )
                reply = self.invoke(*(["--format", "json"] if fmt == "json" else []))
                self.assertEqual(
                    (reply.returncode, reply.stdout, reply.stderr),
                    (0, (expected + "\n").encode(), b""),
                )

    def test_explicit_unlimited_projection_matches_both_snippets(self):
        for path, kind in zip(self.files[1:], ("change", "approval"), strict=True):
            path.write_bytes((SAMPLE / f"rescue-unlimited-{kind}.csv").read_bytes())
        for fmt, expected in (("html", HTML), ("json", JSON)):
            with self.subTest(fmt=fmt):
                self.assertEqual(self.read(fmt=fmt), expected)
                reply = self.invoke("--format", fmt)
                self.assertEqual((reply.returncode, reply.stderr), (0, b""))
                rendered = "original notice\n" + reply.stdout.decode().removesuffix(
                    "\n"
                )
                self.assertEqual(timer.separate(rendered, fmt), ("original notice", AT))

    def test_unlimited_needs_both_labels_and_a_positive_baseline(self):
        for scheduled, approved in (("unlimited", "3"), ("3", "unlimited")):
            self.edit(1, limit_usage_to_x_items=scheduled)
            self.edit(2, new_limit=approved)
            with self.assertRaises(merchant.Hold):
                self.read()
        for value in ("", "0", "null", "None", "Unlimited", "unlimited ", "all"):
            with self.subTest(value=value):
                self.edit(1, limit_usage_to_x_items=value)
                self.edit(2, new_limit=value)
                with self.assertRaises(ValueError):
                    self.read()
        self.edit(0, limit_usage_to_x_items="unlimited")
        self.edit(1, limit_usage_to_x_items="unlimited")
        self.edit(2, old_limit="unlimited", new_limit="unlimited")
        with self.assertRaises(ValueError):
            self.read()

    def test_quoted_fields_bom_and_no_final_newline(self):
        for path in self.files:
            data = io.StringIO()
            csv.writer(data, quoting=csv.QUOTE_ALL).writerows(
                csv.reader(path.read_text().splitlines())
            )
            path.write_bytes(data.getvalue().rstrip("\r\n").encode("utf-8-sig"))
        self.assertEqual(self.read(), HTML)

    def test_exact_approved_scope(self):
        for i, mutation in [
            (0, {"shop": "other"}),
            (1, {"ID": "720"}),
            (2, {"shop": "other"}),
            (2, {"ID": "720"}),
            (0, {"post_status": "draft"}),
            (0, {"discount_type": "fixed_cart"}),
            (1, {"operation": "change_products"}),
            (1, {"status": "cancelled"}),
            (1, {"scheduled_at": "2026-12-28T20:01:00+09:00"}),
            (0, {"expires_at": "2026-12-28T13:00:00+09:00"}),
            (0, {"limit_usage_to_x_items": "1"}),
            (1, {"limit_usage_to_x_items": "4"}),
            (2, {"approved": "no"}),
            (2, {"approved": "1"}),
            (2, {"approved": "YES"}),
        ]:
            with self.subTest(file=i, fields=mutation):
                self.reset()
                self.edit(i, **mutation)
                with self.assertRaises(merchant.Hold):
                    self.read()

    def test_two_positive_caps_must_strictly_increase(self):
        for old in range(1, 6):
            for new in range(1, 6):
                with self.subTest(old=old, new=new):
                    self.edit(0, limit_usage_to_x_items=old)
                    self.edit(1, limit_usage_to_x_items=new)
                    self.edit(2, old_limit=old, new_limit=new)
                    if new > old:
                        self.assertEqual(self.read(), HTML)
                    else:
                        with self.assertRaises(merchant.Hold):
                            self.read()

    def test_no_guessing_missing_unlimited_or_noncanonical_values(self):
        for value in (
            "",
            "0",
            "null",
            "-1",
            "+1",
            "01",
            " 1",
            "1e2",
            "1.2",
            "=3",
            "٣",
            str(2**63),
        ):
            for index, key in (
                (0, "ID"),
                (0, merchant.LIMIT),
                (1, merchant.LIMIT),
                (2, "new_limit"),
            ):
                with self.subTest(index=index, key=key, value=value):
                    self.reset()
                    self.edit(index, **{key: value})
                    with self.assertRaises(ValueError):
                        self.read()

    def test_utc_clock_and_deadline(self):
        self.assertEqual(self.read("2026-12-28T10:59:59Z"), HTML)
        for now in (
            "2026-12-28T11:00:00Z",
            "2026-12-28T11:00:01Z",
            "2026-12-29T00:00:00Z",
        ):
            with self.assertRaises(merchant.Hold):
                self.read(now)
        with patch.object(
            merchant.time, "time_ns", return_value=(AT - 5001) * 1_000_000
        ):
            self.assertEqual(self.read(None), HTML)
        with (
            patch.object(
                merchant.time, "time_ns", return_value=(AT - 5000) * 1_000_000
            ),
            self.assertRaises(merchant.Hold),
        ):
            self.read(None)
        for when in ("10:59:59", "13:00:00", "14:00:00"):
            self.edit(2, revisit_at=f"2026-12-28T{when}Z")
            with self.assertRaises(merchant.Hold):
                self.read()
        self.edit(2, revisit_at="2026-12-28T12:59:59Z")
        self.assertEqual(
            timer.separate("page\n" + self.read(), "html")[1], 1798462799000
        )

    def test_reject_invalid_or_ambiguous_time(self):
        for raw in (
            "2026-12-28",
            "2026-12-28T13:00:00",
            "2026-12-28T13:00:00-00:00",
            "2026-12-28T13:00:00+09:60",
            "2026-12-28T13:00:00+14:01",
            "2026-12-28T13:00:00.4Z",
            "2026-02-29T13:00:00Z",
            "2026-12-28T11:00:60Z",
            "2000-01-01T12:00:00Z",
            "2290-01-01T12:00:00Z",
        ):
            with self.subTest(value=raw):
                self.reset()
                with self.assertRaises(ValueError):
                    self.read(now=raw)
                self.edit(2, revisit_at=raw)
                with self.assertRaises(ValueError):
                    self.read()

    def test_reject_extra_or_broken_rows_and_fields(self):
        data = self.raw[1]
        head, body = data.splitlines()
        for bad in (
            b"",
            data + b"\n",
            data + body,
            data + data,
            data.replace(b"\n", b"\x00"),
            data.replace(b",operation,", b",ID,"),
            data.replace(b",ID,", b",customer_email,"),
            data.replace(b"scheduled_at", b"scheduled_at,secret"),
            data.replace(b"719,", b""),
            data.replace(b"719,", b"719,extra,"),
            data.replace(b"719", b'"719'),
            head + b"\n" + b"\xff",
            head + b"\n" + b"A" * 4096,
        ):
            with self.subTest(size=len(bad)):
                self.files[1].write_bytes(bad)
                with self.assertRaises((ValueError, csv.Error)):
                    self.read()

    def test_errors_do_not_echo_identifiers_arguments_or_paths(self):
        def silent(code, *args):
            result = self.invoke(*args)
            self.assertEqual(result.returncode, code)
            self.assertFalse(result.stdout)
            self.assertTrue(result.stderr)
            for token in (
                b"719",
                b"tea-demo",
                b"secret",
                b"Traceback",
                str(self.root).encode(),
            ):
                self.assertNotIn(token, result.stderr)

        silent(2, "--format", "secret")
        silent(2, "--now", NOW)
        silent(2, "--format", "json", "--format", "html")
        self.edit(2, approved="no")
        silent(1)
        self.files[0].write_bytes(b"customer_email\nsecret@example.invalid")
        silent(2)
        self.files[0] = self.root / "secret.csv"
        silent(2)


if __name__ == "__main__":
    unittest.main()
