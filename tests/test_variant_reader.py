import json
import unittest

from optional import variant_reader as v


class VariantReader(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.results = v.analyze(
            json.loads(v.OUT.read_bytes()), json.loads(v.FOLLOW.read_bytes())
        )

    def test_capture(self):
        self.assertEqual(self.results["requests"], 304)
        self.assertEqual(self.results["identical_pairs"], 64)
        self.assertEqual(self.results["browser_pages"], 24)
        self.assertEqual(
            self.results["same_price_for_all"][384]["ineligible_passed"], 163
        )
        self.assertEqual(
            self.results["faults"],
            {
                "raw_only_candidate": 32,
                "body_only_candidate": 36,
                "held_for_review": 80,
                "raw_duplicate": 16,
                "body_duplicate": 12,
                "missing_body": 20,
            },
        )

    def test_coverage(self):
        for key in v.KEYS:
            short = key.startswith("4096")
            for size in v.SIZES:

                def row(stage, style, size=size, key=key):
                    return self.results[stage][f"{size}-{style}-{key}"]

                for style, limit in zip(
                    v.STYLES,
                    (78, 0, 57, 104) if short else (384, 0, 332, 384),
                    strict=True,
                ):
                    amount = min(size, limit)
                    value = row("paired", style)
                    self.assertEqual(value["complete"], amount)
                    self.assertIsNone(value["sold"])
                    self.assertEqual(value["last"], value["sold_then_last"])
                    self.assertEqual(
                        value["last"], f"BED-{size:03}" if size == amount else None
                    )
                    self.assertEqual(
                        value["two"], value["last"] or ("BED-003" if amount else None)
                    )
                for style in ("table", "open", "closed"):
                    self.assertEqual(row("paired", "table"), row("follow", style))
                self.assertEqual(row("paired", "control"), row("follow", "select"))
                self.assertEqual(row("paired", "compact"), row("follow", "compact"))
                self.assertEqual(row("follow", "selected")["complete"], 1)
                self.assertIsNone(row("follow", "selected")["two"])

    def test_reject_broken_and_duplicate(self):
        body = v.render(4, "control", "tagged")
        with self.assertRaises(ValueError):
            v.raw_group(body.replace("KRW", "USD", 1))
        self.assertIsNone(v.raw_group(v.render(4, "table", "ld_extra")))
        row = "BED-002 C001 M KRW 71000 SOLDOUT"
        self.assertIsNone(v.parse(row + "\n" + row.replace("71000", "92000")))
        self.assertEqual(v.parse(row[:-1]), [])
        self.assertEqual(v.parse(row.replace(" KRW", "\nKRW")), [])
        self.assertIsNone(v.pick(v.stock(4), ["BED-002"]))

    def test_corruption(self):
        data = json.loads(v.OUT.read_bytes())
        data["samples"][0]["sha256"] = "bad"
        with self.assertRaises(ValueError):
            next(v.checked(data, False))
        browser = json.loads(v.FOLLOW.read_bytes())["browser"]
        browser["samples"][0]["after"] = "bad"
        with self.assertRaises(ValueError):
            v.browser_checks(browser)
