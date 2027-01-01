"""Program-time evidence, semantic controls and lossless schedule reconstruction."""

import json
import shutil
import unittest
from copy import deepcopy

from optional import launch_batch as b
from tools import launch_agent


class Batch(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads(b.OUT.read_bytes())

    def test_verify_all_measured_cells_and_baselines(self):
        summary = b.verify(self.data)
        self.assertEqual(len(summary), 8)
        for row in self.data["cells"]:
            n = row["n"]
            t = row["timers_ns"]
            self.assertEqual("repeat" in t, n <= 100)
            self.assertEqual("cold_cli" in t, n <= 100)
            if n == 1000:
                self.assertNotIn("repeat_to_js", row["summary"]["ratios"])
            self.assertEqual(
                row["summary"]["median_ms"]["js"], round(sorted(t["js"])[5] / 1e6, 5)
            )

    def test_reject_tampering(self):
        wrong = deepcopy(self.data)
        wrong["measured_sources"]["launch.js"] += "\n"
        with self.assertRaises(ValueError):
            b.verify(wrong)
        for key in ("timers", "sizes", "sha", "missing", "ratios", "inputs"):
            changed = deepcopy(self.data)
            r = changed["cells"][0]
            if key == "timers":
                r["timers_ns"]["read_html"].pop()
            if key == "sizes":
                r["sizes"]["json"][0] += 1
            if key == "sha":
                r["html_sha256"] = "0" * 64
            if key == "missing":
                changed["cells"].pop()
            if key == "ratios":
                r["summary"]["ratios"]["repeat_to_js"] = 999
            if key == "inputs":
                r["admin_bytes"] += 5
            with self.subTest(key=key), self.assertRaises(ValueError):
                b.verify(changed)

    def test_order_is_by_identity_not_file_sequence(self):
        for kind in b.PATTERNS:
            fixture = b.panel(10, kind)
            self.assertEqual(fixture["products"][0]["offerId"], "gla_10")
            self.assertEqual(fixture["admin"][0]["id"], 19)
            source = b.raw({"products": fixture["products"]})
            bindings = [(f"gla_{r['id']}", b.binding(r)) for r in fixture["admin"]]
            wanted = b.schedule(fixture)
            for fn in (b.repeat, b.indexed):
                self.assertEqual(fn(source, bindings, fixture["at"]), wanted)
                repeated = b.raw(
                    {"products": [*fixture["products"], fixture["products"][0]]}
                )
                with self.assertRaises(ValueError):
                    fn(repeated, bindings, fixture["at"])

    @unittest.skipUnless(
        shutil.which("node"), "Node.js required for browser module replay"
    )
    def test_javascript_outputs_and_device_parser(self):
        for pattern in b.PATTERNS:
            for n in b.SIZES:
                panel = b.panel(n, pattern)
                _, obj = b.js(panel)
                docs = b.public(panel)
                self.assertEqual(obj["times"], [])
                grant, now, expected = b.grants(panel)
                for fmt in ("html", "json"):
                    material = obj["result"][fmt].encode()
                    self.assertEqual(material, docs[fmt])
                    self.assertEqual(launch_agent.match(material, grant, now), expected)
                    self.assertNotIn(b"97500 KRW", material)
                    self.assertNotIn(b"salePrice", material)
                    self.assertNotIn(b"/product/", material)
                data = json.loads(docs["json"])
                self.assertEqual(len(data["checks"]), 1 if pattern == "shared" else n)
                parsed = launch_agent.parse_html(docs["html"].decode())
                self.assertEqual(parsed, data)

    def test_last_entry_can_expire_and_compact_controls_are_not_the_kit(self):
        data = b.panel(10, "staggered")
        docs = b.public(data)
        grant, now, _ = b.grants(data)
        for fmt in ("html", "json"):
            with self.assertRaises(ValueError):
                launch_agent.match(docs[fmt], grant, now + 900)
        for fmt in ("flat_json", "compact_html"):
            with self.assertRaises(ValueError):
                launch_agent.match(docs[fmt], grant, now)
