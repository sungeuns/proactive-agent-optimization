"""Cross-check the cart queue summaries with raw watcher and timing evidence."""

import unittest
from collections import Counter
from copy import deepcopy
from hashlib import sha256

from optional import markup_queue as q


def shown(row):
    return {
        s["id"]
        for g in row["groups"]
        if g["ack"] is not None and max(g["receipt"], g["insert"], g["ack"]) < 3_000_000
        for s in g["screens"]
        if s["visible"] and s["text"] == "LEAD-B 100000"
    }


class QueueTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.runs = [
            q.parse(q.measured(run).read_bytes()) for run in ("first", "repeat")
        ]
        cls.doc = q.report()
        cls.pooled = cls.doc["pooled"]

    def test_archives_and_independent_cart_counts(self):
        self.assertEqual(self.doc, q.parse(q.OUT.read_bytes()))
        totals = self.pooled["accounting"]
        self.assertEqual(totals["agent_carts"], 864)
        self.assertEqual(totals["all_carts"], 902)
        self.assertEqual(totals["quote_reads"], 72)
        self.assertEqual(totals["orders"], 0)
        for run, expected in zip(self.runs, ("shared", "sharedOverlap"), strict=True):
            key = run["run"]
            self.assertEqual(
                self.doc["measured_sha256"][key],
                sha256(q.measured(key).read_bytes()).hexdigest(),
            )
            cold = run["rows"][2]
            self.assertEqual(cold["mode"], expected)
            self.assertEqual(self.doc["runs"][key]["cold"], [cold["kind"], expected])
            self.assertEqual(run["shared"]["batches"], 60)
            self.assertEqual(
                run["cartCount"],
                sum(
                    len(r["carts"]) + 1 + int(r["reset"] is not None)
                    for r in run["rows"]
                ),
            )

    def test_matched_watch_ids_and_queue_positions(self):
        for warm, report in ((False, self.pooled), (True, self.pooled["warm"])):
            valid = {}
            queues = {}
            for data in self.runs:
                for row in data["rows"][:16]:
                    if warm and row["kind"] == data["rows"][2]["kind"]:
                        continue
                    key = (data["run"], row["kind"], row["mode"])
                    valid[key] = shown(row)
                    queues[key] = row["checks"]
            for mode, score in report["totals"].items():
                keys = [k for k in valid if k[-1] == mode]
                self.assertEqual(score["trials"], 6 if warm else 8)
                self.assertEqual(score["eligible"], 24 * len(keys))
                self.assertEqual(score["hits"], sum(len(valid[k]) for k in keys))
                positions = [
                    sum(queues[k][i] in valid[k] for k in keys) for i in range(24)
                ]
                self.assertEqual(score["positions"], positions)
                self.assertEqual(score["last_four"], sum(positions[20:]))
                if not mode.endswith("Overlap"):
                    self.assertEqual(score["delivery_overlap_us"], 0)
                    self.assertEqual(score["screen_overlap_us"], 0)
            for pair, counts in report["paired"].items():
                new, baseline = pair.split("_vs_")
                result = Counter()
                for (run, name, mode), ids in valid.items():
                    if mode == new:
                        ref = valid[run, name, baseline]
                        result.update(
                            gained=len(ids - ref),
                            lost=len(ref - ids),
                            both=len(ref & ids),
                            neither=24 - len(ids | ref),
                        )
                self.assertEqual(Counter(counts), result)

    def test_repricing_and_withdrawal(self):
        controls = self.pooled["controls"]
        self.assertEqual(controls["reprice"]["sent"], 0)
        self.assertEqual(controls["reprice"]["hits"], 0)
        revoked = 0
        for data in self.runs:
            for g in data["rows"][-1]["groups"]:
                if g["send"] is not None:
                    revoked += 1
                    self.assertLessEqual(g["send"], g["revokedAt"])
                    self.assertLessEqual(g["revokedAt"], g["receipt"])
                    self.assertNotIn(g["checks"][0], [s["id"] for s in g["screens"]])
        self.assertEqual(controls["revoke"]["revoked"], revoked)
        self.assertEqual(controls["revoke"]["eligible"], 48 - revoked)

    def test_half_open_delivery_deadlines(self):
        ids = list(range(4))
        screens = [{"id": i, "text": "LEAD-B 100000", "visible": True} for i in ids]
        for cutoff in range(5):
            times = {
                key: 2_999_999 if i < cutoff else 3_000_000 if i == cutoff else None
                for i, key in enumerate(("done", "receipt", "insert", "ack"))
            }
            g = times | {
                "checks": ids,
                "start": 0,
                "finish": 1000,
                "send": times["done"] if cutoff else None,
                "revokedAt": None,
                "screens": screens if cutoff >= 3 else [],
            }
            score = q.group(g, "price", ids, {"total": 100000})
            self.assertEqual(score["hits"], 4 if cutoff == 4 else 0)
            self.assertEqual(score["late_insertions"], 4 if cutoff == 3 else 0)
            self.assertEqual(score["expired"], 0 if cutoff == 4 else 4)

    def test_screen_time_can_span_more_than_one_cart_batch(self):
        blocks = [
            {"start": 1, "finish": 4, "insert": 5, "ack": 13},
            {"start": 4, "finish": 10, "insert": 14, "ack": 16},
            {"start": 10, "finish": 14, "insert": None, "ack": None},
        ]
        self.assertEqual(q.overlap(blocks, "insert", "ack"), (8, 2))

    def test_reject_mutated_ledgers(self):
        data = self.runs[0]
        serial = data["rows"][0]["groups"][0]
        joined = data["rows"][1]["groups"][0]
        slow = next(
            i
            for i, r in enumerate(data["rows"])
            if r["delay"] and r["groups"][0]["send"] is not None
        )
        g = data["rows"][slow]["groups"][0]
        for path, value in (
            (("plan_sha256",), "false"),
            (("orders",), False),
            (("enrollments",), 0),
            (("quoteCount",), 1),
            (("cartCount",), 450),
            (("shared", "startup_us"), 0),
            (("shared", "startup_us"), 90_000_000),
            (("shared", "batches"), 59),
            (("shared", "final_hits", 1), data["shared"]["warm_hits"][1] + 59),
            (("shared", "warm_hits", 2), False),
            (("rows", 1, "trial"), True),
            (("rows", 1, "mode"), "file"),
            (("rows", 1, "old", "unit"), 96000),
            (("rows", 2, "offers", 23, "shipping"), 4000),
            (("rows", 2, "checks", 8), 0),
            (("rows", 0, "groups", 1, "start"), serial["finish"] - 1),
            (("rows", 0, "groups", 1, "start"), serial["ack"] - 1),
            (("rows", 1, "groups", 1, "start"), joined["finish"] - 1),
            (("rows", 1, "groups", 1, "start"), joined["done"] + 1),
            (("rows", 1, "groups", 0, "finish"), joined["start"]),
            (("rows", 0, "groups", 0, "screens", 0, "visible"), False),
            (("rows", 0, "groups", 0, "checks", 0), 3),
            (("rows", 0, "groups", 0, "ack"), 0),
            (("rows", 0, "done"), 0),
            (("rows", slow, "groups", 0, "receipt"), g["send"] + 249_999),
            (("rows", 16, "reset", "at"), 0),
            (("rows", 16, "reset", "probe", "shipping"), 2500),
            (("rows", 16, "carts", 4, "total"), 100000),
            (("rows", 17, "groups", 0, "revokedAt"), 0),
            (("rows", 17, "groups", 0, "screens", 0, "id"), 0),
        ):
            changed = deepcopy(data)
            obj = changed
            for k in path[:-1]:
                obj = obj[k]
            obj[path[-1]] = value
            with self.subTest(path=path), self.assertRaises(ValueError):
                q.audit("first", changed)
