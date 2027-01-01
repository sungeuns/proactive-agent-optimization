"""Run the offline Woo checker as delivered, including expiry and request bounds."""

import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from optional import catch_batch_kit as kit
from tools import offerwatch_catch_batch as reader
from tools import offerwatch_catch_batch_cli as commands
from tools.offerwatch_catch_batch_split import split

w = reader.w


class EndProof(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = json.loads(kit.live.FILE.read_bytes())
        cls.demo = kit.samples(cls.doc)
        cls.zip = kit.package()

    def launch(self, *args, data=b"", code=0):
        with tempfile.TemporaryDirectory() as folder:
            program = Path(folder) / kit.NAME
            program.write_bytes(self.zip)
            blob = data if type(data) is bytes else w.encode(data).encode()
            run = subprocess.run(
                [sys.executable, "-I", "-B", "-S", str(program), *args],
                input=blob,
                cwd=folder,
                capture_output=True,
                timeout=5,
                check=False,
            )
            self.assertEqual(run.returncode, code, run.stderr)
            self.assertEqual(run.stderr, b"")
            self.assertEqual(list(Path(folder).iterdir()), [program])
            return w.read(run.stdout)

    def test_examples(self):
        out = self.launch("demo")
        self.assertEqual(
            out["checks"],
            [
                "matched",
                "matched",
                "no_discount",
                "too_late",
                "price_changed",
                "matched",
            ],
        )
        self.assertEqual(out["sent"] + out["orders"], 0)
        case = self.launch("example")
        self.assertEqual(self.launch("review", data=case)["total"], 99000)
        self.assertEqual(
            self.launch("inspect", "WX-1", data=case["raw"].encode())["status"], "timed"
        )

    def test_saved_page(self):
        for sample in self.demo:
            raw = sample["raw"].encode()
            page = (
                b'<html><script src="unloaded"></script><body>'
                + raw
                + b"</body></html>"
            )
            self.assertEqual(
                commands.audit(page, sample["sku"]), reader.product(raw, sample["sku"])
            )
        self.assertEqual(self.launch("page", "WX-6", data=page)["unit"], 90000)
        for bad in (
            page + raw,
            b"<template>" + raw + b"</template>",
            raw[:-10],
            b"x" * 2097153,
            b'<script type="application/ld+json" src="skip"></script>',
            b"<html></html>",
        ):
            with self.assertRaises(ValueError):
                commands.audit(bad, "WX-6")
        self.assertEqual(
            self.launch("page", "WX-1", data=page, code=2), {"status": "hold"}
        )

    def test_date_boundaries_and_offsets(self):
        x = "2026-12-29T21:00:00+09:00"
        self.assertEqual(reader.stamp(x), reader.stamp("2026-12-29T12:00:00Z"))
        for bad in (
            "2026-12-29",
            x[:-6],
            x[:-6] + "-00:00",
            x[:-6] + "+15:00",
            x[:5] + "19" + x[7:],
            x[:-6] + ".2Z",
            False,
        ):
            with self.assertRaises(ValueError):
                reader.stamp(bad)

    def test_product_in_woocommerce_graph(self):
        case = self.demo[0]
        product = json.loads(reader.SCRIPT.fullmatch(case["raw"])[1])
        context = product["@context"]
        doc = {
            "@context": context,
            "@graph": [{"@type": "BreadcrumbList", "@context": context}, product],
        }

        def script():
            return '<script type="application/ld+json">' + w.encode(doc) + "</script>"

        mark = script()
        self.assertEqual(
            self.launch("page", "WX-1", data=mark.encode())["status"], "timed"
        )
        self.assertEqual(
            self.launch("inspect", "WX-1", data=mark.encode())["status"], "timed"
        )
        self.assertEqual(
            self.launch("review", data=case | {"raw": mark})["status"], "matched"
        )
        for invalid in ("https://unapproved.invalid/", {"price": "other"}, None):
            product["@context"] = invalid
            with self.assertRaises(ValueError):
                commands.audit(script().encode(), "WX-1")
        product["@context"] = context
        doc["@graph"].append(product)
        with self.assertRaises(ValueError):
            commands.audit(script().encode(), "WX-1")

    @staticmethod
    def evaluate(entry):
        normalized = copy.deepcopy(entry)
        raw = normalized.pop("raw").encode()
        return reader.review(raw, **normalized)

    def test_expired_receipt_and_shortened_end(self):
        check = self.demo[0]
        start = check["bill"]["checked_ms"]
        self.assertEqual(
            self.evaluate(check | {"now_ms": start + 1001}), {"status": "stale"}
        )
        self.assertEqual(
            self.evaluate(check | {"now_ms": start + 1000})["status"], "matched"
        )
        for key in ("guard", "verified"):
            event = check | {key: check[key] | {"until_ms": check["now_ms"] + 4000}}
            self.assertEqual(self.evaluate(event), {"status": "too_late"})
        earlier = check["now_ms"] + 4200
        event = check | {"verified": check["verified"] | {"announced_end_ms": earlier}}
        self.assertEqual(self.evaluate(event)["remove_by_ms"], earlier)

    def test_fail_closed_changes(self):
        ref = self.demo[0]
        for obj, key, value in [
            (None, "url", "https://invalid.example/"),
            (None, "sku", "WX-6"),
            ("bill", "qty", True),
            ("bill", "stock", False),
            ("bill", "fee", 4001),
            ("bill", "total", 100000),
            ("guard", "status", "cancelled"),
            ("verified", "status", "spent"),
            ("verified", "sku", "WX-3"),
            ("verified", "total", 98000),
        ]:
            item = copy.deepcopy(ref)
            (item[obj] if obj else item)[key] = value
            self.assertEqual(self.evaluate(item), {"status": "hold"})
        self.assertEqual(
            self.launch("review", data=ref | {"op": "activate"}, code=2),
            {"status": "hold"},
        )

    def test_ambiguous_or_changed_native_markup(self):
        ref = self.demo[0]
        raw = ref["raw"]
        node = json.loads(reader.SCRIPT.fullmatch(raw)[1])
        base = node["offers"][0]
        for field, value in [
            ("availability", "https://schema.org/OutOfStock"),
            ("priceCurrency", "USD"),
            ("price", "95001"),
            ("validThrough", "2026-12-29"),
            ("priceValidUntil", "2030-12-29"),
            ("validFrom", base["validThrough"]),
        ]:
            changed = node | {"offers": [base | {field: value}]}
            self.assertEqual(
                self.evaluate(ref | {"raw": w.encode(changed)}), {"status": "hold"}
            )
        changed = node | {
            "offers": [{k: v for k, v in base.items() if k != "validThrough"}]
        }
        self.assertEqual(
            self.evaluate(ref | {"raw": w.encode(changed)}), {"status": "no_time"}
        )
        for body in [
            raw + raw,
            raw.replace('"sku":', '"sku":"WX-1","sku":'),
            w.encode(node | {"offers": [base, base]}),
            w.encode(node | {"isVariantOf": "other"}),
        ]:
            self.assertEqual(self.evaluate(ref | {"raw": body}), {"status": "hold"})

    def test_split_and_rotate_do_not_add_scope(self):
        for size in (1, 2, 17, 43, 99, 100):
            skus = [f"AA-{n:03d}" for n in range(size)]
            for visits in range(1, min(size, 16) + 1):
                groups = split(skus, visits)
                self.assertEqual([name for row in groups for name in row], skus)
                self.assertLessEqual(len(groups[0]) - len(groups[-1]), 1)
                self.assertEqual(len(groups), visits)
        for invalid in (
            [],
            ["A", "A"],
            ["A", "a"],
            ["A", "B,"],
            ["B", "A"],
            ["A"] * 101,
        ):
            with self.assertRaises(ValueError):
                split(invalid, 1)
        for n in (0, 2, False, 1.0):
            with self.assertRaises(ValueError):
                split(["A"], n)
        args = {"skus": ["A", "B", "C", "D"]}
        result = self.launch("split", data=args | {"visits": 2})
        self.assertEqual([r["skus"] for r in result], [["A", "B"], ["C", "D"]])
        self.assertEqual(
            self.launch("rotate", data=args | {"after": "B"}), ["C", "D", "A", "B"]
        )
        self.assertEqual(
            self.launch("split", data=args | {"visits": 5}, code=2), {"status": "hold"}
        )

    def test_tampered_markup_and_earlier_job(self):
        for i in (0, 1):
            doc = copy.deepcopy(self.doc)
            if i:
                doc["after_view"][2]["html"] = doc["before_view"][2]["html"].replace(
                    '<ins aria-hidden="true">', "<ins>"
                )
            else:
                doc["short_jobs"][0]["at"] = doc["closed"]["end"] + 1
            with self.assertRaises(ValueError):
                kit.check.verify(doc)
