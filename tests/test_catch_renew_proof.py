"""Independent fixtures for the two screen studies and the offline record projection."""

import json
from unittest import TestCase

from optional import catch_renew_proof as origin
from optional import catch_renew_proof_probe as proxy


class Evidence(TestCase):
    def test_public_projection_has_both_experiments(self):
        obj = origin.report()
        self.assertEqual(obj, json.loads(origin.OUT.read_bytes()))
        self.assertEqual(origin.PUBLIC.read_text(), origin.records(obj))
        public = json.loads(origin.records(obj).split(" = ", 1)[1].removesuffix(";\n"))
        self.assertEqual(set(public), {"probes", "period", "ttl", "rows"})
        for kind, study in (("rows", obj), ("probes", proxy.report())):
            self.assertEqual(len(public[kind]), 16)
            for row, source in zip(public[kind], study["rows"], strict=True):
                for name in ("run", "case", "change"):
                    self.assertEqual(row[name], source[name])
                self.assertEqual(row["lanes"].keys(), source["lanes"].keys())
                for name, details in row["lanes"].items():
                    self.assertEqual(details["blank"], source["lanes"][name]["blank"])

    def test_publisher_age_limits_replay_but_loses_good_prices(self):
        result = origin.report()
        for k in ("json", "html"):
            s = result["summary"][k]
            self.assertEqual(s["retained"], 6)
            self.assertEqual(s["blank_before_change"], 0)
            self.assertLess(s["max_blank_ms"], origin.live.TTL)
        self.assertEqual(result["summary"]["direct"]["retained"], 8)
        for row in result["rows"]:
            lanes = row["lanes"]
            if row["case"] == "held":
                self.assertTrue(lanes["arrival"]["valid"])
                self.assertFalse(lanes["json"]["valid"])
            if row["case"] == "queue":
                self.assertGreater(
                    lanes["advancing"]["blank"] - lanes["json"]["blank"], 700
                )
        restamped = result["simulations"][-1]
        self.assertTrue(restamped["restamped"])
        self.assertGreater(restamped["worst_late_ms"], 2000)

    def test_reject_changed_saved_price_clock_body_and_ticket(self):
        for edit in ("price", "stamp", "event", "ticket", "pixels", "audit"):
            d = origin.raw("first")
            row = d["rows"][0]
            log = row["logs"]["json"]
            if edit == "price":
                row["saves"][1][1]["items"][0][3] = 95000
            elif edit == "stamp":
                row["checks"][0][0] -= 1000
            elif edit == "event":
                log["events"][20][2] = log["events"][0][2]
            elif edit == "ticket":
                log["closed"][2] += 1
            elif edit == "audit":
                d["audit"].pop()
            else:
                row["frames"][-1][2] = "AAAAAA"
            with self.assertRaises(ValueError):
                origin.audit("first", d)

    def test_preserve_healthy_at_a_cost(self):
        obj = proxy.report()
        self.assertEqual(obj, json.loads(proxy.OUT.read_bytes()))
        s = obj["summary"]
        self.assertEqual([s[k]["retained"] for k in proxy.METHODS], [6, 6, 8, 8])
        self.assertEqual(s["probe"]["http_count"], 37)
        self.assertEqual(s["poll"]["http_count"], 198)
        self.assertGreater(s["probe"]["max_blank_ms"], s["poll"]["max_blank_ms"])
        self.assertLess(s["probe"]["median_blank_ms"], s["poll"]["median_blank_ms"])
        self.assertEqual(s["probe"]["attempts"] - s["probe"]["http_count"], 2)
        self.assertEqual(
            s["probe"]["total_bytes"],
            s["probe"]["sse_bytes"] + s["probe"]["http_bytes"],
        )

    def test_selective_reads_bound_to_attempts_and_target(self):
        for edit in ("instant", "match", "price", "receipt", "skip"):
            d = proxy.raw("first")
            row = next(r for r in d["rows"] if r["case"] == "held")
            log = row["logs"]["probe"]
            first = log["attempts"][0]
            if edit == "instant":
                first[0] = log["shown"][0]
            elif edit == "match":
                first[1] += 1
            elif edit == "price":
                log["reads"][2][3]["items"][0][4] += 1
            elif edit == "receipt":
                first[2] = first[0] - 1
            else:
                log["attempts"].pop()
            with self.assertRaises(ValueError):
                origin.audit("first", d, proxy.METHODS, proxy.observation)
