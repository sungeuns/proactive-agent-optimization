"""Verify the inbox comparison against raw recipient and clock evidence."""

import unittest
from collections import Counter
from copy import deepcopy
from hashlib import sha256

from optional import markup_receipt as inbox

END = 3_000_000
TEXT = "LEAD-B 100000"


def screen(i):
    return {"id": i, "text": TEXT, "visible": True}


def people(row):
    return [r for g in row["groups"] for r in g["recipients"]]


def hit(r):
    return r["screen"] == screen(r["id"]) and r["ack"] < END


class ArchiveTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.records = {
            run: inbox.parse(inbox.measured(run).read_bytes())
            for run in ("first", "repeat")
        }
        cls.doc = inbox.report()
        cls.pooled = cls.doc["pooled"]

    def test_archive_binds_both_runs_and_counts_all_carts(self):
        self.assertEqual(self.doc, inbox.parse(inbox.OUT.read_bytes()))
        counts = self.pooled["accounting"]
        self.assertEqual(counts["orders"], 0)
        self.assertEqual(counts["all_carts"], 650)
        self.assertEqual(counts["agent_carts"], 624)
        self.assertEqual(counts["quote_reads"], 52)
        self.assertEqual(counts["probes"], 26)
        for run, data in self.records.items():
            self.assertEqual(
                self.doc["measured_sha256"][run],
                sha256(inbox.measured(run).read_bytes()).hexdigest(),
            )
            self.assertEqual(
                data["cartCount"], sum(len(row["carts"]) + 1 for row in data["rows"])
            )
            self.assertEqual(
                data["enrollments"], sum(len(people(row)) for row in data["rows"])
            )

    def test_paired_hits_match_watchers_on_same_store_and_case(self):
        displayed = {}
        for run, data in self.records.items():
            for row in data["rows"][:-1]:
                displayed[run, row["kind"], row["mode"]] = {
                    r["id"] for r in people(row) if hit(r)
                }
        for key, overall in self.pooled["paired"].items():
            new, ref = key.split("_vs_")
            total = Counter()
            for kind, pairs in self.pooled["paired_cases"].items():
                counts = Counter()
                for run in self.records:
                    x, y = displayed[run, kind, new], displayed[run, kind, ref]
                    counts.update(
                        gained=len(x - y),
                        lost=len(y - x),
                        both=len(x & y),
                        neither=24 - len(x | y),
                    )
                self.assertEqual(dict(counts), pairs[key])
                total.update(counts)
            self.assertEqual(dict(total), overall)

    def test_peak_uses_each_receipt_and_excludes_unsent_groups(self):
        for run, data in self.records.items():
            for row in data["rows"][:-1]:
                spans = [
                    (group["send"], p["receipt"])
                    for group in row["groups"]
                    if group["send"] is not None
                    for p in group["recipients"]
                ]
                expected = max(
                    (sum(a <= t < b for a, b in spans) for t, _ in spans), default=0
                )
                self.assertEqual(
                    self.doc["exploratory_peak_pending"][run][row["kind"]][row["mode"]],
                    expected,
                )
        row = {
            "groups": [
                {"send": t, "recipients": [{"receipt": t + 2}] * 4} for t in (0, 2)
            ]
        }
        self.assertEqual(inbox.peak_pending(row), 4)

    def test_per_case_and_unaffected_recipients(self):
        for mode, overall in self.pooled["totals"].items():
            totals = Counter()
            for kind, modes in self.pooled["cases"].items():
                records = [
                    r
                    for data in self.records.values()
                    for row in data["rows"]
                    if (row["mode"], row["kind"]) == (mode, kind)
                    for r in people(row)
                ]
                ordinary = [r for r in records if r["delay"] != 3200]
                self.assertEqual(len(ordinary), 46 if kind in ("first", "last") else 48)
                hits = sum(map(hit, records))
                self.assertEqual(modes[mode]["hits"], hits)
                self.assertEqual(modes[mode]["missed"], 48 - hits)
                self.assertEqual(modes[mode]["unaffected"], len(ordinary))
                self.assertEqual(
                    modes[mode]["unaffected_hits"], sum(map(hit, ordinary))
                )
                self.assertEqual(
                    modes[mode]["timely_receipt_misses"],
                    sum(
                        r["receipt"] is not None and r["receipt"] < END and not hit(r)
                        for r in records
                    ),
                )
                totals.update(modes[mode])
            self.assertEqual(dict(totals), overall)
            self.assertEqual(overall["eligible"], 192)

    def test_late_withdrawal_is_separate_and_follows_queue_order(self):
        stats = self.pooled["controls"]["revoke"]
        revoked = 0
        for data in self.records.values():
            row = data["rows"][-1]
            for group in row["groups"]:
                if group["send"] is None:
                    continue
                first = group["recipients"][0]
                revoked += 1
                self.assertEqual(first["id"], group["checks"][0])
                self.assertLessEqual(group["send"], first["revokedAt"])
                self.assertLessEqual(first["revokedAt"], first["receipt"])
                self.assertIsNone(first["screen"])
        self.assertEqual(stats["revoked"], revoked)
        self.assertEqual(stats["eligible"], 48 - revoked)

    def test_mutated_ledgers_rejected(self):
        data = self.records["first"]
        first = data["rows"][0]["groups"][0]
        row0 = ("rows", 0, "groups")
        person = row0 + (0, "recipients", 0)
        control = ("rows", 12, "groups", 0, "recipients", 0)
        for path, value in (
            (("plan_sha256",), "wrong"),
            (("orders",), False),
            (("end",), END + 1),
            (("cartCount",), 324),
            (("enrollments",), 0),
            (("quoteCount",), 25),
            (("rows", 1, "trial"), True),
            (("rows", 1, "mode"), "each"),
            (("rows", 2, "kind"), "first"),
            (("rows", 2, "quotes", 0, "shipping"), 4000),
            (("rows", 3, "probe", "unit"), 96000),
            (("rows", 4, "checks", 4), 0),
            (("rows", 5, "carts", 10, "total"), 0),
            (("rows", 3, "done"), 0),
            (row0 + (0, "checks", 1), True),
            (row0 + (0, "finish"), first["start"]),
            (row0 + (0, "send"), first["done"] - 1),
            (row0 + (1, "start"), first["finish"] - 1),
            (row0 + (1, "start"), first["done"] + 1),
            (person + ("id",), 1),
            (person + ("delay",), 3200),
            (person + ("receipt",), first["done"] + 49_999),
            (person + ("insert",), 0),
            (person + ("revokedAt",), first["done"]),
            (person + ("ack",), False),
            (person + ("screen",), screen(2)),
            (person + ("screen",), screen(0) | {"visible": False}),
            (person + ("screen",), screen(0) | {"text": "LEAD-B 101500"}),
            (control + ("screen",), screen(0)),
            (control + ("revokedAt",), 0),
        ):
            mutated = deepcopy(data)
            obj = mutated
            for k in path[:-1]:
                obj = obj[k]
            obj[path[-1]] = value
            with self.subTest(path=path), self.assertRaises(ValueError):
                inbox.audit("first", mutated)

    def test_wait_requires_prior_acknowledgment(self):
        row = deepcopy(self.records["first"]["rows"][0])
        a, b = row["groups"][:2]
        # Extend the first display past the next send while keeping every
        # receipt and the final trial timestamp unchanged.
        for r in a["recipients"]:
            r["ack"] = b["done"] + 1
        row["done"] = max(row["done"], b["done"] + 1)
        row["mode"] = "groups"
        inbox.trial(row, "first", 0, "fast", "groups")
        row["mode"] = "wait"
        with self.assertRaises(ValueError):
            inbox.trial(row, "first", 0, "fast", "wait")


