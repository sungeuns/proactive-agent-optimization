"""Independent checks on conditional Woo quote decisions, request costs and source reads."""

import json
import unittest
from collections import Counter
from copy import deepcopy
from hashlib import sha256

from optional import markup_origin as lab


def phases(data, name):
    return next(case["phases"] for case in data["cases"] if case["name"] == name)


def displayed(rows, method):
    for p in rows[1:]:
        if method not in p["rows"]:
            continue
        amount = p["probe"]["total"]
        if (
            amount <= 100000
            and not p["revoked"]
            and p["accepted"]
            and p["received"] < 3_000_000
            and p["ack"] < 3_000_000
            and p["carts"][method] == p["probe"]
            and p["messages"][method] == {"sku": "LEAD-B", "total": amount}
            and p["rows"][method] == {"text": f"LEAD-B {amount}", "visible": True}
        ):
            return True
    return False


class OriginProtocol(unittest.TestCase):
    def test_quoted_values_are_independent_of_cache_age(self):
        self.assertEqual(
            lab.notice("postage", 24, "copy")[1],
            b'{"sku":"LEAD-B","unit":97500,"shipping":4000}',
        )
        self.assertEqual(
            lab.notice("postage", 24, "source")[1],
            b'{"sku":"LEAD-B","unit":97500,"shipping":2500}',
        )
        self.assertEqual(
            lab.notice("just", 2, "fresh")[1],
            b'{"sku":"LEAD-B","unit":97500,"shipping":4000,"asOf":61}',
        )
        self.assertEqual(lab.notice("missing", 2, "direct"), (None, b"missing"))
        self.assertEqual(
            lab.notice("proxy", 2, "source"), lab.notice("proxy", 1, "source")
        )

    def test_prefixes_charge_304_request_and_registration(self):
        # The response alone looks 10x smaller throughout. The request cost
        # pushes the first crossing to visit two, then changes the final result.
        def step(n):
            return {
                "requests": {
                    m: [{"wire": 90, "sentBytes": 10}]
                    if m in ("full", "tag")
                    else [{"wire": 4, "sentBytes": n}]
                    for m in lab.METHODS
                }
            }

        result = lab.prefixes(
            {"cases": [{"name": "stable", "phases": [step(9), step(3), step(7)]}]}
        )
        self.assertEqual(result["cumulative"]["stable"]["source"], [13, 20, 31])
        self.assertEqual(
            result["thresholds"]["stable"]["source_vs_tag"],
            {"first": 2, "final": False},
        )


class OriginTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.runs = [lab.parse(lab.measured(run).read_bytes()) for run in lab.RUNS]
        cls.doc = lab.report()
        cls.pooled = cls.doc["pooled"]

    def test_report_is_deterministic_and_linked_to_exact_inputs(self):
        self.assertEqual(self.doc, lab.parse(lab.OUT.read_bytes()))
        for run, sha in self.doc["measured_sha256"].items():
            self.assertEqual(sha, sha256(lab.measured(run).read_bytes()).hexdigest())

    def test_charge_each_quote_and_get_even_if_unchanged(self):
        rows = [p for d in self.runs for case in d["cases"] for p in case["phases"]]
        logs = [r for p in rows for group in p["requests"].values() for r in group]
        accounting = self.pooled["accounting"]
        self.assertEqual(
            accounting["quote_reads"], sum(len(p["queries"]) for p in rows)
        )
        self.assertEqual(
            accounting["quote_reads"], sum(d["quoteCount"] for d in self.runs)
        )
        self.assertEqual(accounting["probes"], len(rows))
        self.assertEqual(
            accounting["all_carts"], sum(d["cartCount"] for d in self.runs)
        )
        self.assertEqual(accounting["agent_carts"], sum(len(p["carts"]) for p in rows))
        self.assertEqual(accounting["page_reads"], len(logs))
        self.assertEqual(accounting["request_bytes"], sum(r["sentBytes"] for r in logs))
        self.assertEqual(accounting["response_bytes"], sum(r["wire"] for r in logs))
        self.assertEqual(
            accounting["total_bytes"], sum(r["sentBytes"] + r["wire"] for r in logs)
        )
        for d in self.runs:
            for case in d["cases"]:
                for i, p in enumerate(case["phases"]):
                    for method, q in p["queries"].items():
                        self.assertIn(method, ("direct", "source"))
                        self.assertGreater(i, 0)
                        self.assertLessEqual(p["requested"][method], q["start"])
                        self.assertLess(q["start"], q["finish"])
                        self.assertLessEqual(q["finish"], p["cartAt"])
                        for field in ("sku", "unit", "shipping"):
                            self.assertEqual(q[field], p["probe"][field])
                        reply = p["requests"][method][0]
                        body = {k: q[k] for k in ("sku", "unit", "shipping")}
                        raw = json.dumps(body, separators=(",", ":")).encode()
                        self.assertEqual(reply["sha"], sha256(raw).hexdigest())
                        if reply["status"] == 304:
                            self.assertEqual(method, "source")
                            self.assertEqual(reply["zip"], 0)
                            self.assertGreater(reply["sentBytes"], 0)
                            self.assertEqual(reply["condition"], reply["etag"])

    def test_paired_outcomes_and_cost_ranking(self):
        for group, names in (
            (self.pooled, lab.PRIMARY),
            (self.pooled["long"], lab.LONG),
            (self.pooled["short"], lab.SHORT),
        ):
            selected = [phases(d, n) for d in self.runs for n in names]
            for m, score in group["totals"].items():
                visits = [p for rows in selected for p in rows]
                replies = [r for p in visits for r in p["requests"][m]]
                queries = [p["queries"][m] for p in visits if m in p["queries"]]
                self.assertEqual(score["watches"], len(selected))
                self.assertEqual(
                    score["hits"], sum(displayed(rows, m) for rows in selected)
                )
                self.assertEqual(
                    score["checks"],
                    sum(m in p["carts"] for rows in selected for p in rows[1:]),
                )
                self.assertEqual(score["queries"], len(queries))
                self.assertEqual(
                    score["query_us"], sum(q["finish"] - q["start"] for q in queries)
                )
                self.assertEqual(score["gets"], len(replies))
                self.assertEqual(
                    score["total"], sum(r["wire"] + r["sentBytes"] for r in replies)
                )
            for field, key in (("response", "wire"), ("total", "total")):
                self.assertEqual(
                    group["ranking"][field],
                    sorted(lab.METHODS, key=lambda m: group["totals"][m][key]),
                )
            labels = {
                (True, True): "both",
                (True, False): "gained",
                (False, True): "lost",
                (False, False): "neither",
            }
            for label, pair in group["paired"].items():
                a, b = label.split("_vs_")
                self.assertEqual(
                    pair,
                    Counter(
                        labels[displayed(rows, a), displayed(rows, b)]
                        for rows in selected
                    ),
                )
        for m, s in self.pooled["totals"].items():
            for metric in ("sent", "wire", "total", "gets", "queries", "query_us"):
                self.assertEqual(
                    s[metric],
                    sum(
                        self.pooled[part][m][metric]
                        for part in ("registration", "revisits")
                    ),
                )

    def test_first_and_last_tenfold_crossing(self):
        for d in self.runs:
            report = self.doc["runs"][d["run"]]
            for name in lab.LONG:
                values = report["cumulative"][name]
                for m in lab.METHODS:
                    spent = 0
                    rows = phases(d, name)
                    self.assertEqual(len(values[m]), len(rows))
                    for i, p in enumerate(rows):
                        spent += sum(
                            r["wire"] + r["sentBytes"] for r in p["requests"][m]
                        )
                        self.assertEqual(values[m][i], spent)
                for pair, result in report["thresholds"][name].items():
                    m, ref = pair.split("_vs_")
                    reached = [
                        i + 1
                        for i, (x, y) in enumerate(
                            zip(values[m], values[ref], strict=True)
                        )
                        if y >= 10 * x
                    ]
                    self.assertEqual(result["first"], reached[0] if reached else None)
                    self.assertIs(result["final"], 25 in reached)

    def test_proxy_and_source_evidence_distinguish_the_same_miss(self):
        for d in self.runs:
            postage = phases(d, "postage")[-1]
            self.assertEqual(postage["requests"]["copy"][0]["status"], 304)
            self.assertEqual(postage["requests"]["source"][0]["status"], 200)
            self.assertNotIn("copy", postage["carts"])
            self.assertIn("source", postage["carts"])
            early = phases(d, "early")
            self.assertIn("copy", early[1]["carts"])
            self.assertNotIn("source", early[1]["carts"])
            self.assertNotIn("copy", early[-1]["carts"])
            self.assertIn("source", early[-1]["carts"])
            split = phases(d, "split")[-1]
            proxy = phases(d, "proxy")[-1]
            self.assertEqual(split["probe"], proxy["probe"])
            self.assertEqual(set(split["carts"]), {"direct", "source"})
            self.assertEqual(set(proxy["carts"]), {"full", "tag"})
            self.assertFalse(proxy["queries"])
            missing = phases(d, "missing")[-1]
            self.assertFalse(missing["queries"])
            for method in ("source", "copy"):
                self.assertEqual(
                    [r["status"] for r in missing["requests"][method]], [404, 200]
                )
                self.assertIsNone(missing["state"][method]["etag"])
            self.assertFalse(phases(d, "revoke")[-1]["requests"])
            self.assertFalse(phases(d, "expiry")[-1]["rows"])
            self.assertTrue(all(not p["queries"] for p in phases(d, "unsafe")))

    def test_reject_tampered_evidence(self):
        def at(d, name="stable", i=2):
            return phases(d, name)[i]

        def cached(d):
            return at(d)["requests"]["source"][0]

        def query(d):
            return at(d)["queries"]["source"]

        def overlap(d):
            q = at(d)["queries"]["direct"]
            query(d).update(start=q["start"], finish=q["finish"])

        def invent_quote(d):
            row = at(d, "proxy", -1)
            row["queries"]["direct"] = {
                "start": max(row["requested"].values()) + 1,
                "finish": row["cartAt"] - 1,
                **lab.quote("L"),
            }
            d["quoteCount"] += 1

        for i, change in enumerate(
            (
                lambda d: d.update(plan_sha256="0" * 64),
                lambda d: d.update(quoteCount=True),
                lambda d: d.update(quoteCount=d["quoteCount"] + 1),
                lambda d: d["cases"][0].update(restart=False),
                lambda d: at(d)["order"].reverse(),
                lambda d: at(d)["queries"].pop("source"),
                lambda d: query(d).update(sku="OTHER"),
                lambda d: query(d).update(unit=96000),
                lambda d: query(d).update(shipping=2500),
                lambda d: query(d).update(start=True),
                lambda d: query(d).update(finish=at(d)["cartAt"] + 1),
                lambda d: query(d).update(finish=query(d)["start"]),
                overlap,
                invent_quote,
                lambda d: cached(d).update(condition=None),
                lambda d: cached(d).update(etag=None),
                lambda d: cached(d).update(wire=cached(d)["wire"] + 1),
                lambda d: cached(d).update(raw=1),
                lambda d: cached(d).update(sentBytes=True),
                lambda d: cached(d).update(sentBytes=cached(d)["sentBytes"] - 1),
                lambda d: cached(d).update(sha="1" * 64),
                lambda d: at(d, "missing", -1)["requests"]["copy"].pop(),
                lambda d: at(d, "postage", -1)["requests"]["copy"][0].update(
                    status=200
                ),
                lambda d: at(d, "split", -1)["product"].update(sha="1" * 64),
                lambda d: at(d, "just", -1)["seen"]["fresh"].update(unit=96000),
                lambda d: at(d, "early", 1)["state"]["copy"].update(spent=0),
                lambda d: at(d, "early", -1)["carts"].pop("source"),
                lambda d: at(d, "expiry", -1).update(received=2999999),
                lambda d: at(d, "revoke", -1)["requests"].update(direct=[]),
                lambda d: at(d, "unsafe", 0).update(
                    link="notice-0123456789abcdef.json"
                ),
                lambda d: at(d, "brief", 1).update(ack=0),
            )
        ):
            with self.subTest(change=i):
                data = deepcopy(self.runs[0])
                change(data)
                with self.assertRaises(ValueError):
                    lab.audit("first", data)
