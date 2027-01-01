"""Independent replay of the repeat experiment, without its production scorer."""

import hashlib
import json
import unittest
from collections import Counter
from dataclasses import dataclass, replace
from itertools import groupby, permutations
from pathlib import Path

DATA = (
    Path(__file__).resolve().parents[1]
    / "results/measured/catch-renew-dropgate-repeat.json"
)
PIN = "529cbc2e7baaac2e7bcb7e03b1e5e319f541c8898cfa6a115b3589eaa141be50"
FIRST = "5fac9cc4ab228cc8fd916fb182c58ddc1718c6f0abac0a9b42adbf7e85119c10"
MODES = (
    "clean",
    "silent",
    "poll",
    "copy",
    "stamp",
    "outage",
    "late",
    "long",
    "fallback",
)


def cost(s):
    return s["price"] + s["fee"] if s["stock"] else None


def stable_windows(r):
    for s, n in zip(
        r["states"][1:], r["states"][2:] + [{"begin": r["stop"]}], strict=True
    ):
        amount = cost(s)
        expected = amount if amount and amount <= 110000 else None
        yield s["version"], s["end"], n["begin"], expected


def durations(r):
    # Grid on the shop clock. Omit writes. Do not infer a display across a gap.
    by_time = {}
    for row, following in zip(
        r["samples"], r["samples"][1:] + [{"at": r["stop"]}], strict=True
    ):
        window = range(row["at"], min(row["at"] + 50, following["at"]))
        by_time.update(dict.fromkeys(window, row["values"]))
    score = {m: Counter() for m in MODES}
    for v, a, b, want in stable_windows(r):
        seen = [by_time[t] for t in range(a, b) if t in by_time]
        for m, values in zip(MODES, zip(*seen, strict=True), strict=True):
            c = score[m]
            correct = values.count(want) if want else 0
            wrong = len(values) - values.count(None) - correct
            c["sampled"] += len(values)
            c["eligible"] += len(values) if want else 0
            c["right"] += correct
            c["wrong" if want else "ineligible"] += wrong
            if v in r["omitted"]:
                c["hits"] += int(correct > 0)
                c["errors"] += int(wrong > 0)
                c["both"] += int(wrong > 0 and correct > 0)
    return score


def totals(runs):
    all_scores = {m: Counter() for m in MODES}
    for r in runs:
        for m, c in durations(r).items():
            all_scores[m].update(c)
    return all_scores


def body_bytes(**fields):
    return len(b"data: " + json.dumps(fields, separators=(",", ":")).encode() + b"\n\n")


def messages(r, m):
    """Only messages consumed by this policy, not every incoming SSE frame."""
    for e in r["events"]:
        v = e["version"]
        if e["op"] != "start" and (m == "clean" or v not in r["omitted"]):
            yield e["at"], "pause" if e["op"] == "pending" else "commit", v
    for e in r["echoes"]:
        v = e["version"]
        # A short stamp cannot itself commit an amount. It may hide one.
        if e["op"] != "repeat":
            continue
        if m == "stamp" and e["pending"]:
            yield e["at"], "pause", v
        if m == "copy" or (
            m in ("outage", "late", "long", "fallback") and v not in r["omitted"]
        ):
            yield e["at"], "pause" if e["pending"] else "commit", v
    for h in r["heads"]:
        if h["mode"] == m:
            yield h["read"], "pause" if h["pending"] else "head", h["version"]
    for c in r["checks"]:
        if c["mode"] == m:
            yield c["at"], "begin", c
            yield c["done"], "end", c


@dataclass
class Lane:
    version: int = 0
    epoch: int = 0
    waiting: bool = False
    attempt: int = 0
    amount: int | None = None
    expiry: int = 0

    def hide(self):
        self.epoch += 1
        self.amount = None
        self.expiry = 0

    def apply(self, r, at, kind, x):
        if kind == "begin":
            self.attempt += 1
            ticket = (x["version"], x["epoch"], x["attempt"])
            return (
                not self.waiting
                and ticket == (self.version, self.epoch, self.attempt)
                and r["states"][self.version]["price"] <= 110000
            )
        if kind == "end":
            q = r["quotes"][x["id"] - 1]
            if self.waiting or (x["epoch"], x["attempt"]) != (self.epoch, self.attempt):
                return x["result"] == "superseded"
            if (
                q["version"] is None
                or q["version"] < self.version
                or not 0 <= at - q["end"] < 1000
            ):
                outcome = "uncertain"
            elif q["amount"] is None:
                outcome = "empty"
            elif q["amount"] > 110000:
                outcome = "high"
            else:
                self.amount = q["amount"]
                self.expiry = q["end"] + 1000
                return x["result"] == "show"
            self.hide()
            return x["result"] == outcome
        if x > self.version or x == self.version and self.waiting and kind != "pause":
            self.version = x
            self.waiting = kind == "pause"
            self.hide()
        return True

    def shown(self, at):
        return self.amount if at < self.expiry else None


