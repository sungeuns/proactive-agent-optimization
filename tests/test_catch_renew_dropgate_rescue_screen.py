"""Rebuild DropGate rescue state transitions from the captured browser inputs."""

import hashlib
import json
import unittest
from bisect import bisect_right
from collections import Counter
from pathlib import Path

DATA = (
    Path(__file__).resolve().parents[1]
    / "results/measured/catch-renew-dropgate-rescue.json"
)
PIN = "832e2b8437995d89eb2dbe12acfc59642950c0c41925e549bf5307ff2e28a565"
MODES = ("clean", "gap", "repair", "fast", "fixed", "hint", "silent", "backup")


def actions(run, mode):
    for e in run["events"]:
        v = e["version"]
        if e["op"] == "pending":
            if v not in run["omitted"] or mode not in ("silent", "backup"):
                yield e["at"], "pause", v
        elif e["op"] == "save" and (mode == "clean" or v not in run["omitted"]):
            yield e["at"], "commit", v
    for h in run["heads"]:
        if h["mode"] == mode:
            yield h["read"], "pause" if h["pending"] else "head", h["version"]
    for c in run["checks"]:
        if c["mode"] == mode:
            yield c["at"], "ticket", c
            yield c["done"], "answer", c


def trace(r, mode):
    version = epoch = attempt = 0
    waiting = False
    calls = []
    changes = []
    issues = []
    # Same-ms timer tickets precede pauses in these captures.
    # Independently check the ticket version, epoch and outcome below.
    for at, kind, x in sorted(actions(r, mode), key=lambda a: (a[0], a[1] == "pause")):
        if kind == "ticket":
            attempt += 1
            want = (version, epoch, attempt, False)
            actual = (x["version"], x["epoch"], x["attempt"], waiting)
            if actual != want or r["states"][version]["price"] > 110000:
                issues.append((kind, at, want, actual))
            continue
        if kind == "answer":
            q = r["quotes"][x["id"] - 1]
            if waiting or (epoch, attempt) != (x["epoch"], x["attempt"]):
                result = "superseded"
            elif (
                q["version"] is None
                or q["version"] < version
                or not 0 <= at - q["end"] < 1000
            ):
                result = "uncertain"
            elif q["amount"] is None:
                result = "empty"
            elif q["amount"] > 110000:
                result = "high"
            else:
                result = "show"
            if x["result"] != result:
                issues.append((kind, at, x["result"], result))
            if result == "superseded":
                continue
            if result == "show":
                changes.append((at, q["amount"], q["end"] + 1000))
                continue
        else:
            if x < version or (x == version and (not waiting or kind == "pause")):
                continue
            version = x
            waiting = kind == "pause"
            if not waiting and r["states"][x]["price"] <= 110000:
                calls.append((kind, x))
        epoch += 1
        changes.append((at, None, at))
    return changes, calls, issues


def screen_diff(run, mode, changes):
    times = [c[0] for c in changes]

    def shown(t):
        j = bisect_right(times, t) - 1
        return changes[j][1] if j >= 0 and t < changes[j][2] else None

    i = MODES.index(mode)
    for sample in run["samples"]:
        t = sample["at"]
        actual = sample["values"][i]
        if actual != shown(t):
            yield t - times[bisect_right(times, t) - 1], actual, shown(t - 1)


def durations(r):
    # The reference board is unknown during writes. Cap each read at 50 ms.
    expected = {}
    for s, n in zip(
        r["states"][1:], r["states"][2:] + [{"begin": r["stop"]}], strict=True
    ):
        cost = s["price"] + s["fee"]
        amount = cost if s["stock"] and cost <= 110000 else None
        expected.update(dict.fromkeys(range(s["end"], n["begin"]), amount))
    results = [Counter() for _ in MODES]
    unknown = object()
    for s, n in zip(r["samples"], r["samples"][1:] + [{"at": r["stop"]}], strict=True):
        for t in range(s["at"], min(s["at"] + 50, n["at"])):
            target = expected.get(t, unknown)
            if target is unknown:
                continue
            for c, x in zip(results, s["values"], strict=True):
                if target is None:
                    label = "unavailable" if x is not None else "quiet"
                elif x == target:
                    label = "correct"
                elif x is None:
                    label = "blank"
                else:
                    label = "wrong"
                c[label] += 1
    return results