class TimingTests(unittest.TestCase):
    def test_at_deadline_is_late_at_every_step(self):
        ids = list(range(4))
        before = END - 1
        sent = before - 50_000
        for send, receipt, insert, ack, status in (
            (None, None, None, None, "unsent"),
            (sent, END, None, None, "receipt"),
            (sent, before, END, None, "insert"),
            (sent, before, before, END, "ack"),
            (sent, before, before, before, "hit"),
        ):
            g = {
                "checks": ids,
                "start": 1,
                "finish": 2,
                "done": send if send is not None else END,
                "send": send,
                "recipients": [
                    {
                        "id": i,
                        "delay": 50,
                        "receipt": receipt,
                        "insert": insert,
                        "revokedAt": None,
                        "ack": ack,
                        "screen": screen(i) if ack is not None else None,
                    }
                    for i in ids
                ],
            }
            scores, end = inbox.batch(g, "fast", "each", 0, ids, TEXT)
            self.assertEqual(end, before if status == "hit" else END)
            for score in scores.values():
                self.assertEqual(score["hits"], int(status == "hit"))
                self.assertEqual(score["late_insertions"], int(status == "ack"))
                self.assertEqual(
                    score["timely_receipt_misses"], int(status in ("insert", "ack"))
                )

    def test_only_individual_dispatch_permits_early_completion(self):
        ids = [23, 22, 21, 20]
        g = {
            "checks": ids,
            "start": 1,
            "finish": 2,
            "done": 3,
            "send": 3,
            "recipients": [
                {
                    "id": i,
                    "delay": 50,
                    "receipt": 50_003,
                    "insert": 50_004,
                    "revokedAt": None,
                    "ack": 50_005,
                    "screen": screen(i),
                }
                for i in ids
            ],
        }
        g["recipients"][0].update(
            delay=3200, receipt=3_200_003, insert=None, ack=None, screen=None
        )
        scores, last = inbox.batch(g, "first", "each", 0, ids, TEXT)
        self.assertEqual(last, 3_200_003)
        self.assertEqual(sum(s["hits"] for s in scores.values()), 3)
        for mode in ("wait", "groups"):
            with self.assertRaises(ValueError):
                inbox.batch(g, "first", mode, 0, ids, TEXT)
        for r in g["recipients"]:
            r.update(insert=None, ack=None, screen=None)
        scores, _ = inbox.batch(g, "first", "groups", 0, ids, TEXT)
        self.assertEqual(sum(s["timely_receipt_misses"] for s in scores.values()), 3)
        with self.assertRaises(ValueError):
            inbox.batch(g, "first", "each", 0, ids, TEXT)

    def test_group_display_obeys_slowest_receipt_and_shared_clock(self):
        ids = list(range(4))
        g = {
            "checks": ids,
            "start": 1,
            "finish": 2,
            "done": 3,
            "send": 3,
            "recipients": [
                {
                    "id": i,
                    "delay": 50,
                    "receipt": 50_003 + i,
                    "insert": 50_005,
                    "revokedAt": None,
                    "ack": 50_007,
                    "screen": screen(i),
                }
                for i in ids
            ],
        }
        with self.assertRaises(ValueError):
            inbox.batch(g, "fast", "groups", 0, ids, TEXT)
        for r in g["recipients"]:
            r["insert"] = 50_006
        inbox.batch(g, "fast", "groups", 0, ids, TEXT)
        g["recipients"][1]["ack"] += 1
        inbox.batch(g, "fast", "each", 0, ids, TEXT)
        with self.assertRaises(ValueError):
            inbox.batch(g, "fast", "groups", 0, ids, TEXT)