def replay(r, m):
    # Ties are permitted within one millisecond only. Reject an impossible ticket
    # or a different final state under two otherwise valid event orders.
    groups = groupby(sorted(messages(r, m), key=lambda e: e[0]), key=lambda e: e[0])
    i = MODES.index(m)
    frames = iter(r["samples"])
    frame = next(frames, None)
    lane = Lane()
    ties = 0
    for at, group in groups:
        while frame is not None and frame["at"] < at:
            if frame["values"][i] != lane.shown(frame["at"]):
                raise AssertionError((m, frame, lane))
            frame = next(frames, None)
        valid = []
        bucket = list(group)
        for order in permutations(bucket):
            trial = replace(lane)
            if all(trial.apply(r, *msg) for msg in order):
                valid.append(trial)
        if not valid or any(candidate != valid[0] for candidate in valid):
            raise AssertionError((m, lane, bucket, valid))
        if frame is not None and frame["at"] == at:
            actual = frame["values"][i]
            if actual != valid[0].shown(at):
                if actual != lane.shown(at):
                    raise AssertionError((m, frame, lane, valid[0]))
                ties += 1
            frame = next(frames, None)
        lane = valid[0]
    while frame is not None:
        if frame["values"][i] != lane.shown(frame["at"]):
            raise AssertionError((m, frame, lane))
        frame = next(frames, None)
    return ties


