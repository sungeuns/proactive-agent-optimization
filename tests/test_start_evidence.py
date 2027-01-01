"""Reconstruct both live schedule panels from local traces, without running a store."""

import json
import unittest
from collections import Counter
from copy import deepcopy

from optional.woo import start_corrections as corrections
from optional.woo import start_trial as primary
from optional.woo.screen import inspect
from optional.woo.start_reader import Announcement, plan

KEYS = "abcdefgh"
BASE = [140000, 0, 10000]


class StartEvidence(unittest.TestCase):
    def check_schedule(self, t, revised):
        case, ko, ad, actual = t["spec"]
        origin = t["base"] // 1000
        self.assertEqual(
            t["base"], (t["enrolled"] // 1000 + (4 if revised else 3)) * 1000
        )
        first = t["original"] if revised else t
        timeline = [t["initial"][0], t["initial"][1], t["enrolled"]]
        if revised:
            timeline.extend([first["saved"], first["planned"]])
        timeline.extend([t["saved"], t["planned"], t["ready"], t["base"]])
        self.assertEqual(sorted(timeline), timeline)
        self.assertLess(t["ready"], t["base"])
        for entry in (first, t):
            self.assertTrue(
                t["enrolled"] // 1000
                <= entry["source"]["modified"]
                <= entry["saved"] // 1000
            )
        original = primary.pages(first["source"], origin + ad, origin, ko)
        self.assertEqual(original["c"], original["f"])
        self.assertTrue(original["b"].startswith(original["a"]))
        self.assertTrue(original["d"].startswith(original["c"]))
        self.assertEqual(original["b"].count("application/ld+json"), 1)
        visible = {}
        for key in "abcdef":
            parser = Announcement()
            parser.feed(original[key])
            parser.close()
            visible[key] = "".join(parser.text)
        self.assertEqual(visible["a"], visible["b"])
        self.assertEqual(len({visible[key] for key in "cdef"}), 1)

        def due(n):
            return [n * 1000 + 550, n * 1000 + 2550]

        if revised:
            for field in ("html", "markup"):
                self.assertEqual(first["source"][field], t["source"][field])
            current = primary.pages(t["source"], origin + actual, origin, ko)
            a, b = corrections.snapshots(original, current, case == "lost")
            prior = {k: corrections.choose(k, a[k], origin) for k in KEYS}
            clocks = {k: corrections.choose(k, a[k] + b[k], origin) for k in KEYS}
            self.assertEqual(prior, first["checks"])
            for k in KEYS:
                expected = [] if k == "h" else [7550, 11550] if k == "b" else due(ad)
                self.assertEqual(prior[k], expected)
                use_new = k == "g" or (k in "cdf" and case != "lost")
                self.assertEqual(clocks[k], due(actual) if use_new else expected)
        else:
            clocks = {k: plan(k, original[k], origin) for k in KEYS}
            for k in KEYS:
                blind = k in "ab" or (k == "c" and ko)
                self.assertEqual(
                    clocks[k], [] if k == "h" else [2550, 8550] if blind else due(ad)
                )
        self.assertEqual(t["checks"], clocks)

    def check_oracle(self, t, start, end):
        self.assertEqual(t["initial"][2:], BASE)
        middle = (
            [104999, 15000, 10000] if t["spec"][0] == "shipping" else [90000, 0, 10000]
        )
        expected = (
            (start - 1000, start, BASE),
            (start + 250, end, middle),
            (end - 1000, end, middle),
            (end + 250, None, BASE),
        )
        previous = t["base"]
        for quote, (target, limit, terms) in zip(t["oracle"], expected, strict=True):
            a, b, *data = quote
            self.assertTrue(max(target, previous) <= a <= b)
            if limit is not None:
                self.assertLess(b, limit)
            self.assertEqual(data, terms)
            previous = b
        return middle

    def check_trace(self, t, revised):
        self.check_schedule(t, revised)
        case, _, _, actual = t["spec"]
        base = t["base"]
        start = base + actual * 1000
        end = start + 4000
        middle = self.check_oracle(t, start, end)
        alarm = actual * 1000 + 550
        moments = sorted({alarm} | {m for clock in t["checks"].values() for m in clock})
        self.assertEqual([r["t"] for r in t["rows"]], moments)
        revoked = t["revoked"]
        if case == "revoked":
            self.assertTrue(base + 1000 <= revoked < base + moments[0])
        else:
            self.assertIsNone(revoked)
        self.assertIs(t["eligible"], middle[0] <= 100000 and revoked is None)
        sent = {}
        calls = Counter()
        previous = base
        for row in t["rows"]:
            moment = row["t"]
            self.assertTrue(max(base + moment, previous) <= row["from"] <= row["to"])
            previous = row["to"]
            hints = {k: int(moment in t["checks"][k]) for k in KEYS}
            hints["h"] = int(moment == alarm)
            if moment == alarm:
                self.assertTrue(start <= row["from"] < end)
            self.assertEqual(row["hints"], hints)
            wanted = {k for k in KEYS if hints[k] and revoked is None and k not in sent}
            self.assertEqual(row["carts"].keys(), wanted)
            matched = set()
            for k, (a, b, *amount) in row["carts"].items():
                self.assertTrue(row["from"] <= a <= b <= row["to"])
                self.assertFalse(
                    a < start <= b or a < end <= b, "Cart straddled the sale boundary"
                )
                self.assertEqual(amount, middle if start <= a < end else BASE)
                calls[k] += 1
                self.assertLessEqual(calls[k], 1 if k == "h" else 2)
                if amount[0] <= 100000:
                    matched.add(k)
            self.assertEqual(row["receipts"].keys(), matched)
            self.assertEqual(row["issued"].keys(), matched)
            for k in matched:
                issued, duration = row["issued"][k]
                self.assertEqual(duration, 750)
                done = row["carts"][k][1]
                self.assertTrue(done <= issued <= row["to"])
                receipt = row["receipts"][k]
                self.assertEqual(set(receipt), {"total", "sku", "received"})
                self.assertEqual((receipt["total"], receipt["sku"]), (90000, "UTC"))
                self.assertIs(type(receipt["received"]), int)
                self.assertTrue(done // 1000 <= receipt["received"] <= issued // 1000)
                self.assertNotIn(k, sent)
                sent[k] = issued - base

        verified = Counter()
        self.assertEqual(set(t["screens"]), set(KEYS))
        reference = t["screens"]["a"]["samples"]["ticks"]
        self.assertGreaterEqual(reference[-1], max(moments) + 1000)
        for k, s in t["screens"].items():
            # Each screen is sampled separately within the same observer pass.
            self.assertEqual(len(s["samples"]["ticks"]), len(reference))
            regraded = inspect(
                s["samples"], start=start - base, end=end - base, eligible=t["eligible"]
            )
            self.assertEqual(regraded, s["score"])
            self.assertEqual(s["requested_ms"], sent.get(k))
            self.assertLess(s["samples"]["ticks"][0], 0)
            self.assertGreaterEqual(s["samples"]["ticks"][-1], end - base + 500)
            self.assertEqual(regraded["counts"]["wrong"], 0)
            self.assertEqual(len(regraded["brackets"]), int(k in sent))
            if k in sent:
                self.assertGreaterEqual(regraded["brackets"][0]["by"], sent[k])
            elif not t["eligible"]:
                self.assertEqual(regraded["outcome"], "quiet")
            verified[k] += int(regraded["confirmed"])
        return calls, Counter(sent.keys()), verified

    def check_report(self, panel):
        raw = json.loads(panel.REPORT.read_bytes())
        self.assertEqual(raw["orders"], 0)
        self.assertEqual(raw["versions"]["wordpress"], "7.2")
        self.assertEqual(raw["versions"]["woocommerce"], "11.4.1")
        self.assertEqual(tuple(raw["lanes"]), panel.LANES)
        self.assertEqual(tuple(tuple(t["spec"]) for t in raw["trials"]), panel.CASES)
        counts = (Counter(), Counter(), Counter())
        last = 0
        for t in raw["trials"]:
            with self.subTest(spec=t["spec"]):
                self.assertGreater(t["initial"][0], last)
                last = t["base"] + max(
                    s["samples"]["ticks"][-1] for s in t["screens"].values()
                )
                for total, row in zip(
                    counts, self.check_trace(t, panel is corrections), strict=True
                ):
                    total.update(row)
        return [[c[k] for k in KEYS] for c in counts]

    def test_primary(self):
        self.assertEqual(
            self.check_report(primary),
            [
                [26, 26, 23, 20, 20, 20, 20, 14],
                [9, 9, 10, 10, 10, 10, 10, 13],
                [6, 6, 7, 10, 10, 10, 10, 13],
            ],
        )

    def test_corrections(self):
        self.assertEqual(
            self.check_report(corrections),
            [
                [14, 14, 11, 11, 14, 11, 9, 8],
                [3, 5, 5, 5, 3, 5, 7, 7],
                [3, 5, 5, 5, 3, 5, 7, 7],
            ],
        )

    def test_reject_tampered_evidence(self):
        rows = json.loads(primary.REPORT.read_bytes())["trials"]
        for path in (
            ("checks", "a", 0),
            ("oracle", 1, 2),
            ("rows", 0, "carts", "a", 2),
            ("rows", 0, "issued", "h", 0),
            ("screens", "a", "score", "confirmed"),
        ):
            t = deepcopy(rows[0])
            item = t
            for key in path[:-1]:
                item = item[key]
            item[path[-1]] += 1
            with self.assertRaises(AssertionError):
                self.check_trace(t, False)

    def test_revision_and_revocation_controls(self):
        rows = json.loads(corrections.REPORT.read_bytes())["trials"]
        lost = next(r for r in rows if r["spec"][0] == "lost")
        lost["checks"]["f"] = lost["checks"]["g"]
        with self.assertRaises(AssertionError):
            self.check_trace(lost, True)
        withdrawn = next(r for r in rows if r["spec"][0] == "revoked")
        withdrawn["revoked"] = withdrawn["rows"][0]["from"]
        with self.assertRaises(AssertionError):
            self.check_trace(withdrawn, True)
