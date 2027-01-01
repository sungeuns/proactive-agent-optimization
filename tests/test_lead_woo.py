"""Offline checks against the WooCommerce exporter's exact bytes and guest carts."""

import json
import shutil
import subprocess
import unittest
from datetime import datetime
from zoneinfo import ZoneInfo

from optional.lead_woo import (
    APPROVED,
    BEFORE,
    REPORT,
    SALE,
    SMALL,
    grade,
    rows,
    runtime,
)


class NativeWooCSV(unittest.TestCase):
    def setUp(self):
        self.data = json.loads(REPORT.read_bytes())
        self.phases = self.data["phases"]
        self.sample = rows(SALE, self.phases["sale"]["export"])

    def test_default_export_and_exact_selected_projection(self):
        summary = grade(self.data)
        self.assertEqual(summary["paired"], {"added": 88, "rejected": 24})
        self.assertEqual(len(self.sample["10"]), 48)
        self.assertNotIn("Currency", self.sample["10"])
        self.assertEqual(
            self.sample["10"]["Date sale price starts"].split()[1], "3:04:05"
        )
        self.assertEqual(
            self.sample["10"]["Date sale price ends"].split()[1], "8:09:10"
        )
        self.assertEqual(self.sample["28"]["SKU"], "000719")
        self.assertEqual(self.sample["32"]["Name"], "예시 조명, 연노랑")

    def test_same_bytes_across_fee_and_rate_changes(self):
        self.assertEqual(
            len(
                {
                    self.phases[k]["export"]["sha256"]
                    for k in ("sale", "shipping", "fee")
                }
            ),
            1,
        )
        self.assertEqual(
            [v["carts"]["11"]["cart"]["total"] for v in self.phases.values()],
            [111000, 101500, 100000, 102200],
        )
        self.assertEqual(
            [v["carts"]["14"]["cart"]["total"] for v in self.phases.values()],
            [100000, 103999, 102499, 104699],
        )
        self.assertEqual(self.phases["sale"]["carts"]["19"]["cart"]["tax"], 9600)

    def test_no_public_authority_from_identical_export(self):
        phase = self.phases["sale"]
        unlock = self.data["controls"]["unlock"]
        self.assertTrue(phase["guest"]["items"]["23"]["buy"])
        self.assertEqual(phase["carts"]["23"]["cart"]["code"], 400)
        self.assertTrue(phase["stored"]["23"]["password"])
        self.assertEqual(phase["export"]["sha256"], unlock["export"]["sha256"])
        self.assertEqual(unlock["cart"]["cart"]["total"], 97500)
        self.assertEqual(
            self.data["controls"]["jpy"]["cart"]["cart"]["currency"], "JPY"
        )

    def test_stock_and_variation_controls(self):
        cart = self.phases["sale"]["carts"]
        self.assertEqual(self.sample["18"]["In stock?"], "backorder")
        self.assertEqual(cart["18"]["cart"]["total"], 100000)
        self.assertEqual(self.sample["34"]["Sale price"], "")
        self.assertEqual(self.sample["36"]["Parent"], "BED")
        self.assertEqual(
            cart["34"]["cart"]["error"], "woocommerce_rest_missing_attributes"
        )
        self.assertEqual(cart["36"]["cart"]["total"], 99000)
        self.assertEqual(cart["37"]["cart"]["code"], 400)

    def test_times_and_counters(self):
        summary = grade(self.data)
        self.assertEqual(summary["scored"], 56)
        scores = summary["scores"]
        self.assertEqual(
            [
                scores[k]["exact"]
                for k in (
                    "sale_cell",
                    "window",
                    "original_rate",
                    "current_rate",
                    "all_known",
                )
            ],
            [12, 16, 31, 42, 56],
        )
        self.assertEqual(scores["current_rate"]["false_low"], 5)
        self.assertEqual(scores["all_known"]["above_to_target"], 7)
        self.assertEqual(self.data["edge"]["during"]["cart"]["total"], 97900)

    def test_tampering_rejected(self):
        self.phases["sale"]["carts"]["11"]["cart"]["shipping"] -= 1
        with self.assertRaises(ValueError):
            grade(self.data)

    @unittest.skipUnless(shutil.which("node"), "Optional local JavaScript runtime")
    def test_offline_js_from_real_seller_exports(self):
        program = """
        const fs=require('fs'),Lead=require('./tools/lead.js');
        const p=JSON.parse(fs.readFileSync(0,'utf8'));
        const out=Lead.build(p,Lead.stamp(p.at));
        const machine=JSON.parse(Lead.output(out,'id').json);
        console.log(JSON.stringify({rows:machine.rows,prior:out.items.map(i=>[i.r[0],i.prev])}));
        """

        def instant(phase):
            return datetime.fromtimestamp(
                self.phases[phase]["export"]["at"], ZoneInfo("Asia/Seoul")
            ).strftime("%Y-%m-%d %H:%M:%S")

        for phase, current, ids in [
            ("sale", SALE, APPROVED),
            ("sale", SMALL, range(10, 15)),
            ("shipping", SALE, APPROVED),
        ]:
            with self.subTest(phase=phase, current=current):
                prior = "before" if phase == "sale" else "sale"
                payload = {
                    "shop": "https://offerwatch.invalid",
                    "mode": "csv",
                    "current": current.read_text(),
                    "before": (BEFORE if phase == "sale" else SALE).read_text(),
                    "approved": "\n".join(
                        f"{i} {self.sample[str(i)]['SKU']}" for i in ids
                    ),
                    "at": instant(phase),
                    "was": instant(prior),
                    "fee": "4000" if phase == "sale" else "2500",
                    "oldfee": "4000",
                    "free": "100000",
                    "oldfree": "100000",
                }
                call = subprocess.run(
                    ["node", "-e", program],
                    cwd=runtime.ROOT,
                    input=json.dumps(payload),
                    text=True,
                    capture_output=True,
                    timeout=8,
                    check=True,
                )
                out = json.loads(call.stdout)
                self.assertEqual([r[0] for r in out["rows"]], list(ids))
                for pid, sku, price, shipping, _ in out["rows"]:
                    c = self.phases[phase]["carts"][str(pid)]["cart"]
                    self.assertEqual(
                        [sku, price, shipping, price + shipping],
                        [c["sku"], c["unit"], c["shipping"], c["total"]],
                    )
                for pid, old in out["prior"]:
                    self.assertEqual(
                        old, self.phases[prior]["carts"][str(pid)]["cart"]["total"]
                    )
