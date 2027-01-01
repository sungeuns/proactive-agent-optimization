"""Exercise the isolated local schedule, existing grant and optional one-time revision."""

import io
import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from tools import launch_agent as l
from tools import launch_kit as kit
from tools import launch_page as page
from tools.agenda_demo import BASE, Local, offer, policy


class Schedule(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.home = Path(d.name).resolve() / "watch"
        self.current = BASE * 1000
        clock = patch.object(l.a.c, "millis", lambda: self.current)
        clock.start()
        self.addCleanup(clock.stop)
        self.grant = policy() | {"reads": 2}
        self.data = {
            "format": "offerwatch-starts-1",
            "origin": l.a.c.LAB,
            "created": BASE,
            "checks": [[BASE + 600, [[11, "LEAD-B"]]]],
        }
        self.raw = l.a.c.compact(self.data)
        self.updated = l.a.c.compact(
            self.data
            | {"created": BASE + 2, "checks": [[BASE + 1500, [[11, "LEAD-B"]]]]}
        )

    def start(self, change=True):
        l.begin(self.home, self.grant, change)
        first = offer(BASE, BASE + 100, BASE + 200) | {"extensions": []}
        result = l.tick(self.home, self.raw, lambda _: Local(first))
        self.assertEqual(result["next"], (BASE + 601) * 1000)
        self.assertEqual(result["state"], "planned")
        self.current += 3000

    def test_html_and_json_and_unsupported_tags(self):
        t = l.demo()["events"]
        self.assertEqual(t["html"], t["json"])
        self.assertEqual(t["html"][1], [601, "checked", 2, 1, 1])
        self.assertEqual(t["timer"][1], [3600, "regular", 2, 0, 0])
        self.assertEqual(t["html"][-1][-1], 0)
        for raw in (
            l.HEAD.encode() + b"\n<script></script>\n</html>\n",
            b"{}",
            b"[]",
            self.raw.replace(b'"created"', b'"created":12,"created"'),
            b"\x80",
            b"x" * (l.LIMIT + 1),
        ):
            with self.assertRaises(ValueError):
                l.match(raw, self.grant, BASE)

    def test_canonical_rows_and_exact_scope(self):
        for override in (
            {"origin": "https://different.invalid"},
            {"checks": []},
            {"created": BASE - 900},
            {"created": BASE + 1},
            {"extra": 1},
            {"checks": [[BASE + 20, [[11, "NEW"]]]]},
            {"checks": [[BASE + 20, [[10, "lead-b"]]]]},
            {"checks": [[BASE + 20, [[True, "LEAD-A"]]]]},
            {"checks": [[BASE + 20, [[10, "0"]]]]},
            {"checks": [[BASE + 20, [[12, "X"], [11, "LEAD-B"]]]]},
            {"checks": [[BASE + 20, [[11, "LEAD-B"], [12, "lead-b"]]]]},
            {"checks": [[BASE + 20, [[11, "LEAD-B"]]], [BASE + 21, [[11, "Y"]]]]},
            {"checks": [[BASE + 20, [[11, "LEAD-B"]]], [BASE + 20, [[12, "Y"]]]]},
            {"checks": [[BASE + 30 * 86400 + 1, [[11, "LEAD-B"]]]]},
        ):
            with self.subTest(fields=list(override)), self.assertRaises(ValueError):
                l.match(l.a.c.compact(self.data | override), self.grant, BASE)
        self.assertIsNone(l.match(self.raw, self.grant, BASE + 600))
        self.assertIsNone(l.match(self.raw, self.grant | {"until": BASE + 603}, BASE))
        self.assertIsNone(
            l.match(self.raw, self.grant | {"item": [13, "OTHER", 100000]}, BASE)
        )
        self.assertEqual(l.match(self.raw, self.grant, BASE), BASE + 600)

    def test_no_permission(self):
        self.start(False)
        before = l.a.state(self.home)
        with self.assertRaises(ValueError):
            l.revise(self.home, self.updated)
        self.assertEqual(before, l.a.state(self.home))

    def test_rollback_and_clock_equal_noop(self):
        self.start()
        state = l.a.state(self.home)
        for raw in (
            self.raw,
            self.updated.replace(b"LEAD-B", b"LEAD-C"),
            self.updated.replace(b"LEAD-B", b"BAD"),
        ):
            with self.assertRaises(ValueError):
                l.revise(self.home, raw)
            self.assertEqual(state, l.a.state(self.home))
        same = self.data | {"created": BASE + 2}
        self.assertEqual(l.revise(self.home, l.a.c.compact(same))["state"], "unchanged")
        self.assertEqual(state, l.a.state(self.home))
        self.current = BASE * 1000 - 1
        with self.assertRaises(ValueError):
            l.revise(self.home, self.updated)

    def test_one_change_does_not_buy_a_read(self):
        self.start()
        r = l.revise(self.home, self.updated)
        self.assertEqual(
            r,
            {
                "state": "revised",
                "next": (BASE + 1501) * 1000,
                "alerts": [],
                "reads": 1,
                "spent": 0,
            },
        )
        self.assertEqual(l.a.pending(self.home), r["next"])
        with self.assertRaises(ValueError):
            l.revise(self.home, self.updated)
        self.current = (BASE + 601) * 1000
        self.assertEqual(
            l.tick(self.home, factory=lambda _: self.fail())["state"], "wait"
        )
        self.current = (BASE + 1501) * 1000
        page = offer(BASE + 1501, BASE + 1500, BASE + 1600, unit=97501)
        r = l.tick(self.home, factory=lambda _: Local(page))
        self.assertEqual(
            [r["state"], r["reads"], r["spent"], r["alerts"]], ["above", 2, 0, []]
        )
        self.assertIsNone(l.a.pending(self.home))
        with self.assertRaises(ValueError):
            l.revise(self.home, self.updated)

    def test_bad_input_does_not_expend_grant(self):
        l.begin(self.home, self.grant)
        with self.assertRaises(ValueError):
            l.tick(self.home, b"{", factory=lambda _: self.fail())
        self.assertEqual(l.a.state(self.home)["reads"], 0)
        self.assertEqual(l.a.stop(self.home)["hide"], [1])
        with self.assertRaises(ValueError):
            l.revise(self.home, self.updated)

    def test_no_changes_after_due_or_with_other_policy(self):
        self.start()
        self.current = (BASE + 601) * 1000
        with self.assertRaises(ValueError):
            l.revise(self.home, self.updated)
        self.home = self.home.parent / "several"
        self.grant["reads"] = 3
        self.current = BASE * 1000
        self.start()
        with self.assertRaises(ValueError):
            l.revise(self.home, self.updated)

    def test_static_kit_and_demo(self):
        body = kit.package()
        with zipfile.ZipFile(io.BytesIO(body)) as archive:
            self.assertIsNone(archive.testzip())
            self.assertEqual(archive.read(kit.PLUGIN), kit.cart_only())
            self.assertNotIn(b"woocommerce_get_price_html", kit.cart_only())
            self.assertIn(b"CartItemSchema::IDENTIFIER", kit.cart_only())
        path = self.home.parent / "pilot.zip"
        path.write_bytes(body)
        cmd = [sys.executable, "-I", "-B", path]
        self.assertEqual(json.loads(subprocess.check_output(cmd + ["demo"])), l.demo())
        self.assertNotEqual(
            subprocess.run(
                cmd + ["begin", self.home], capture_output=True, check=False
            ).returncode,
            0,
        )
        self.assertFalse(self.home.exists())
        self.assertEqual(page.render(), page.PAGE.read_text())
