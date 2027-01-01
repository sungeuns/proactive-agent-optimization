import copy
import json
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from optional.resend_panel import SAMPLE
from tools import resend

NOW = "2030-02-10T02:59:00Z"


class TestRevision(unittest.TestCase):
    def setUp(self):
        self.first = resend.read_notice(SAMPLE.parent / "first.html")
        self.new = resend.read_notice(SAMPLE.parent / "next.html")
        self.local = json.loads((SAMPLE.parent / "local.json").read_bytes())

    def test_edit(self):
        for typed in (True, False):
            notice = resend.revise(self.first, self.new[2], typed)
            self.assertEqual(resend.parse(notice), self.new)
            self.assertEqual(resend.revise(self.new, self.new[2], typed), notice)
            self.assertEqual(
                resend.parse(resend.revise(self.new, self.first[2], typed))[1], 3
            )
            self.assertNotIn("ceiling", notice)
            self.assertNotIn("allowed", notice)
        for alternate in ({"sku": "OTHER"}, {"until": NOW}, {"private": "member"}):
            with self.assertRaises(ValueError):
                resend.revise(self.first, self.new[2] | alternate)

    def test_repeat_scope_and_order(self):
        for order in (
            [self.first, self.new],
            [self.new, self.first],
            [self.new, self.new, self.first],
        ):
            selected = resend.plan(self.local, NOW, order)
            self.assertEqual(selected["revision"], 2)
            self.assertEqual(
                selected["candidates"],
                [
                    {
                        "code": "perk02",
                        "estimate": 95000,
                        "shipping": 0,
                        "discount": 15000,
                    }
                ],
            )
        for wrong in [
            ("OTHER", 1, self.first[2]),
            (self.first[0], 1, self.new[2]),
            (self.first[0], 2, self.first[2] | {"sku": "OTHER"}),
        ]:
            with self.assertRaises(ValueError):
                resend.plan(self.local, NOW, [self.first, wrong])
        for group in ([], [self.new] * 65):
            with self.assertRaises(ValueError):
                resend.plan(self.local, NOW, group)

    def test_clocks(self):
        for mod, at, expected in (
            ({"revoked": True}, NOW, "revoked"),
            ({}, "2030-02-10T02:57:59Z", "quiet"),
            ({}, "2030-02-10T02:58:00Z", "check_cart"),
            ({}, self.new[2]["until"], "expired"),
        ):
            self.assertEqual(
                resend.plan(self.local | mod, at, [self.new])["status"], expected
            )
        copy_local = copy.deepcopy(self.local)
        copy_local["approval"]["allowed"] = ["perk01"]
        self.assertEqual(resend.plan(copy_local, NOW, [self.new])["status"], "no_hint")
        for change in ({"revoked": "false"}, {"campaign": "OTHER"}, {"unknown": True}):
            with self.assertRaises(ValueError):
                resend.plan(self.local | change, NOW, [self.new])

    def test_restart(self):
        def run(*args):
            out = StringIO()
            with (
                redirect_stdout(out),
                redirect_stderr(StringIO()),
                patch.object(
                    sys,
                    "argv",
                    [
                        "resend",
                        "resume",
                        str(SAMPLE.parent / "local.json"),
                        *map(str, args),
                    ],
                ),
            ):
                resend.main()
            return json.loads(out.getvalue())

        old = SAMPLE.parent / "first.html"
        new = SAMPLE.parent / "next.html"
        with TemporaryDirectory() as tmp:
            latest = Path(tmp) / "current.html"
            self.assertEqual(
                run(old, new, "--at", "2030-02-10T02:57:00Z", "--save-current", latest)[
                    "status"
                ],
                "quiet",
            )
            self.assertFalse(latest.exists())
            run(old, new, "--at", NOW, "--save-current", latest)
            self.assertEqual(latest.read_bytes(), new.read_bytes())
            self.assertEqual(run(latest, old, "--at", NOW)["revision"], 2)
            with self.assertRaises(SystemExit):
                run(old, "--at", NOW, "--save-current", latest)
            self.assertEqual(latest.read_bytes(), new.read_bytes())

    def test_no_mismatched_header_or_terms(self):
        body = resend.render(*self.new, typed=True)
        for bad in [
            body.replace("Revision 2", "Revision 02"),
            body.replace("LAMP-006", "Lamp"),
            body.replace("Free delivery yes", "Free delivery no"),
            body + "\n",
            body.replace("SKU LAMP", "SKU OTHER"),
        ]:
            with self.assertRaises(ValueError):
                resend.parse(bad)
