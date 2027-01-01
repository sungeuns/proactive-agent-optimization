"""Audit delayed delivery, approval, timing, workload and the seller's feed."""

import json
import unittest
from collections import Counter

from optional.woo import updates_repair as lab
from optional.woo.screen import decode
from pilot.display import grade
from tools.update_pack import files
from tools.updates_report import OUTPUT, generate

KEYS = "abcdefgh"


class Repair(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads(lab.REPORT.read_bytes())
        cls.trials = cls.data["trials"]

    def test_panel_bounds_and_held_cart_truth(self):
        self.assertEqual(self.data["orders"], 0)
        self.assertEqual(self.data["module_sum"], lab.SUM)
        self.assertEqual(len(self.trials), 12)
        for index, t in enumerate(self.trials):
            self.assertEqual((t["case"], t["start"]), lab.CASES[index])
            self.assertEqual(t["order"], KEYS[index % 8 :] + KEYS[: index % 8])
            self.assertLessEqual(t["enrolled"], t["ready"])
            self.assertLess(t["ready"], t["base"])
            self.assertEqual(t["end"], t["base"] + 2600 * (t["start"] + 1))
            self.assertEqual(t["initial"][2:], [140000, 0, 10000])
            self.assertEqual(t["seller"][2:], t["initial"][2:])
            self.assertEqual(len(t["rows"]), 5)
            self.assertEqual(len(t["checks"]), 6)
            self.assertEqual(t["eligible"], t["case"] != "near_miss")
            for i, row in enumerate(t["rows"]):
                due = t["base"] + i * 2600
                self.assertLessEqual(due, row["from"])
                self.assertLessEqual(row["from"], row["changed"])
                self.assertLess(row["to"], due + 2600)
                amount = (
                    150000 if i != t["start"] else (100000 if t["eligible"] else 99999)
                )
                fee = 0 if amount >= 100000 else 15000
                self.assertEqual(row["price"], amount)
                self.assertEqual(row["oracle"][2:], [amount - 10000 + fee, fee, 10000])
                self.assertEqual(t["checks"][i + 1]["test_total"], row["oracle"][2])
                for quote in [row["seller"], row["oracle"], *row["carts"].values()]:
                    self.assertLessEqual(row["changed"], quote[0])
                    self.assertLess(quote[0], quote[1])
                    self.assertLessEqual(quote[1], row["to"])
                    self.assertEqual(quote[2:], row["oracle"][2:])

    def test_assignment_and_matched_feed_sizes(self):
        for t in self.trials:
            for i, row in enumerate(t["rows"]):
                scans = row["scans"]
                self.assertEqual(sorted(scans), list(KEYS))
                ordinary = (
                    150000 if t["case"] in ("stale", "both_stale") else row["price"]
                )
                if i == t["start"] - 1 and t["case"] == "early":
                    ordinary = 100000
                self.assertEqual(row["regular"], ordinary)
                self.assertEqual(
                    row["checked"],
                    150000 if t["case"] == "both_stale" else row["price"],
                )
                self.assertEqual(scans["f"]["new"], int(i in (1, 3)))
                previous = t["initial_scan"] if not i else t["rows"][i - 1]["scans"]
                for k in "gh":
                    self.assertEqual(
                        scans[k]["new"], int(scans[k]["seen"] != previous[k]["seen"])
                    )
                self.assertEqual(scans["d"]["new"], scans["e"]["new"])
                size = i + 2 - int(t["case"] == "both_stale" and t["start"] == i)
                live = files(
                    {"sku": "UTC", "root": lab.ROOT_URL, "checks": t["checks"][:size]}
                )
                for k, kind in (("d", "rss"), ("e", "atom")):
                    filename = kind + ".xml"
                    obs = scans[k]
                    self.assertEqual(
                        obs["http"],
                        [[f"/{k}/" + filename, 200, len(live[filename].encode())]],
                    )
                    count = len([f for f in live if f.startswith("events/")])
                    self.assertEqual(obs["count"], count)
                    old = previous[k]["count"]
                    self.assertEqual(
                        sorted(obs["links"]),
                        [f"events/{v}.html" for v in range(old + 1, count + 1)],
                    )
                for k in "ac":
                    if t["case"] == "competing":
                        self.assertEqual(scans[k]["http"][0][0], "/news.xml")
                        self.assertEqual(scans[k]["new"], 0)
                    else:
                        self.assertEqual(
                            scans[k]["new"], scans[{"a": "b", "c": "d"}[k]]["new"]
                        )

    def test_cart_cap_and_frame_timing(self):
        for t in self.trials:
            for k in KEYS:
                spent = hits = 0
                start = t["rows"][t["start"]]["changed"] - t["base"]
                duration = t["end"] - t["base"]
                for i, row in enumerate(t["rows"]):
                    attempt = bool(row["scans"][k]["new"]) and spent < 2 and not hits
                    self.assertEqual(k in row["carts"], attempt)
                    won = attempt and i == t["start"] and t["eligible"]
                    self.assertEqual(k in row["receipts"], won)
                    if won:
                        rec = row["receipts"][k]
                        self.assertEqual((rec["total"], rec["sku"]), (90000, "UTC"))
                        self.assertLessEqual(row["carts"][k][1], row["issued"][k][0])
                    spent += int(attempt)
                    hits += int(won)
                self.assertLessEqual(spent, 2)
                self.assertLessEqual(hits, 1)
                trace = t["screens"][k]
                score = grade(
                    samples=decode(trace["samples"]),
                    start=start,
                    end=duration,
                    eligible=t["eligible"],
                    max_gap=100,
                )
                score["confirmed"] = (
                    score["outcome"] == "hit"
                    and score["coverage"]
                    and not score["flags"]
                )
                self.assertEqual(score, trace["score"])
                if score["confirmed"]:
                    self.assertEqual(hits, 1)
                    self.assertLessEqual(
                        trace["requested_ms"], score["brackets"][0]["by"]
                    )
                self.assertEqual(trace["requested_ms"] is not None, bool(hits))

    def test_multiple_delayed_articles_trigger_one_current_lookup(self):
        stale = next(t for t in self.trials if t["case"] == "both_stale")
        for k in "cde":
            after = stale["rows"][stale["start"] + 1]
            self.assertEqual(after["scans"][k]["new"], 2)
            self.assertEqual(after["carts"][k][2], 140000)
            self.assertNotIn(k, after["receipts"])

    def test_failed_collector_retained_separately(self):
        old = json.loads(
            lab.REPORT.with_name("woo-updates-repair-first.json").read_bytes()
        )
        self.assertIn("interrupted", old)
        self.assertEqual(len(old["trials"]), 9)
        for prior, current in zip(old["trials"], self.trials[:9], strict=True):
            self.assertEqual(
                (prior["case"], prior["start"]), (current["case"], current["start"])
            )
            for a, b in zip(prior["rows"], current["rows"], strict=True):
                self.assertEqual(a["oracle"][2:], b["oracle"][2:])
                self.assertEqual(sorted(a["carts"]), sorted(b["carts"]))
                self.assertEqual(sorted(a["receipts"]), sorted(b["receipts"]))

    def test_offline_report(self):
        self.assertEqual(
            Counter(t["eligible"] for t in self.trials), {True: 11, False: 1}
        )
        self.assertEqual(generate(), OUTPUT.read_bytes())
