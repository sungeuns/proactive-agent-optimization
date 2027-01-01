"""Verify intervention, preflight and separate notice effects on held-out cases."""

import unittest
from copy import deepcopy

from optional import markup_shape as lab


def case(data, name):
    return next(c for c in data["cases"] if c["name"] == name)


def phase(data, name, step):
    return case(data, name)["phases"][step]


class ShapeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = lab.parse(lab.measured("first").read_bytes())
        cls.doc = lab.report()

    def test_cart_read_and_preflight_accounting(self):
        lab.exact(lab.parse(lab.OUT.read_bytes()), self.doc)
        for run, report in self.doc["runs"].items():
            data = lab.parse(lab.measured(run).read_bytes())
            phases = [p for c in data["cases"] for p in c["phases"]]
            enrollments = [c["phases"][0] for c in data["cases"][:10]]
            post = [p for c in data["cases"][:10] for p in c["phases"][1:]]
            cost = report["accounting"]
            self.assertEqual(cost["probes"], 51)
            self.assertEqual(cost["orders"], 0)
            self.assertEqual(cost["restarts"], 17)
            self.assertEqual(cost["agent_carts"], sum(len(p["carts"]) for p in phases))
            self.assertEqual(cost["all_carts"], data["cartCount"])
            self.assertEqual(cost["page_reads"], 50 * 12)
            self.assertEqual(cost["preflight_gets"], 17 * 4)
            self.assertEqual(cost["openclaw_gets"], 668)
            self.assertEqual(data["openclaw"]["gets"], 668)
            calibration = report["primary_preflight"]
            self.assertEqual(calibration["gets"], 40)
            self.assertEqual(calibration["B"] + calibration["C"], 10)
            self.assertEqual(
                calibration["extracted_bytes"],
                sum(
                    m["bytes"]
                    for c in data["cases"][:10]
                    for m in c["preflight"].values()
                ),
            )
            self.assertEqual(
                calibration["html_bytes"],
                sum(
                    c["phases"][0]["bytes"][m[-1]]
                    for c in data["cases"][:10]
                    for m in lab.PREFLIGHT
                ),
            )
            for m in lab.METHODS:
                enrollment = report["registration"][m]
                self.assertEqual(enrollment["reads"], 10)
                self.assertEqual(
                    enrollment["html_bytes"],
                    sum(p["bytes"][m[-1]] for p in enrollments),
                )
                self.assertEqual(
                    enrollment["extracted_bytes"],
                    sum(p["extract"][m]["bytes"] for p in enrollments),
                )
                metrics = report["extraction"][m]
                score = report["totals"][m]
                self.assertEqual(metrics["reads"], 20)
                self.assertEqual(score["reads"], 20)
                self.assertEqual(score["watches"], 10)
                self.assertEqual(score["eligible"], 10)
                self.assertEqual(score["checks"], sum(m in p["carts"] for p in post))
                self.assertEqual(score["with_registration"], 10 + score["checks"])
                self.assertEqual(
                    score["hits"],
                    sum(m in p["rows"] and p["ack"] < lab.END for p in post),
                )
                self.assertEqual(score["hits"], score["first_hit"])
                self.assertEqual(
                    metrics["html_bytes"], sum(p["bytes"][m[-1]] for p in post)
                )
                self.assertEqual(
                    metrics["extracted_bytes"],
                    sum(p["extract"][m]["bytes"] for p in post),
                )
                self.assertEqual(
                    metrics["lines"],
                    sum(p["seen"][m]["source"] == "line" for p in post),
                )
                self.assertEqual(
                    metrics["quotes_present"],
                    sum(p["extract"][m]["quotes"] > 0 for p in post),
                )
            for key, counts in report["paired"].items():
                new, old = key.split("_vs_")
                self.assertEqual(sum(counts.values()), 10)
                self.assertEqual(
                    counts["both"] + counts["gained"], report["totals"][new]["hits"]
                )
                self.assertEqual(
                    counts["both"] + counts["lost"], report["totals"][old]["hits"]
                )

    def test_preflight_choice_and_adverse_controls(self):
        for run in lab.RUNS:
            data = lab.parse(lab.measured(run).read_bytes())
            for c in data["cases"]:
                passed = {
                    k: all(
                        not v["truncated"] and v["quotes"] == 1
                        for key, v in c["preflight"].items()
                        if key.endswith(k)
                    )
                    for k in ("B", "C")
                }
                choice = "C" if passed["C"] and not passed["B"] else "B"
                for p in c["phases"]:
                    self.assertEqual(p["hashes"]["E"], p["hashes"][choice])
                    self.assertNotEqual(p["hashes"]["B"], p["hashes"]["C"])
                for m in lab.METHODS:
                    self.assertLessEqual(
                        sum(m in p["carts"] for p in c["phases"][1:]), 1
                    )
            stale = phase(data, "stale", 2)
            phantom = phase(data, "phantom", 1)
            for mode in lab.MODES:
                m = mode + "D"
                self.assertEqual(stale["seen"][m]["shipping"], 4000)
                self.assertEqual(stale["probe"]["shipping"], 2500)
                self.assertNotIn(m, stale["carts"])
                self.assertEqual(phantom["seen"][m]["shipping"], 2500)
                self.assertEqual(phantom["carts"][m]["shipping"], 4000)
                self.assertNotIn(m, phantom["messages"])
            for key in ("requested", "extract", "seen", "carts", "messages", "rows"):
                self.assertFalse(phase(data, "revoke", 2)[key])
            expiry = phase(data, "expiry", 2)
            self.assertGreaterEqual(expiry["received"], lab.END)
            self.assertFalse(expiry["rows"])
            cut = phase(data, "cut", 2)
            self.assertTrue(any(r["truncated"] for r in cut["extract"].values()))
            for m, meta in cut["extract"].items():
                if meta["truncated"]:
                    self.assertEqual(cut["seen"][m]["source"], "unknown")

    def reject(self, *changes):
        for i, change in enumerate(changes):
            with self.subTest(change=i):
                data = deepcopy(self.raw)
                change(data)
                with self.assertRaises(ValueError):
                    lab.audit("first", data)

    def test_reject_missing_calibration_swaps_and_corrupt_inputs(self):
        def row(d):
            return phase(d, "p1-late", 0)

        def changed_selection(d):
            hashes = phase(d, "shift", 1)["hashes"]
            hashes["E"] = hashes["B"] if hashes["E"] != hashes["B"] else hashes["C"]

        self.reject(
            lambda d: d["cases"][0].pop("preflight"),
            lambda d: d["cases"][0]["preflight"].pop("textC"),
            lambda d: d["cases"][0]["preflight"]["textB"].update(gets=True),
            lambda d: d["cases"][0]["preflight"]["textC"].update(sha256="1" * 64),
            lambda d: d["cases"][0]["preflight"]["markdownC"].update(quotes=3),
            lambda d: d["openclaw"].update(gets=600),
            lambda d: d.update(cartCount=d["cartCount"] - 1),
            lambda d: row(d).update(sameText=1),
            lambda d: row(d).update(paired=False),
            lambda d: row(d)["bytes"].update(B=row(d)["bytes"]["A"]),
            lambda d: row(d)["bytes"].update(A=row(d)["bytes"]["A"] - 1),
            lambda d: row(d)["bytes"].update(C=row(d)["bytes"]["B"] + 1),
            lambda d: row(d)["hashes"].update(B=row(d)["hashes"]["C"]),
            lambda d: row(d)["bytes"].update(F=row(d)["bytes"]["B"]),
            lambda d: row(d)["hashes"].update(D="1" * 64),
            lambda d: row(d)["extract"]["textD"].update(sha256="2" * 64),
            lambda d: row(d)["extract"]["textE"].update(bytes=1),
            lambda d: row(d)["extract"].pop("markdownF"),
            changed_selection,
        )

    def test_reject_forged_confirmation_and_delivery(self):
        self.reject(
            lambda d: phase(d, "stale", 2)["seen"]["textD"].update(shipping=2500),
            lambda d: phase(d, "phantom", 1)["seen"]["markdownD"].update(shipping=4000),
            lambda d: phase(d, "phantom", 1)["carts"]["textD"].update(shipping=2500),
            lambda d: phase(d, "phantom", 1)["messages"].update(
                textD={"sku": "LEAD-B", "total": 100000}
            ),
            lambda d: phase(d, "p1-brief", 1)["state"]["textD"].update(spent=True),
            lambda d: phase(d, "p5-late", 2)["order"].reverse(),
            lambda d: phase(d, "revoke", 2)["requested"].update(textD=0),
            lambda d: phase(d, "expiry", 2).update(accepted=True),
            lambda d: phase(d, "cut", 2)["seen"]["textC"].update(
                source="line", unit=97500, shipping=2500
            ),
            lambda d: d["cases"][-1].update(restart=False),
            lambda d: d["cases"].pop(),
        )
