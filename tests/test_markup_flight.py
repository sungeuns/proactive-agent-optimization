"""Cross-check the in-flight report directly against the two browser ledgers."""

import unittest
from collections import Counter
from copy import deepcopy
from hashlib import sha256

from optional import markup_flight as lab


def find(data, name="postage", method="batch"):
    return next(r for r in data["rows"] if r["name"] == name and r["method"] == method)


class FlightTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.runs = [lab.parse(lab.measured(run).read_bytes()) for run in lab.RUNS]
        cls.doc = lab.report()

    def test_archive_links_and_all_counters(self):
        self.assertEqual(lab.parse(lab.OUT.read_bytes()), self.doc)
        for run in lab.RUNS:
            self.assertEqual(
                self.doc["measured_sha256"][run],
                sha256(lab.measured(run).read_bytes()).hexdigest(),
            )
        rows = [r for d in self.runs for r in d["rows"]]
        carts = sum(len(r["carts"]) for r in rows)
        calls = sum(len(r["quotes"]) + 1 for r in rows)
        self.assertEqual(
            self.doc["pooled"]["accounting"],
            {
                "fixture_sets": 160,
                "public_gets": sum(1 + len(r["offers"]) for r in rows),
                "probes": 80,
                "restarts": 2,
                "enrollments": 1920,
                "quote_reads": calls,
                "agent_carts": carts,
                "all_carts": carts + 80,
                "orders": 0,
            },
        )
        self.assertEqual(calls, sum(d["quoteCount"] for d in self.runs))
        self.assertEqual(carts + 80, sum(d["cartCount"] for d in self.runs))

    def test_permits_and_pairings_by_watch(self):
        pooled = self.doc["pooled"]
        valid = {}
        for name in ("postage", "price", "missed", "stable"):
            for d in self.runs:
                for m in ("solo", "join", "batch", "version"):
                    r = find(d, name, m)
                    valid[d["run"], name, m] = {
                        s["id"]
                        for s in r["screens"]
                        if s["visible"]
                        and s["text"] == "LEAD-B 100000"
                        and s["id"] in (0, 8, 16)
                        and s["id"] in r["checks"]
                        and s["id"] not in r["withdrawn"]
                        and max(r["receipt"], r["ack"]) < 3_000_000
                    }
        for m, score in pooled["totals"].items():
            rows = [find(d, name, m) for d in self.runs for name in pooled["cases"]]
            self.assertEqual(
                score["hits"], sum(len(v) for k, v in valid.items() if k[-1] == m)
            )
            self.assertEqual(score["eligible"], 24)
            self.assertEqual(
                score["queries_and_carts"],
                sum(1 + len(r["quotes"]) + len(r["carts"]) for r in rows),
            )
            self.assertEqual(
                score["stale"],
                sum(
                    p["unit"] + p["shipping"] != r["probe"]["total"]
                    for r in rows
                    for p in r["offers"]
                ),
            )
        labels = {
            (True, True): "both",
            (True, False): "gained",
            (False, True): "lost",
            (False, False): "neither",
        }
        for other in ("solo", "version", "join"):
            actual = Counter(
                labels[i in valid[run, n, "batch"], i in valid[run, n, other]]
                for run in ("first", "repeat")
                for n in pooled["cases"]
                for i in (0, 8, 16)
            )
            self.assertEqual(Counter(pooled["paired"]["batch_vs_" + other]), actual)
        self.assertEqual(pooled["totals"]["batch"]["queries"], 16)
        self.assertEqual(pooled["totals"]["solo"]["queries"], 200)

    def test_controls_are_not_pooled_with_sales(self):
        controls = self.doc["pooled"]["controls"]
        self.assertEqual(controls["ended"]["join"]["rejected"], 6)
        self.assertEqual(controls["clear"]["join"]["stale"], 0)
        for m in lab.METHODS:
            self.assertEqual(controls["rush"][m]["eligible"], 48)
            self.assertEqual(controls["withdraw"][m]["withdrawn"], 6)
            self.assertEqual(controls["withdraw"][m]["checks"], 0)
            for name in ("ended", "withdraw", "never", "late"):
                self.assertEqual(controls[name][m]["insertions"], 0)

    def test_half_open_deadline_at_every_stage(self):
        last = 2_999_999
        row = find(self.runs[0])
        screens = [
            {"id": i, "visible": True, "text": "LEAD-B 100000"} for i in (0, 8, 16)
        ]
        # Preserve the ledger's earlier request times and exercise delivery alone.
        for stage in range(5):
            clocks = ["done", "receipt", "insert", "ack"]
            times = {
                name: last if i < stage else 3_000_000 if i == stage else None
                for i, name in enumerate(clocks)
            }
            sample = (
                row
                | times
                | {
                    "screens": screens if stage >= 3 else [],
                    "send": last if stage else None,
                }
            )
            s = lab.displays(sample, "postage", [0, 8, 16])
            self.assertEqual(s["hits"], 3 if stage == 4 else 0)
            self.assertEqual(s["expired"], 0 if stage == 4 else 3)

    def test_reject_tampering(self):
        for i, change in enumerate(
            (
                lambda d: d.update(plan_sha256="0" * 64),
                lambda d: d.update(quoteCount=d["quoteCount"] - 1),
                lambda d: d.update(cartCount=d["cartCount"] + 1),
                lambda d: d.update(enrollments=0),
                lambda d: d["rows"].reverse(),
                lambda d: find(d).update(changed=1),
                lambda d: find(d).update(probed=0),
                lambda d: find(d).update(oldReady=find(d)["updated"]),
                lambda d: find(d).update(release=find(d)["dispatch"] - 1),
                lambda d: find(d, "clear").update(release=0),
                lambda d: find(d)["arrivals"].pop(),
                lambda d: find(d)["received"].__setitem__(1, find(d)["ready"] - 1),
                lambda d: find(d)["arrivals"].__setitem__(2, True),
                lambda d: find(d)["old"].update(shipping=2500),
                lambda d: find(d)["probe"].update(sku="OTHER"),
                lambda d: find(d)["quotes"][0].update(unit=1),
                lambda d: find(d, "price", "solo")["quotes"].pop(),
                lambda d: find(d, "missed", "version").update(changed=True),
                lambda d: find(d, "postage", "join")["offers"][0].update(shipping=2500),
                lambda d: find(d, "withdraw").update(withdrawn=[]),
                lambda d: find(d)["checks"].reverse(),
                lambda d: find(d)["carts"][1].update(total=100001),
                lambda d: find(d, "late").update(receipt=2_999_999),
                lambda d: find(d, "never").update(ack=0),
                lambda d: find(d).update(
                    screens=[{"id": 0, "text": "LEAD-B 100000", "visible": False}]
                ),
            )
        ):
            with self.subTest(change=i):
                d = deepcopy(self.runs[0])
                change(d)
                with self.assertRaises(ValueError):
                    lab.audit("first", d)
