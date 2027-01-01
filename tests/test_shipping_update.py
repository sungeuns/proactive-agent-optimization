"""Offline seller/reader contract and one-watch checks for shipping changes."""

import json
import subprocess
import sys
import unittest
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory

from tools.shipping_update import html, parse, replay

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples/surprise/shipping.json"
CLI = [sys.executable, "-B", "-m", "tools.shipping_update"]
PUBLIC = {"rev": 3, "price": 100000, "fee": 15000, "minimum": 100000, "basis": "before"}


def event(t, rev, typed=False, **overrides):
    return {"read": t, "html": html("UTC", PUBLIC | {"rev": rev} | overrides, typed)}


class ShippingUpdate(unittest.TestCase):
    def setUp(self):
        self.data = json.loads(EXAMPLE.read_bytes())

    def test_exact_mail_protocol(self):
        from optional.woo import change_mail

        for rev, basis, minimum, typed in product(
            (1, 999999), ("before", "after"), (95000, 100000), (False, True)
        ):
            r = PUBLIC | {"rev": rev, "minimum": minimum, "basis": basis}
            wire = change_mail.html(r, typed)
            self.assertEqual(html("UTC", r, typed), wire)
            self.assertEqual(parse("UTC", wire), r)
            checks = replay(self.data | {"events": [{"read": 0, "html": wire}]})
            self.assertEqual(bool(checks["plausible"]), change_mail.worth_checking(r))
        sku = "SKU-492-2026"
        self.assertEqual(parse(sku, html(sku, PUBLIC, True)), PUBLIC)

    def test_exact_public_fields_only(self):
        for sku in (
            None,
            "-4",
            "A-",
            'A">',
            "A_4",
            "a",
            "1 2",
            "A" * 17,
            "A-B-C-D-E",
            "A" * 16 + "-" + "B" * 16 + "-" + "C" * 15,
        ):
            with self.assertRaises(ValueError):
                html(sku, PUBLIC)
        for key in ("price", "rev", "fee", "minimum"):
            for value in (True, 0, -1, 1000000, 2.0, "3", None):
                with self.assertRaises(ValueError):
                    html("UTC", PUBLIC | {key: value})
        for changed in ({"email": "PRIVATE"}, {"basis": "Before"}, {"basis": None}):
            with self.assertRaises(ValueError):
                html("UTC", PUBLIC | changed)

    def test_visible_and_tag_must_agree_exactly(self):
        for typed in (True, False):
            body = html("UTC", PUBLIC, typed)
            for bad in (
                body + "\n",
                " " + body,
                body * 2,
                body[:-1],
                body.replace("100000", "0100000"),
                body.replace("UTC", "OTHER"),
                body.replace("Price KRW", "Price  KRW"),
                body.replace("|", "｜"),
                body.replace("coupon", "coupon<script>"),
                body.replace(" before ", " after ")
                if typed
                else body.replace("3", "３"),
                body.replace('data-rev="3"', 'data-rev="4"')
                if typed
                else body.replace("3", "0"),
                body.replace("data-sku", "id") if typed else body.replace("KRW", "USD"),
            ):
                with self.assertRaises(ValueError):
                    parse("UTC", bad)

    def test_example_and_exact_limit(self):
        report = replay(self.data)
        self.assertEqual(report["checks"], {"all": 2, "plausible": 1})
        self.assertEqual(
            report["all"], [{"rev": 1, "at": 1360}, {"rev": 2, "at": 2360}]
        )
        self.assertEqual(report["plausible"], [{"rev": 3, "at": 3360}])
        self.assertEqual(report["ignored"]["duplicate"], 1)
        for limit, expected in ((89999, 0), (90000, 1), (105000, 2)):
            self.assertEqual(
                replay(self.data | {"limit": limit})["checks"]["plausible"], expected
            )

    def test_revision_order_late_copy_and_conflicts(self):
        events = [event(0, 2), event(210, 1), event(361, 1, True), event(10001, 4)]
        trial = replay(self.data | {"events": events})
        self.assertEqual(trial["all"], [{"rev": 2, "at": 360}])
        self.assertEqual(trial["missing_to_highest"], 1)
        self.assertEqual(
            trial["ignored"], {"older": 1, "duplicate": 1, "closed": 1, "superseded": 0}
        )
        for rev in (1, 2, 4):
            with self.assertRaises(ValueError):
                replay(self.data | {"events": events + [event(10002, rev, fee=12000)]})

    def test_only_latest_at_each_tick_even_when_too_expensive(self):
        for t, expected in ((359, 0), (360, 0), (361, 1)):
            trials = replay(
                self.data | {"events": [event(359, 1), event(t, 2, basis="after")]}
            )
            self.assertEqual(trials["checks"]["plausible"], expected)
            self.assertEqual(trials["ignored"]["superseded"], 1 - expected)
        self.assertEqual(
            replay(self.data | {"events": []})["checks"], {"all": 0, "plausible": 0}
        )

    def test_no_lookahead_and_strict_exclusive_stop(self):
        for read, stop, offset in product(
            (0, 1, 360, 361, 999, 1000, 1360), (360, 361, 1360, 1361), (0, 360, 999)
        ):
            slots = [t for t in range(offset, stop, 1000) if read <= t]
            expected = [{"rev": 1, "at": slots[0]}] if slots else []
            for close in ({"until": stop}, {"revoked": stop}):
                data = (
                    self.data | close | {"offset": offset, "events": [event(read, 1)]}
                )
                self.assertEqual(replay(data)["all"], expected)
        self.assertEqual(replay(self.data | {"revoked": 0})["all"], [])

    def test_every_four_revision_order_across_five_deliveries(self):
        # Independent clock scan includes ties, repeats, gaps and inversions.
        stamps = (360, 361, 1360, 2360, 3360)
        for order in product(range(1, 5), repeat=5):
            arrivals = list(zip(stamps, order, strict=True))
            trace = [
                event(t, rev, bool(i % 2), basis="before" if rev % 2 else "after")
                for i, (t, rev) in enumerate(arrivals)
            ]
            expected = []
            previous = 0
            for tick in (360, 1360, 2360, 3360):
                newest = max(r for t, r in arrivals if t <= tick)
                if newest > previous:
                    expected.append({"rev": newest, "at": tick})
                    previous = newest
            a = replay(self.data | {"events": trace})
            self.assertEqual(a["all"], expected[:2], order)
            self.assertEqual(
                a["plausible"], [r for r in expected if r["rev"] % 2][:2], order
            )

    def test_schema_and_time_limits(self):
        for patch in (
            {"active_rule": False},
            {"synthetic_approved": 1},
            {"synthetic_approved": False},
            {"budget": 0},
            {"budget": False},
            {"offset": 1000},
            {"until": 604800001},
            {"revoked": 10001},
            {"limit": 0},
            {"discount": 0},
            {"discount": 100000},
            {"events": [event(1, 2), event(0, 1)]},
            {"events": [event(False, 1)]},
            {"events": [event(-1, 1)]},
            {"events": [event(0, 1) | {"url": "secret"}]},
            {"events": [event(0, 1)] * 2049},
            {"events": None},
            {"address": "secret"},
        ):
            with self.assertRaises(ValueError):
                replay(self.data | patch)

    def test_cli_requires_approved_complete_sample(self):
        args = CLI + [
            "publish",
            "UTC",
            "3",
            "100000",
            "15000",
            "100000",
            "before",
            "--typed",
        ]
        fragment = subprocess.check_output(args, cwd=ROOT)
        self.assertEqual(fragment.decode(), html("UTC", PUBLIC, True) + "\n")
        report = subprocess.check_output(CLI + ["replay", EXAMPLE], cwd=ROOT)
        self.assertEqual(json.loads(report), replay(self.data))
        with TemporaryDirectory() as tmp:
            sample = Path(tmp) / "PRIVATE"
            receipt = args + ["--receipt", sample]
            ok = receipt + ["--synthetic-approved"]
            sample.write_bytes(fragment.replace(b"\n", b"\r\n"))
            self.assertIn(b"match", subprocess.check_output(ok, cwd=ROOT))
            for cmd, data in (
                (receipt, fragment),
                (ok, fragment + b"PRIVATE"),
                (ok, b"\xff"),
                (CLI + ["replay", sample], b'{"limit":1,' + EXAMPLE.read_bytes()[1:]),
                (CLI + ["replay", sample], EXAMPLE.read_bytes() + b" " * (1 << 20)),
            ):
                sample.write_bytes(data)
                r = subprocess.run(cmd, capture_output=True, cwd=ROOT, check=False)
                self.assertEqual(r.returncode, 2)
                self.assertFalse(r.stdout)
                self.assertNotIn(b"PRIVATE", r.stderr)