class RescueScreen(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.runs = json.loads(DATA.read_bytes())["runs"]

    def test_pins_and_carts(self):
        self.assertEqual(hashlib.sha256(DATA.read_bytes()).hexdigest(), PIN)
        self.assertEqual([r["shop"] for r in self.runs], [1, 2])
        for r in self.runs:
            self.assertEqual(
                (tuple(r["modes"]), r["errors"], r["cap"]), (MODES, [], 110000)
            )
            self.assertEqual([s["version"] for s in r["states"]], list(range(97)))
            self.assertEqual(
                [s["version"] for s in r["states"][1:] if s["omit"]], r["omitted"]
            )
            self.assertEqual(
                [(e["version"], e["op"]) for e in r["events"]],
                [(v, k) for v in range(1, 97) for k in ("start", "pending", "save")],
            )
            self.assertEqual(
                {q["id"] for q in r["quotes"]}, {c["id"] for c in r["checks"]}
            )
            for i, q in enumerate(r["quotes"], 1):
                self.assertEqual(q["id"], i)
                # No overlapping writes in these particular two runs.
                self.assertFalse(
                    any(
                        s["begin"] < q["end"] and q["begin"] < s["end"]
                        for s in r["states"]
                    )
                )
                s = max(
                    (s for s in r["states"] if s["end"] <= q["begin"]),
                    key=lambda s: s["version"],
                )
                self.assertEqual(s["version"], q["version"])
                self.assertEqual(
                    q["amount"], s["price"] + s["fee"] if s["stock"] else None
                )

    def test_retry_paths(self):
        for r in self.runs:
            batches = {}
            for h in r["heads"]:
                m = h["mode"]
                if h["kind"] == "periodic":
                    self.assertIn(m, ("repair", "backup"))
                    self.assertIsNone(h["attempt"])
                    continue
                self.assertEqual(h["kind"], "pending")
                self.assertIn(m, ("fast", "fixed", "hint", "silent", "backup"))
                v = h["wanted"]
                self.assertEqual(h["version"], v)
                if m in ("silent", "backup"):
                    self.assertNotIn(v, r["omitted"])
                batches.setdefault((m, v), []).append(h)
            for (m, v), batch in batches.items():
                self.assertLessEqual(len(batch), 4)
                self.assertTrue(all(h["pending"] for h in batch[:-1]))
                pending = r["events"][v * 3 - 2]["at"]
                first = {"fast": 40, "fixed": 120}.get(m, r["states"][v]["lead"] + 25)
                for i, h in enumerate(batch):
                    self.assertEqual(h["attempt"], i)
                    wait = (first, 20, 40, 80)[i]
                    self.assertGreaterEqual(h["at"], pending + wait)
                    pending = h["read"]

    def test_rescue_calls(self):
        for r in self.runs:
            lost = {v for v in r["omitted"] if r["states"][v]["price"] <= 110000}
            self.assertEqual(len(lost), 23)
            for mode in MODES:
                checks = [c for c in r["checks"] if c["mode"] == mode]
                _, calls, issues = trace(r, mode)
                self.assertEqual(issues, [], mode)
                self.assertEqual(
                    calls,
                    [
                        (c["reason"], c["version"])
                        for c in checks
                        if c["reason"] != "timer"
                    ],
                )
                self.assertEqual(len(set(calls)), len(calls))
                recovered = lost if mode not in ("clean", "gap", "silent") else set()
                self.assertEqual({v for k, v in calls if k == "head"}, recovered)
                for c in checks:
                    if c["reason"] != "head":
                        continue
                    completed = min(
                        h["read"]
                        for h in r["heads"]
                        if h["mode"] == mode
                        and h["version"] == c["version"]
                        and not h["pending"]
                    )
                    self.assertIn(c["at"] - completed, range(3))

    def test_replaced_tickets(self):
        # Some interrupted head checks shared a cart with a newer timer check.
        outcomes = Counter()
        replacements = Counter()
        for r in self.runs:
            for c in r["checks"]:
                if c["reason"] != "head":
                    continue
                result = c["result"]
                if result == "superseded":
                    (replacement,) = [
                        d
                        for d in r["checks"]
                        if d["mode"] == c["mode"]
                        and d["version"] == c["version"]
                        and d["attempt"] == c["attempt"] + 1
                    ]
                    self.assertEqual(replacement["reason"], "timer")
                    self.assertEqual(replacement["id"], c["id"])
                    self.assertLessEqual(replacement["at"], c["done"])
                    result = replacement["result"]
                    replacements[(c["mode"], result)] += 1
                outcomes[c["mode"], result] += 1
        self.assertEqual(replacements, {("fixed", "show"): 2, ("repair", "empty"): 1})
        self.assertEqual(
            outcomes,
            {
                (m, k): n
                for m in ("repair", "fast", "fixed", "hint", "backup")
                for k, n in (("show", 38), ("empty", 4), ("high", 4))
            },
        )

    def test_frame_values(self):
        for r, ties in zip(self.runs, (26, 20), strict=True):
            diffs = []
            for mode in MODES:
                changes, _, issues = trace(r, mode)
                self.assertFalse(issues)
                diffs.extend(screen_diff(r, mode, changes))
            self.assertEqual(len(diffs), ties)
            for offset, actual, before in diffs:
                self.assertEqual((offset, actual), (0, before))

    def test_millisecond_masks(self):
        totals = [Counter() for m in MODES]
        for r in self.runs:
            span = (
                r["stop"]
                - r["states"][1]["end"]
                - sum(s["end"] - s["begin"] for s in r["states"][2:])
            )
            for t, c in zip(totals, durations(r), strict=True):
                self.assertEqual(c.total(), span)
                t.update(c)
        for row, correct in zip(
            totals,
            (65255, 43375, 61032, 64079, 62925, 64784, 50516, 61334),
            strict=True,
        ):
            self.assertEqual(row["correct"], correct)
            self.assertEqual(row["wrong"] + row["blank"] + correct, 74321)
            self.assertEqual(row["quiet"] + row["unavailable"], 39732)
        self.assertEqual(
            [(c["wrong"], c["unavailable"]) for c in totals],
            [(0, 0)] * 6 + [(3988, 2874), (391, 405)],
        )

    def test_omitted_windows(self):
        # Count at least one accurate sample per omitted revision, not a sale,
        # reminder or continuous exposure. A revision can have both good and bad.
        good = Counter()
        bad = Counter()
        eligible = 0
        for run in self.runs:
            for v in run["omitted"]:
                s = run["states"][v]
                amount = s["price"] + s["fee"]
                want = amount if s["stock"] and amount <= 110000 else None
                eligible += int(want is not None)
                until = run["states"][v + 1]["begin"]
                frames = [
                    f["values"] for f in run["samples"] if s["end"] <= f["at"] < until
                ]
                self.assertTrue(frames)
                for mode, values in zip(MODES, zip(*frames, strict=True), strict=True):
                    if want is not None and want in values:
                        good[mode] += 1
                    if set(values) - {want, None}:
                        bad[mode] += 1
        self.assertEqual(eligible, 38)
        self.assertEqual([good[m] for m in MODES], [38, 0, 38, 38, 38, 38, 18, 38])
        self.assertEqual(bad, {"silent": 14, "backup": 10})
