"""Offline checks of live cart counts, restart continuity and cutoff behavior."""

import unittest
from copy import deepcopy

from optional import markup_live as lab


def phase(raw, name, step):
    return next(c for c in raw["cases"] if c["name"] == name)["phases"][step]


class PackingTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = lab.parse(lab.measured("first", packing=True).read_bytes())
        cls.doc = lab.report(packing=True)

    def test_new_fees_compared_against_saved_baseline(self):
        self.assertEqual(lab.parse(lab.PACKING_OUT.read_bytes()), self.doc)
        old = lab.report()["pooled"]["totals"]
        new = self.doc["pooled"]["totals"]
        for key in ("rate", "text"):
            pair = self.doc["comparison"][key]
            self.assertEqual(
                sum(pair[k] for k in ("gained", "lost", "both", "neither")), 12
            )
            self.assertEqual(pair["both"] + pair["gained"], new[key]["hits"])
            self.assertEqual(pair["both"] + pair["lost"], old[key]["hits"])
            for k in ("checks", "first_hit", "hits", "timely_receipts"):
                self.assertEqual(pair["before_" + k], old[key][k])
                self.assertEqual(pair["after_" + k], new[key][k])
        for key in old.keys() - {"rate", "text"}:
            self.assertEqual(old[key], new[key], key)

    def test_one_cart_attempt_moves_to_the_fee_waiver(self):
        for run in lab.RUNS:
            old = lab.parse(lab.measured(run).read_bytes())
            fresh = lab.parse(lab.measured(run, packing=True).read_bytes())
            for name in ("fee", "mixed"):
                for key in ("rate", "text"):
                    first, second = (phase(fresh, name, i) for i in (1, 2))
                    self.assertIn(key, phase(old, name, 1)["carts"])
                    self.assertNotIn(key, phase(old, name, 2)["carts"])
                    self.assertEqual(first["seen"][key]["packing"], 2200)
                    self.assertNotIn(key, first["carts"])
                    self.assertEqual(second["seen"][key]["packing"], 0)
                    self.assertEqual(second["carts"][key]["total"], 100000)

    def test_reject_stale_or_undisclosed_packing_values(self):
        for edit in (
            lambda d: d.update(packing=1),
            lambda d: d.pop("packing"),
            lambda d: d.update(plan_sha256=lab.report()["plan_sha256"]),
            lambda d: phase(d, "fee", 0)["seen"]["rate"].pop("packing"),
            lambda d: phase(d, "fee", 2)["seen"]["text"].update(packing=2200),
            lambda d: phase(d, "fee", 1)["seen"]["rate"].update(packing=0),
            lambda d: phase(d, "late", 0)["seen"]["rate"].update(packing=False),
            lambda d: phase(d, "late", 1)["seen"]["terms"].update(packing=0),
            lambda d: phase(d, "mixed", 1)["carts"].update(
                rate=phase(d, "mixed", 1)["probe"]
            ),
            lambda d: phase(d, "mixed", 2)["state"]["rate"].update(spent=0),
        ):
            with self.subTest(edit=edit), self.assertRaises(ValueError):
                data = deepcopy(self.raw)
                edit(data)
                lab.audit("first", data, packing=True)
        with self.assertRaises(ValueError):
            lab.audit("first", self.raw)
        with self.assertRaises(ValueError):
            lab.audit(
                "first", lab.parse(lab.measured("first").read_bytes()), packing=True
            )


class LiveTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = lab.parse(lab.measured("first").read_bytes())
        cls.doc = lab.report()

    def test_recordings_and_denominators(self):
        self.assertEqual(lab.parse(lab.OUT.read_bytes()), self.doc)
        for run, report in self.doc["runs"].items():
            raw = lab.parse(lab.measured(run).read_bytes())
            rows = [row for case in raw["cases"] for row in case["phases"]]
            costs = report["accounting"]
            self.assertEqual(costs["all_carts"], raw["cartCount"])
            self.assertEqual(costs["probes"], 27)
            self.assertEqual(costs["agent_carts"], sum(len(r["carts"]) for r in rows))
            self.assertEqual(costs["restarts"], 9)
            self.assertEqual(costs["orders"], 0)
            self.assertEqual(report["totals"].keys(), set(lab.METHODS))
            for key, score in report["totals"].items():
                self.assertEqual(score["eligible"], 6)
                self.assertEqual(score["with_registration"], score["checks"] + 6)
                post = [r for case in raw["cases"][:6] for r in case["phases"][1:]]
                self.assertEqual(score["checks"], sum(key in r["carts"] for r in post))
                self.assertEqual(
                    score["hits"],
                    sum(key in r["rows"] and r["ack"] < 3000000 for r in post),
                )
                self.assertEqual(
                    score["attempts"], score["timely_receipts"] + score["late_receipts"]
                )
                self.assertEqual(
                    score["timely_receipts"], score["insertions"] + score["suppressed"]
                )
                self.assertEqual(
                    score["insertions"], score["hits"] + score["late_screens"]
                )
            for pair, counts in report["paired"].items():
                a, b = pair.split("_vs_")
                self.assertEqual(sum(counts.values()), 6)
                self.assertEqual(
                    counts["both"] + counts["gained"], report["totals"][a]["hits"]
                )
                self.assertEqual(
                    counts["both"] + counts["lost"], report["totals"][b]["hits"]
                )

    def test_scoped_labels_fees_and_first_opportunity(self):
        for run in lab.RUNS:
            raw = lab.parse(lab.measured(run).read_bytes())
            for case in ("fee", "mixed"):
                last = phase(raw, case, 2)
                before = phase(raw, case, 1)
                self.assertEqual(before["probe"]["unit"], last["probe"]["unit"])
                self.assertEqual(before["version"], last["version"])
                self.assertNotEqual(before["allVersion"], last["allVersion"])
                self.assertNotIn("shipping", last["carts"])
                self.assertEqual(last["carts"]["terms"]["total"], 100000)
            self.assertNotIn("lag", phase(raw, "early", 1)["carts"])
            self.assertIn("lag", phase(raw, "early", 2)["carts"])
            for m in lab.METHODS:
                if m in phase(raw, "early", 1)["rows"]:
                    self.assertNotIn(m, phase(raw, "early", 2)["requested"])

    def test_expiry_and_revocation_have_no_insertion(self):
        for run in lab.RUNS:
            raw = lab.parse(lab.measured(run).read_bytes())
            expired = phase(raw, "expiry", 2)
            self.assertTrue(expired["messages"])
            self.assertGreaterEqual(expired["received"], lab.END)
            self.assertFalse(expired["rows"])
            for field in ("requested", "seen", "carts", "messages", "rows"):
                self.assertFalse(phase(raw, "revoke", 2)[field])
            for step in (1, 2):
                self.assertFalse(phase(raw, "never", step)["messages"])

    def test_corrupt_ledger_or_reused_cart(self):
        for edit in (
            lambda d: d.update(cartCount=d["cartCount"] - 1),
            lambda d: d.update(plan_sha256="c" * 64),
            lambda d: d.update(orders=False),
            lambda d: d.update(browser=""),
            lambda d: d.update(limit=100001),
            lambda d: d["cases"].pop(),
            lambda d: d["cases"][0].update(restart=False),
            lambda d: d["cases"][1].update(staleRejected=False),
            lambda d: d["cases"][1]["phases"].pop(),
            lambda d: phase(d, "early", 1)["order"].reverse(),
            lambda d: phase(d, "late", 0).update(first=True),
            lambda d: phase(d, "late", 1).update(first=1),
            lambda d: phase(d, "late", 0)["carts"].pop("native"),
            lambda d: phase(d, "late", 1)["probe"].update(total=100000),
            lambda d: phase(d, "late", 1)["hashes"].update(plain="a" * 64),
            lambda d: phase(d, "late", 2)["hashes"].update(
                terms=phase(d, "late", 2)["hashes"]["lag"]
            ),
            lambda d: phase(d, "fee", 2).update(
                allVersion=phase(d, "fee", 1)["allVersion"]
            ),
            lambda d: phase(d, "mixed", 2)["carts"]["terms"].update(fee=2200),
            lambda d: phase(d, "late", 1)["state"]["unit"].update(failed=None),
            lambda d: phase(d, "fee", 2)["state"]["plain"].update(spent=False),
            lambda d: phase(d, "fee", 2)["seen"]["lag"].update(
                label=phase(d, "fee", 2)["allVersion"]
            ),
            lambda d: phase(d, "early", 2)["requested"].update(terms=1),
            lambda d: phase(d, "revoke", 2).update(revoked=False),
            lambda d: phase(d, "revoke", 2)["state"]["shipping"].update(revoked=False),
            lambda d: phase(d, "revoke", 2)["messages"].update(
                terms={"sku": lab.SKU, "total": 100000}
            ),
        ):
            with self.subTest(edit=edit), self.assertRaises(ValueError):
                data = deepcopy(self.raw)
                edit(data)
                lab.audit("first", data)

    def test_impossible_timestamps_unverified_screen_and_receipt(self):
        for edit in (
            lambda r: r.update(sent=False),
            lambda r: r.update(cartAt=-1),
            lambda r: r.update(cartDone=r["sent"] + 1),
            lambda r: r.update(received=r["sent"] - 1),
            lambda r: r.update(ack=r["received"] - 1),
            lambda r: r.update(accepted=False),
            lambda r: r["requested"].update(rate=r["cartAt"] + 1),
            lambda r: r["messages"].pop("rate"),
            lambda r: r["messages"]["rate"].update(total=99999),
            lambda r: r["rows"].pop("retry"),
            lambda r: r["rows"]["terms"].update(text="LEAD-A 100000"),
            lambda r: r["rows"]["terms"].update(visible=1),
        ):
            with self.subTest(edit=edit), self.assertRaises(ValueError):
                data = deepcopy(self.raw)
                edit(phase(data, "late", 2))
                lab.audit("first", data)

    def test_timely_receipt_but_late_screen_is_terminal(self):
        late = deepcopy(self.raw)
        phase(late, "early", 1)["ack"] = lab.END
        scores, _ = lab.audit("first", late)
        status = scores["early"]["terms"]
        self.assertEqual(status["timely_receipts"], 1)
        self.assertEqual(status["hits"], 0)
        self.assertEqual(status["late_screens"], 1)
        self.assertEqual(status["reads"], 1)

    def test_held_until_cutoff(self):
        data = deepcopy(self.raw)
        expired = phase(data, "expiry", 2)
        expired.update(received=lab.END, ack=lab.END)
        scores, _ = lab.audit("first", data)
        self.assertEqual(scores["expiry"]["terms"]["late_receipts"], 1)
        expired.update(received=lab.END - 1, accepted=True)
        with self.assertRaises(ValueError):
            lab.audit("first", data)

    def test_expiry_between_insertion_attempts_allows_only_a_prefix(self):
        data = deepcopy(self.raw)
        last = phase(data, "late", 2)
        sequence = [k for k in last["order"] if k in last["messages"]]
        self.assertGreater(len(sequence), 1)
        last["ack"] = lab.END
        first, *rest = sequence
        last["rows"] = {first: last["rows"][first]}
        for m in rest:
            last["state"][m]["done"] = False
        scores, _ = lab.audit("first", data)
        self.assertEqual(scores["late"][first]["late_screens"], 1)
        self.assertEqual(scores["late"][rest[0]]["suppressed"], 1)
        last["rows"][rest[0]] = last["rows"].pop(first)
        last["state"][rest[0]]["done"] = True
        last["state"][first]["done"] = False
        with self.assertRaises(ValueError):
            lab.audit("first", data)

    def test_expiry_before_submission(self):
        data = deepcopy(self.raw)
        last = phase(data, "late", 2)
        for key in last["messages"]:
            last["state"][key]["done"] = False
        last.update(
            sent=lab.END,
            received=lab.END,
            accepted=False,
            ack=lab.END,
            messages={},
            rows={},
        )
        scores, _ = lab.audit("first", data)
        self.assertEqual(scores["late"]["terms"]["withheld"], 1)
        self.assertEqual(scores["late"]["terms"]["attempts"], 0)
        last["sent"] -= 1
        with self.assertRaises(ValueError):
            lab.audit("first", data)

    def test_duplicate_fields_or_non_json_numbers(self):
        for raw in ('{"ok":1,"ok":1}', '{"order":NaN}', "[Infinity]"):
            with self.assertRaises(ValueError):
                lab.parse(raw)
