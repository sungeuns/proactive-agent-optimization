"""Audit the offline matrix without deriving truth from the proposed projection."""

import json
import shutil
import subprocess
import unittest
from unittest.mock import patch

from optional import allowance_edge as lab


class AllowanceEdge(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.object(lab, "shop", side_effect=AssertionError):
            cls.fixture = lab.load()

    def test_direct_subtotal_model_all_guest_carts(self):
        data = self.fixture
        observed = 0
        inputs = data["layout"]
        for g in data["groups"]:
            seen = iter(g["rows"])
            for unit in inputs["units"]:
                for coupon in inputs["discounts"]:
                    net = max(0, unit - coupon)
                    basis = unit if g["before"] else net
                    charge = g["fee"] if basis < 100000 else 0
                    self.assertEqual(next(seen), [unit - net, charge, net + charge])
                    observed += 1
            self.assertIsNone(next(seen, None))
        self.assertEqual(observed, 384)
        self.assertEqual(sum(map(len, data["controls"].values())), 27)

    def test_all_integer_discounts_small_shops(self):
        # Derive each shipping rule independently from the free-shipping threshold.
        # Verifies both interval endpoints, clipping, and the paid/free sentinels.
        cases = 0
        for unit in range(1, 14):
            for minimum in range(16):
                for fee in (1, 5, 15):
                    for before in (True, False):
                        payments = []
                        no_fee = []
                        for d in range(unit + 1):
                            qualifies = (unit if before else unit - d) >= minimum
                            if qualifies:
                                no_fee.append(d)
                            payments.append(unit - d + (0 if qualifies else fee))
                        public = {
                            "unit": unit,
                            "delivery": payments[0] - unit,
                            "flat": fee,
                            "through": max(no_fee, default=-1),
                        }
                        for d in range(unit + 3):
                            self.assertEqual(
                                lab.total(public, d), payments[min(d, unit)]
                            )
                            self.assertEqual(
                                lab.floor(public, d), min(payments[: d + 1])
                            )
                            cases += 1
        self.assertEqual(cases, 12480)

    @unittest.skipUnless(shutil.which("node"), "Node.js not installed")
    def test_agent_uses_effective_amount_and_cap(self):
        # Keep this cross-check separate from the direct-subtotal oracle above.
        script = """
        const assert=require("node:assert/strict");
        const agent=require("./tools/allowance.cjs");
        const data=require("./results/measured/allowance-edge.json");
        for (const group of data.groups) {
          group.public.forEach(({unit,flat,delivery,through},i)=>{
            const rate={unit,flat,through,shipping:delivery};
            const rows=group.rows.slice(8*i,8*i+8);
            let cheapest=Infinity;
            rows.forEach(([amount,,total],j)=>{
              const limit=data.layout.discounts[j];
              cheapest=Math.min(total,cheapest);
              if (j) assert.equal(agent.floor(rate,"required",amount).total,total);
              assert.equal(agent.floor(rate,"optional",amount).total,Math.min(total,rows[0][2]));
              assert.ok(agent.floor(rate,"cap",limit).total<=cheapest);
            });
          });
        }
        """
        subprocess.run(
            [shutil.which("node"), "-e", script], cwd=lab.ROOT, check=True, timeout=10
        )

    def test_one_won_can_destroy_free_shipping(self):
        g = self.fixture["groups"][-1]
        # Product 110,000, free shipping from 100,000 after discounts.
        i = self.fixture["layout"]["units"].index(110000)
        p = g["public"][i]
        self.assertEqual(
            g["rows"][8 * i + 3 : 8 * i + 5],
            [[10000, 0, 100000], [10001, 15000, 114999]],
        )
        self.assertEqual(lab.floor(p, 10001), 100000)
        self.assertEqual(lab.total(p, 10001), 114999)
        self.assertEqual(lab.decide(110000, 114999, False), 110000)
        self.assertEqual(lab.decide(110000, 114999, True), 114999)

    def test_no_code_fallback_only_if_allowed(self):
        denied = self.fixture["controls"]["minimum"]
        self.assertEqual(denied.count("coupon_rejected"), 9)
        self.assertIsNone(lab.decide(100000, None, True))
        self.assertEqual(lab.decide(100000, None, False), 100000)
        self.assertEqual(
            self.fixture["summary"]["rejectedChoices"],
            {"requiredPass": 0, "optionalPass": 3},
        )

    def test_free_shipping_flag_counterexample(self):
        controls = self.fixture["controls"]
        self.assertEqual(controls["minimum"][0], [1, 15000, 114998])
        # Same product, no-code shipping, threshold and coupon amount. In
        # 'either' the special flag changes the outcome and defeats the bound.
        self.assertEqual(
            controls["either"][:3],
            [[0, 15000, 114999], [1, 15000, 114998], [1, 0, 99998]],
        )
        p = self.fixture["groups"][-1]["public"][3]
        self.assertGreater(lab.floor(p, 1), 100000)
        self.assertLess(controls["either"][2][2], 100000)
        self.assertEqual(
            self.fixture["summary"]["eitherUnsafe"],
            [[99999, 114998, 99998], [100000, 100000, 99999]],
        )

    def test_paid_shipping_must_include_surcharge(self):
        p = self.fixture["groups"][-1]["public"][4]
        rows = self.fixture["controls"]["class"]
        self.assertEqual(rows[2], [0, 0, 100000])
        self.assertEqual(rows[3], [1, 22000, 121999])
        self.assertNotEqual(lab.total(p, 1), rows[3][2])
        self.assertEqual(lab.total({**p, "flat": 22000}, 1), rows[3][2])

    def test_cap_gate_recounts_from_measured_subsets(self):
        data = self.fixture
        counts = data["summary"]
        for name in ("required", "optional"):
            required = name == "required"
            passes = missed = qualified = 0
            for g in data["groups"]:
                for i, p in enumerate(g["public"]):
                    rows = g["rows"][i * 8 : (i + 1) * 8]
                    accepted = [r[2] <= 100000 for r in rows]
                    for j in range(1, 8):
                        option = accepted[j] or (not required and accepted[0])
                        valid = any(accepted[int(required) : j + 1])
                        passes += option
                        missed += valid and not option
                        qualified += valid
                        if valid:
                            self.assertLessEqual(
                                lab.floor(p, data["layout"]["discounts"][j]), 100000
                            )
            self.assertEqual(passes, 232 if required else 236)
            self.assertEqual(missed, 14)
            self.assertEqual(counts[name]["passAtOrBelowLimit"], qualified)
            self.assertEqual(counts[name]["floorMissed"], 0)
            self.assertEqual(
                counts[name]["floorExcludes"], counts[name]["holdDeliveryExcludes"]
            )
        probe = counts["exploratoryCaps"]["99999"]
        self.assertEqual(
            (probe["holdDeliveryExtraChecks"], probe["floorExtraChecks"]), (27, 0)
        )

    def test_inconsistent_public_fields_are_rejected(self):
        p = {"unit": 10, "delivery": 0, "through": 0, "flat": 15}
        for bad in (
            {"through": -1},
            {"flat": 0},
            {"through": 11},
            {"unit": True},
            {"extra": 1},
        ):
            with self.assertRaises(ValueError):
                lab.floor({**p, **bad}, 1)
        for d in (False, -1, 1.5, "10"):
            with self.assertRaises(ValueError):
                lab.total(p, d)

    def test_projection_integrity(self):
        self.assertEqual(self.fixture["orders"], 0)
        text = json.dumps(self.fixture).lower()
        self.assertNotRegex(
            text,
            r"04524|cookie|nonce|postcode|email|@|address|session|cart.token|customer",
        )
        # Keep the exact projection except for one changed guest total.
        changed = json.loads(lab.OUT.read_bytes())
        changed["groups"][0]["rows"][0][2] += 1
        with self.assertRaises(ValueError):
            lab.check(changed)


if __name__ == "__main__":
    unittest.main()
