"""Cross-check the paired alerts, reader traffic and controls against the store logs."""

import unittest
from collections import Counter
from copy import deepcopy
from hashlib import sha256

from optional import markup_theme as lab


def phase(data, name, step=2):
    return next(c for c in data["cases"] if c["name"] == name)["phases"][step]


def hit(case, method):
    return any(
        method in row["rows"] and row["ack"] < lab.END for row in case["phases"][1:]
    )


class ThemeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = lab.report()
        cls.stores = {}
        for theme in lab.THEMES:
            cls.stores[theme] = [
                lab.parse(lab.measured(theme, run).read_bytes()) for run in lab.RUNS
            ]

    def test_account_for_every_read_and_cart(self):
        lab.exact(lab.parse(lab.OUT.read_bytes()), self.doc)
        pooled = self.doc["pooled"]
        total = Counter()
        for theme, stores in self.stores.items():
            report = self.doc["themes"][theme]
            for run, data in zip(lab.RUNS, stores, strict=True):
                raw = lab.measured(theme, run).read_bytes()
                self.assertEqual(
                    self.doc["measured_sha256"][theme][run], sha256(raw).hexdigest()
                )
                self.assertEqual(data["openclaw"]["gets"], 104)
                self.assertEqual(data["hermes"]["gets"], 104)
                self.assertEqual(data["orders"], 0)
            phases = [p for d in stores for c in d["cases"] for p in c["phases"]]
            accounting = report["accounting"]
            self.assertEqual(accounting["restarts"], 18)
            self.assertEqual(accounting["probes"], len(phases))
            self.assertEqual(
                accounting["all_carts"], sum(d["cartCount"] for d in stores)
            )
            self.assertEqual(
                accounting["agent_carts"], sum(len(p["carts"]) for p in phases)
            )
            self.assertEqual(accounting["openclaw_gets"], 208)
            self.assertEqual(accounting["hermes_gets"], 208)
            self.assertEqual(
                accounting["page_reads"], sum(len(p["requested"]) for p in phases)
            )
            total.update(accounting)
            for m in lab.METHODS:
                records = [
                    c for d in stores for c in d["cases"] if c["name"] in lab.PRIMARY
                ]
                for scope, steps in (
                    ("registration", [0]),
                    ("extraction", [1, 2]),
                    ("combined", [0, 1, 2]),
                ):
                    stats = report[scope][m]
                    rows = [c["phases"][i] for c in records for i in steps]
                    self.assertEqual(stats["reads"], len(rows))
                    self.assertEqual(
                        stats["html_bytes"], sum(p["bytes"][m[-1]] for p in rows)
                    )
                    self.assertEqual(
                        stats["extracted_bytes"],
                        sum(p["extract"][m]["bytes"] for p in rows),
                    )
                    self.assertEqual(
                        stats["lines"],
                        sum(p["seen"][m]["source"] == "line" for p in rows),
                    )
                self.assertEqual(
                    report["totals"][m]["with_registration"],
                    sum(m in p["carts"] for c in records for p in c["phases"]),
                )
        self.assertEqual(total, pooled["accounting"])

    def test_visible_text_and_one_cart_mechanism(self):
        for theme, stores in self.stores.items():
            report = self.doc["themes"][theme]
            cases = [case for data in stores for case in data["cases"]]
            active = [
                [p["extract"]["hermes" + v] for v in "ABF"]
                for c in cases
                for p in c["phases"]
                if not p["revoked"]
            ]
            complete = [
                group for group in active if all(not v["truncated"] for v in group)
            ]
            self.assertEqual(
                report["inner_text"],
                {
                    "active": len(active),
                    "complete": len(complete),
                    "identical": sum(
                        len({r["sha256"] for r in group}) == 1 for group in complete
                    ),
                },
            )
            for mode in lab.MODES:
                changes = report["mechanism"][mode]
                for direction, new, old in [("gained", "F", "B"), ("lost", "B", "F")]:
                    winner, missed = mode + new, mode + old
                    events = [
                        case
                        for case in cases
                        if case["name"] in lab.PRIMARY
                        and hit(case, winner)
                        and not hit(case, missed)
                    ]
                    early = supported = 0
                    for case in events:
                        _, first, second = case["phases"]
                        early += first["probe"]["total"] <= lab.LIMIT
                        supported += (
                            first["probe"]["total"] == 101500
                            and first["seen"][missed]["source"]
                            in ("unknown", "conflict")
                            and first["state"][missed]["spent"] == 1
                            and first["seen"][winner]
                            == {"source": "line", "unit": 97500, "shipping": 4000}
                            and first["state"][winner]["spent"] == 0
                            and winner in second["carts"]
                            and missed not in second["carts"]
                        )
                    self.assertEqual(changes["early"][direction], early)
                    self.assertEqual(changes["late"][direction], len(events) - early)
                    self.assertEqual(
                        changes[direction],
                        {"supported": supported, "violations": len(events) - supported},
                    )
        # Observations in the archived run, not prerequisites for new audits.
        measured = self.doc["pooled"]["mechanism"]["markdown"]
        self.assertGreater(measured["gained"]["supported"], 0)
        self.assertEqual(measured["early"]["gained"], 0)
        self.assertEqual(measured["gained"]["violations"], 0)

    def test_mechanism_counts_reverse_and_unexplained_events(self):
        # Exercise the other direction without relying on any real F losses.
        b, f = "markdownB", "markdownF"
        cases = {n: {b: {"hits": 0}, f: {"hits": 0}} for n in lab.PRIMARY}
        cases["long-sale"][b]["hits"] = 1
        cases["brief-sale"][b]["hits"] = 1
        cases["long-postage"][f]["hits"] = 1
        first = {b: {"checked": False}, f: {"checked": True}}
        second = {b: {"checked": True}, f: {"checked": False}}
        seen = {
            b: {"source": "line", "unit": 97500, "shipping": 4000},
            f: {"source": "unknown", "unit": None, "shipping": None},
        }
        rows = {n: [None, (first, seen), (second, {})] for n in lab.PRIMARY}
        changes = lab.mechanism([(cases, {}, rows)], "markdown")
        self.assertEqual(changes["early"], {"gained": 0, "lost": 1})
        self.assertEqual(changes["late"], {"gained": 1, "lost": 1})
        self.assertEqual(changes["lost"], {"supported": 1, "violations": 1})
        self.assertEqual(changes["gained"], {"supported": 0, "violations": 1})

    def test_watch_pairs_and_matched_trigger_denominators(self):
        pooled = self.doc["pooled"]
        all_cases = [
            {c["name"]: c for c in data["cases"]}
            for runs in self.stores.values()
            for data in runs
        ]
        for key, pairs in pooled["paired"].items():
            new, old = key.split("_vs_")
            expected = Counter()
            for store in all_cases:
                for name in lab.PRIMARY:
                    case = store[name]
                    outcomes = hit(case, new), hit(case, old)
                    expected[
                        {
                            (True, True): "both",
                            (False, False): "neither",
                            (True, False): "gained",
                            (False, True): "lost",
                        }[outcomes]
                    ] += 1
            self.assertEqual(expected, pairs)
            self.assertEqual(sum(pairs.values()), 40)
        for m, scores in pooled["totals"].items():
            self.assertEqual(scores["watches"], 40)
            self.assertEqual(scores["eligible"], 40)
            self.assertEqual(scores["first_hit"], scores["hits"])
            self.assertEqual(
                scores["hits"],
                sum(hit(store[n], m) for store in all_cases for n in lab.PRIMARY),
            )
            for trigger, count in (("sale", 24), ("postage", 16)):
                part = pooled["by_change"][trigger]
                self.assertEqual(part["totals"][m]["watches"], count)
                self.assertEqual(
                    part["totals"][m]["hits"],
                    sum(
                        hit(store[n], m)
                        for store in all_cases
                        for n in lab.PRIMARY
                        if n.endswith(trigger)
                    ),
                )
                self.assertTrue(
                    all(sum(v.values()) == count for v in part["paired"].values())
                )
            matched = pooled["matched_change"][m]
            self.assertEqual(sum(matched.values()), 16)
            for change in ("sale", "postage"):
                self.assertEqual(
                    matched["both"] + matched[change + "_only"],
                    sum(
                        hit(store[when + "-" + change], m)
                        for store in all_cases
                        for when in ("long", "brief")
                    ),
                )
            self.assertEqual(
                matched["both"],
                sum(
                    hit(store[when + "-sale"], m) and hit(store[when + "-postage"], m)
                    for store in all_cases
                    for when in ("long", "brief")
                ),
            )

    def test_equal_total_distinct_causes_and_controls(self):
        for stores in self.stores.values():
            for data in stores:
                sale = phase(data, "long-sale")
                postage = phase(data, "long-postage")
                self.assertEqual(sale["probe"]["total"], postage["probe"]["total"])
                self.assertEqual(sale["probe"]["unit"], 96000)
                self.assertEqual(postage["probe"]["unit"], 97500)
                self.assertNotEqual(sale["hashes"]["D"], postage["hashes"]["D"])
                for mode in lab.MODES:
                    method = mode + "D"
                    self.assertEqual(
                        phase(data, "stale")["seen"][method]["shipping"], 4000
                    )
                    self.assertNotIn(method, phase(data, "stale")["carts"])
                self.assertFalse(phase(data, "revoke")["requested"])
                self.assertFalse(phase(data, "expiry")["rows"])
                self.assertFalse(phase(data, "never")["messages"])

    def test_refuse_wrong_reader_theme_and_forged_events(self):
        theme = lab.THEMES[0]

        def sale(d):
            return phase(d, "long-sale")

        def extract(d):
            return sale(d)["extract"]["hermesB"]

        for i, change in enumerate(
            (
                lambda d: d.update(theme=lab.THEMES[1]),
                lambda d: d.update(plan_sha256="0" * 64),
                lambda d: d["openclaw"].update(gets=208),
                lambda d: d["hermes"].update(gets=103),
                lambda d: d["hermes"].update(version="0" * 40),
                lambda d: d["cases"][0].update(restart=False),
                lambda d: sale(d)["probe"].update(unit=97500, shipping=2500),
                lambda d: sale(d).update(carts=None),
                lambda d: sale(d)["bytes"].update(F=sale(d)["bytes"]["B"]),
                lambda d: sale(d)["hashes"].update(
                    D=phase(d, "long-postage")["hashes"]["D"]
                ),
                lambda d: sale(d)["hashes"].update(F=sale(d)["hashes"]["A"]),
                lambda d: sale(d).update(sameText=1),
                lambda d: extract(d).update(gets=True),
                lambda d: extract(d).update(extractor="readability"),
                lambda d: extract(d).update(truncated=True, bytes=1),
                lambda d: sale(d)["extract"]["markdownA"].update(
                    extractor="browser_exec"
                ),
                lambda d: sale(d)["extract"]["markdownD"].update(sha256="7" * 64),
                lambda d: sale(d)["extract"]["hermesD"].update(sha256="a" * 64),
                lambda d: sale(d)["order"].reverse(),
                lambda d: sale(d)["seen"]["hermesD"].update(unit=97500, shipping=2500),
                lambda d: phase(d, "stale")["seen"]["markdownD"].update(shipping=2500),
                lambda d: phase(d, "revoke")["requested"].update(markdownD=0),
                lambda d: phase(d, "expiry").update(received=lab.END - 1),
                lambda d: phase(d, "never")["messages"].update(
                    hermesB={"sku": "LEAD-B", "total": 100000}
                ),
                lambda d: phase(d, "brief-sale", 1)["state"]["hermesD"].update(
                    spent=True
                ),
            )
        ):
            with self.subTest(i=i):
                forged = deepcopy(self.stores[theme][0])
                change(forged)
                with self.assertRaises(ValueError):
                    lab.audit(theme, "first", forged)
