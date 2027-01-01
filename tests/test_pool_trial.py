import hashlib
import json
import unittest
from fractions import Fraction as F
from pathlib import Path
from tempfile import TemporaryDirectory

from optional import pool_evidence as ev
from optional import pool_limits as bounds
from optional.basket_actions import units
from optional.woo import pool_display as display
from optional.woo import pool_trial as lab
from pao.core import Agent
from pao.demo import offer
from tools.pool_cost import compare


class PoolTrial(unittest.TestCase):
    def test_observed_demand_with_independent_checkout_actions(self):
        root = lab.RESULT.parent
        original = json.loads((root / "pool-interest.json").read_bytes())
        follow = json.loads((root / "pool-interest-pages.json").read_bytes())
        checks = (
            (original["cosmetics"], (35878, 14949)),
            (original["electronics"], (15408, 4740)),
            (follow["november"], (41498, 26586)),
        )
        _, weight, _ = units()
        self.assertEqual(weight, 5)
        for source, expected in checks:
            row = source["cases"]["return-10-14"]
            report = compare(
                {
                    "watches": row["watches"],
                    "direct_public": row["agent"],
                    "shared_public": row["batch"],
                    "setup": weight * row["enrolled"],
                    "private": weight * row["hit"],
                    "retry": 0,
                    "extra": 0,
                }
            )
            self.assertEqual((report["baseline"], report["proposed"]), expected)
            self.assertFalse(report["targets"]["10"]["met"])

    def test_assignments(self):
        raw = lab.RESULT.read_bytes()
        self.assertEqual(
            hashlib.sha256(raw).hexdigest(),
            "47a4ea0b40547346366c78bda72b390e8156b0937f17f5b1429a2a6dbb7bad0c",
        )
        data = json.loads(raw)
        checked = ev.check_trial(data)
        self.assertEqual(
            [checked[k]["recorded"] for k in lab.LANES], [46, 46, 48, 48, 48, 70, 76]
        )
        self.assertEqual(sum(r["checked"] for r in checked.values()), 628)
        self.assertEqual(checked["audit"]["sample"], 10)
        for r in checked.values():
            self.assertEqual(r["2000"], r["recorded"])
            self.assertEqual(r["3000"], r["recorded"])
        # A sample must never become a recipient.
        data["cases"][0]["arms"]["audit"]["checks"][0][1] = 92
        with self.assertRaises(ValueError):
            ev.check_trial(data)

    def test_screen_count(self):
        raw = display.RESULT.read_bytes()
        self.assertEqual(
            hashlib.sha256(raw).hexdigest(),
            "fc6c089382f708b392daff5bd1af74c568cc27ff515be2c704700f07cebfc837",
        )
        data = json.loads(raw)
        result = ev.check_display(data)
        self.assertEqual(
            [result[k]["confirmed"] for k in lab.LANES], [11, 11, 16, 24, 24, 24, 28]
        )
        self.assertEqual(sum(r["samples"] for r in result.values()), 22360)
        self.assertEqual(sum(r["checked"] for r in result.values()), 252)
        self.assertEqual(sum(r["sample"] for r in result.values()), 16)
        self.assertTrue(all(r["recorded"] == r["confirmed"] for r in result.values()))
        self.assertEqual(sum(len(e["unknown"]) for e in data["events"]), 0)
        first = data["events"][0]
        first["screens"]["a"]["score"]["confirmed"] = True
        with self.assertRaises(ValueError):
            ev.check_event(first)

    def test_reject_damaged_quotation(self):
        record = json.loads(display.RESULT.read_bytes())["events"][2]
        record["personal"][0][-1]["discount"] = 9999
        with self.assertRaises(ValueError):
            ev.check_event(record)

    def test_no_use_of_personal_data_for_scheduling(self):
        for mask in ("", "K", "J", "JK"):
            docs = ev.source(mask)
            expected = [z for z in lab.COUNTRIES if z[0] in mask]
            for name in ("audit", "text", "block"):
                self.assertEqual(
                    lab.screen(name, lab.document(name, {}, docs)), expected
                )
            self.assertEqual(lab.diagnostics("pair", expected), list(lab.COUNTRIES))
            self.assertEqual(
                lab.diagnostics("audit", expected),
                expected if len(mask) == 1 else list(lab.COUNTRIES),
            )
        self.assertEqual(lab.prioritize(["JP"], {"JP": 100000}), ["JP"])
        self.assertEqual(lab.prioritize(["JP"], {"JP": 100001}), ["KR"])
        self.assertEqual(lab.prioritize(["KR"], {"JP": 102000, "KR": 101000}), [])
        with self.assertRaises(ValueError):
            lab.screen(
                "block",
                lab.document("block", {}, ev.source("J")).replace(
                    "15,000", "15,001", 1
                ),
            )

    def test_resume_and_revocation(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "private.db"
            lab.prepare(path, 30)
            agent = Agent(path, lab.clock)
            heads = lab.front(agent, 10)
            _, sid = heads["JP"][0]
            agent.revoke(sid)
            fresh = Agent(path, lab.clock)
            candidates = lab.front(fresh, 10)
            self.assertEqual(candidates["JP"], heads["JP"][1:])
            self.assertEqual(candidates["KR"], heads["KR"])
            _, later = candidates["KR"][0]
            agent.revoke(later)
            current = offer(2, total=90000, sku=lab.SKU)
            self.assertEqual(fresh.decide(later, current, 2, "pool"), "inactive")
            self.assertEqual(fresh.receipts(), [])
            self.assertFalse(
                any(lab.front(Agent(path, lambda: lab.clock() + 5000), 10).values())
            )
            self.assertEqual(lab.front(fresh, 0)["JP"], [])
            self.assertEqual(
                len(lab.allocate(lab.front(fresh, 0), lab.COUNTRIES, 8, True)), 8
            )

    def test_limits(self):
        data = bounds.run()
        self.assertEqual(json.loads(bounds.RESULT.read_bytes()), data)
        self.assertEqual(len(data["scenarios"]), 750)
        self.assertEqual(data["cart_mismatch"]["none"]["accepted_of_7"], 0)
        self.assertEqual(data["cart_mismatch"]["save10"]["accepted_of_7"], 7)
        for k in (4, 8, 12, 32, 100):
            for mismatch in (F(0), F(1, 10), F(1)):
                cut = F(1, k) + F(k - 1, k) * mismatch
                r = bounds.outcomes(k, F(1, 100), cut, mismatch)
                self.assertEqual(r["terms"], r["sample"])
                self.assertEqual(r["first"], F(k, 100))
                self.assertEqual(r["balanced"], k // 2)
        with self.assertRaises(ValueError):
            bounds.outcomes(12, F(0), F(0), F(0))