class RepeatScreen(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = json.loads(DATA.read_bytes())
        cls.runs = cls.doc["runs"]

    def test_integrity(self):
        self.assertEqual(hashlib.sha256(DATA.read_bytes()).hexdigest(), PIN)
        first = (
            json.dumps(
                self.doc | {"runs": self.runs[:1]},
                sort_keys=True,
                separators=(",", ":"),
            ).encode()
            + b"\n"
        )
        self.assertEqual(hashlib.sha256(first).hexdigest(), FIRST)
        self.assertEqual([r["shop"] for r in self.runs], [1, 2])
        for r in self.runs:
            self.assertEqual(
                (tuple(r["modes"]), r["errors"], r["cap"]), (MODES, [], 110000)
            )
            self.assertEqual([s["version"] for s in r["states"]], list(range(97)))
            self.assertEqual(
                [s["version"] for s in r["states"][1:] if s["omit"]], r["omitted"]
            )
            self.assertEqual(len(r["omitted"]), 24)
            for i, q in enumerate(r["quotes"], 1):
                self.assertEqual(i, q["id"])
                # The writer starts its clock before setting the database marker.
                # A receipt reads the marker before stopping its clock. Their outer
                # durations can overlap even for a certified pre-write quote.
                if q["version"] is None:
                    self.assertTrue(
                        any(
                            s["begin"] <= q["end"] and s["end"] >= q["begin"]
                            for s in r["states"]
                        )
                    )
                else:
                    v = q["version"]
                    s = r["states"][v]
                    self.assertLessEqual(s["begin"], q["end"])
                    if v < 96:
                        self.assertGreaterEqual(r["states"][v + 1]["end"], q["begin"])
                    self.assertEqual(q["amount"], cost(s))
                    self.assertEqual(q["status"], 201 if s["stock"] else 400)

    def test_original_and_repeated_frames(self):
        for r in self.runs:
            self.assertEqual(
                [(e["version"], e["op"]) for e in r["events"]],
                [(v, k) for v in range(1, 97) for k in ("start", "pending", "save")],
            )
            self.assertEqual(
                [(e["version"], e["op"], e["pending"]) for e in r["echoes"]],
                [
                    (v, k, p)
                    for v in range(1, 97)
                    for k, p in (("repeat", True), ("repeat", False), ("ping", False))
                ],
            )
            for a, b in zip(r["sent"], r["events"], strict=True):
                self.assertEqual((a["op"], a["version"]), (b["op"], b["version"]))
                self.assertLessEqual(a["at"], b["at"])
            for a, b in zip(r["copies"], r["echoes"], strict=True):
                fields = {k: b[k] for k in ("op", "version", "pending")}
                self.assertEqual(fields, {k: a[k] for k in fields})
                v = a["version"]
                s = r["states"][v]
                self.assertLessEqual(a["at"], b["at"])
                self.assertEqual(a["compact"], body_bytes(**fields))
                fields["lost"] = s["omit"]
                if a["op"] == "repeat" and not a["pending"]:
                    fields.update(html=s["html"], stock=s["stock"])
                self.assertEqual(a["bytes"], body_bytes(**fields))
                delay = 5 if a["pending"] else 25 if a["op"] == "repeat" else 100
                origin = r["sent"][3 * v - (2 if a["pending"] else 1)]
                self.assertGreaterEqual(a["at"] - origin["at"], delay - 1)

    def test_filtered_messages(self):
        for r in self.runs:
            lost = set(r["omitted"])
            candidates = {s["version"] for s in r["states"][1:] if s["price"] <= 110000}
            self.assertEqual((len(candidates), len(candidates & lost)), (69, 23))
            for m in MODES:
                heads = [h for h in r["heads"] if h["mode"] == m]
                if m in ("stamp", "late"):
                    self.assertEqual([h["version"] for h in heads], r["omitted"])
                    for h in heads:
                        self.assertFalse(h["pending"])
                        self.assertEqual(h["kind"], "stamp")
                        event = r["echoes"][
                            3 * h["version"] - (2 if m == "stamp" else 1)
                        ]
                        self.assertGreaterEqual(h["at"], event["at"])
                elif m in ("poll", "fallback"):
                    self.assertTrue(heads)
                    self.assertTrue(all(h["kind"] == "periodic" for h in heads))
                else:
                    self.assertFalse(heads)
                # The extra signal can rescue a missing revision or be ignored.
                # No second nontimer cart is allowed for the same revision.
                calls = [
                    (c["version"], c["reason"])
                    for c in r["checks"]
                    if c["mode"] == m and c["reason"] != "timer"
                ]
                expected = []
                for v in sorted(candidates):
                    if v not in lost or m in ("clean", "copy"):
                        expected.append((v, "commit"))
                    elif m in ("poll", "stamp", "late", "fallback"):
                        expected.append((v, "head"))
                self.assertEqual(calls, expected, m)

    def test_rendered(self):
        for r, count, ties in zip(self.runs, (3586, 3524), (51, 19), strict=True):
            self.assertEqual(len(r["samples"]), count)
            self.assertEqual(sum(replay(r, m) for m in MODES), ties)
            for v in r["omitted"]:
                self.assertLess(r["echoes"][v * 3 - 3]["at"], r["states"][v]["begin"])

    def test_masks(self):
        scores = totals(self.runs)
        # A hit is an accurate value at least once in an omitted window.
        # An error in that same window can also be counted.
        expected = [
            (65916, 0, 0, 38, 0, 0),
            (52763, 3150, 2583, 18, 14, 5),
            (62823, 289, 434, 38, 10, 4),
            (65059, 0, 0, 38, 0, 0),
            (65025, 0, 0, 38, 0, 0),
            (52730, 3150, 2583, 18, 14, 5),
            (62606, 898, 751, 38, 14, 8),
            (51397, 3231, 2633, 18, 14, 5),
            (61540, 289, 434, 38, 10, 4),
        ]
        eligible = 0
        for r in self.runs:
            eligible += sum(
                v in r["omitted"] and want is not None
                for v, _, _, want in stable_windows(r)
            )
        self.assertEqual(eligible, 38)
        for m, row in zip(MODES, expected, strict=True):
            c = scores[m]
            self.assertEqual((c["sampled"], c["eligible"]), (115065, 74930))
            self.assertEqual(
                tuple(
                    c[k]
                    for k in ("right", "wrong", "ineligible", "hits", "errors", "both")
                ),
                row,
                m,
            )

    def test_previous_quote_during_fee_change(self):
        r = self.runs[0]
        q = r["quotes"][108]
        s = r["states"][42]
        self.assertEqual((q["id"], q["version"], q["amount"]), (109, 41, 105000))
        self.assertEqual((cost(s), s["omit"]), (110001, True))
        self.assertTrue(q["begin"] < s["begin"] < q["end"] < s["end"])
        stale = {
            c["mode"] for c in r["checks"] if c["id"] == 109 and c["result"] == "show"
        }
        self.assertEqual(stale, {"late", "long", "fallback"})
        frames = [
            x["values"]
            for x in r["samples"]
            if s["end"] <= x["at"] < r["states"][43]["begin"]
        ]
        for m in stale:
            self.assertIn(105000, {f[MODES.index(m)] for f in frames})
        for m in ("clean", "copy", "stamp"):
            self.assertEqual({f[MODES.index(m)] for f in frames}, {None})

    def test_sse_budget(self):
        for r in self.runs:
            for op, actual, compact in (("repeat", 30174, 9870), ("ping", 6015, 4791)):
                batch = [e for e in r["copies"] if e["op"] == op]
                self.assertEqual(sum(e["bytes"] for e in batch), actual)
                self.assertEqual(sum(e["compact"] for e in batch), compact)
            self.assertEqual(sum(e["bytes"] for e in r["sent"]), 31637)
