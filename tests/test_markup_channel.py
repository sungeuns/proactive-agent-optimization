"""Check the acquisition denominators and replay the matched browser trials."""

import unittest
from copy import deepcopy

from optional import markup_channel as lab


def phase(data, name, step):
    return next(c for c in data["cases"] if c["name"] == name)["phases"][step]


class ChannelTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = lab.parse(lab.measured("first").read_bytes())
        cls.doc = lab.report()

    def test_fixed_reads_and_equal_check_budgets(self):
        lab.exact(lab.parse(lab.OUT.read_bytes()), self.doc)
        for run, report in self.doc["runs"].items():
            raw = lab.parse(lab.measured(run).read_bytes())
            phases = [r for c in raw["cases"] for r in c["phases"]]
            costs = report["accounting"]
            self.assertEqual(costs["probes"], 36)
            self.assertEqual(costs["restarts"], 12)
            self.assertEqual(costs["orders"], 0)
            self.assertEqual(costs["agent_carts"], sum(len(r["carts"]) for r in phases))
            self.assertEqual(costs["all_carts"], raw["cartCount"])
            self.assertEqual(costs["page_reads"], 35 * 12)
            self.assertEqual(costs["openclaw_gets"], 35 * 6)
            self.assertEqual(costs["openclaw_gets"], raw["openclaw"]["gets"])
            post = [r for c in raw["cases"][:8] for r in c["phases"][1:]]
            self.assertEqual(report["totals"].keys(), set(lab.METHODS))
            for m, score in report["totals"].items():
                self.assertEqual(score["watches"], 8)
                self.assertEqual(score["eligible"], 8)
                self.assertEqual(score["reads"], 16)
                self.assertEqual(score["checks"], sum(m in r["carts"] for r in post))
                self.assertEqual(score["with_registration"], 8 + score["checks"])
                self.assertEqual(
                    score["hits"],
                    sum(m in r["rows"] and r["ack"] < lab.END for r in post),
                )
                self.assertEqual(score["hits"], score["first_hit"])
                self.assertEqual(
                    score["attempts"], score["timely_receipts"] + score["late_receipts"]
                )
                self.assertEqual(
                    score["timely_receipts"], score["insertions"] + score["suppressed"]
                )
                self.assertEqual(
                    score["insertions"], score["hits"] + score["late_screens"]
                )
                for case in raw["cases"]:
                    self.assertLessEqual(
                        sum(m in r["carts"] for r in case["phases"][1:]), 1
                    )
            for key, pair in report["paired"].items():
                new, old = key.split("_vs_")
                self.assertEqual(sum(pair.values()), 8)
                self.assertEqual(
                    pair["both"] + pair["gained"], report["totals"][new]["hits"]
                )
                self.assertEqual(
                    pair["both"] + pair["lost"], report["totals"][old]["hits"]
                )

    def test_triplet_hashes_and_quote_counts_exclude_controls_and_registration(self):
        for run, report in self.doc["runs"].items():
            raw = lab.parse(lab.measured(run).read_bytes())
            for layout in lab.LAYOUTS:
                post = [
                    phase(raw, layout + suffix, step)
                    for suffix in ("-late", "-brief")
                    for step in (1, 2)
                ]
                for mode in lab.MODES:
                    stats = report["extraction"][layout][mode]
                    ids = [mode + v for v in "ABC"]
                    streams = [r["extract"][m] for r in post for m in ids]
                    self.assertEqual(stats["triplets"], 4)
                    self.assertEqual(
                        stats["same_abc"],
                        sum(
                            len({r["extract"][m]["sha256"] for m in ids}) == 1
                            for r in post
                        ),
                    )
                    self.assertEqual(
                        stats["truncated"], sum(x["truncated"] for x in streams)
                    )
                    self.assertEqual(
                        stats["quotes_present"], sum(x["quotes"] > 0 for x in streams)
                    )
                    self.assertEqual(
                        stats["lines"],
                        sum(
                            r["seen"][m]["source"] == "line" for r in post for m in ids
                        ),
                    )
                    self.assertLessEqual(stats["lines"], stats["quotes_present"])

    def test_class_rename_conflict_and_terminal_reads(self):
        for run in lab.RUNS:
            raw = lab.parse(lab.measured(run).read_bytes())
            after = phase(raw, "renamed-brief", 2)
            self.assertEqual(set(after["requested"]), set(lab.METHODS))
            self.assertFalse(after["carts"])
            self.assertFalse(after["messages"])
            high = phase(raw, "renamed-late", 1)
            low = phase(raw, "renamed-late", 2)
            self.assertIn("cssA", high["carts"])
            self.assertNotIn("cssA", low["carts"])
            self.assertEqual(low["seen"]["cssC"]["source"], "ld")
            self.assertIn("cssC", low["carts"])
            stale = phase(raw, "stale", 2)
            self.assertEqual(stale["seen"]["cssC"]["shipping"], 4000)
            self.assertNotIn("cssC", stale["carts"])
            self.assertEqual(
                stale["seen"]["lineC"],
                {"unit": None, "shipping": None, "source": "conflict"},
            )
            self.assertEqual(stale["carts"]["lineC"]["total"], 100000)
            for key in ("requested", "extract", "seen", "carts", "messages", "rows"):
                self.assertFalse(phase(raw, "revoke", 2)[key])
            expired = phase(raw, "expiry", 2)
            self.assertGreaterEqual(expired["received"], lab.END)
            self.assertFalse(expired["rows"])

    def reject(self, *edits):
        for i, edit in enumerate(edits):
            with self.subTest(index=i):
                data = deepcopy(self.raw)
                edit(data)
                with self.assertRaises(ValueError):
                    lab.audit("first", data)

    def test_publication_and_extraction_tampering(self):
        def first(d):
            return phase(d, "normal-late", 0)

        def output(d):
            return first(d)["extract"]["textC"]

        self.reject(
            lambda d: d["openclaw"].update(gets=209),
            lambda d: d["openclaw"].update(version="other"),
            lambda d: first(d).update(sameText=1),
            lambda d: first(d).update(paired=False),
            lambda d: first(d)["hashes"].update(B=first(d)["hashes"]["A"]),
            lambda d: first(d)["bytes"].update(C=first(d)["bytes"]["B"]),
            lambda d: first(d)["seen"]["cssC"].update(source="ld"),
            lambda d: first(d)["extract"].pop("markdownA"),
            lambda d: first(d)["extract"].update(cssA=output(d)),
            lambda d: output(d).update(sha256="incomplete"),
            lambda d: output(d).update(bytes=-1),
            lambda d: output(d).update(truncated=0),
            lambda d: output(d).update(gets=True),
            lambda d: output(d).update(ld=1),
            lambda d: output(d).update(quotes=-1),
            lambda d: output(d).update(quotes=10**6),
            lambda d: output(d).update(extractor="raw"),
            lambda d: output(d).update(quotes=0),
            lambda d: output(d).update(bytes=output(d)["bytes"] + 1),
            lambda d: output(d).update(ld=True),
            lambda d: first(d)["seen"]["textC"].update(
                source="unknown", unit=None, shipping=None
            ),
            lambda d: first(d)["seen"]["textC"].update(source="ld"),
            lambda d: first(d)["seen"]["markdownB"].update(shipping=2500),
            lambda d: phase(d, "stale", 2)["seen"]["lineC"].update(source="unknown"),
            lambda d: phase(d, "stale", 2)["seen"]["cssC"].update(shipping=2500),
        )

    def test_incomplete_ledger_or_impossible_action(self):
        def low(d):
            return phase(d, "normal-late", 2)

        self.reject(
            lambda d: d.update(run="repeat"),
            lambda d: d.update(plan_sha256="0" * 64),
            lambda d: d.update(orders=False),
            lambda d: d.update(cartCount=d["cartCount"] + 1),
            lambda d: d["cases"].pop(),
            lambda d: d["cases"][0].update(restart=False),
            lambda d: d["cases"][0].update(staleRejected=False),
            lambda d: d["cases"][1]["phases"].pop(),
            lambda d: phase(d, "revoke", 2)["requested"].update(cssA=0),
            lambda d: phase(d, "normal-brief", 2)["seen"].pop("lineB"),
            lambda d: low(d)["order"].reverse(),
            lambda d: low(d).update(first=1),
            lambda d: low(d)["probe"].update(total=99999),
            lambda d: low(d)["requested"].update(lineA=low(d)["cartAt"] + 1),
            lambda d: low(d).update(sent=low(d)["cartDone"] - 1),
            lambda d: low(d)["carts"]["lineC"].update(fee=False),
            lambda d: low(d)["state"]["lineC"].update(spent=True),
            lambda d: low(d)["messages"]["lineC"].update(total=97500),
            lambda d: low(d)["rows"]["lineC"].update(visible=1),
            lambda d: low(d)["rows"]["lineC"].update(text="LEAD-A 100000"),
            lambda d: phase(d, "renamed-late", 2)["carts"].update(cssA=low(d)["probe"]),
        )

    def test_exclusive_screen_deadline(self):
        data = deepcopy(self.raw)
        phase(data, "normal-brief", 1)["ack"] = lab.END
        trials, _, _ = lab.audit("first", data)
        score = trials["normal-brief"]["lineA"]
        self.assertEqual(score["timely_receipts"], 1)
        self.assertEqual(score["late_screens"], 1)
        self.assertEqual(score["hits"], 0)
        self.assertEqual(score["reads"], 2)
        self.assertEqual(score["checks"], 1)
