"""Rebuild excerpt-based checks, carts, and screen scores without starting a store."""

import hashlib
import json
import unittest
from copy import deepcopy

from optional.announcement_panel import read
from optional.woo import excerpt_trial as trial
from optional.woo.screen import inspect
from optional.woo.start_trial import stamp

KEYS = "abcdefgh"
BASE = [140000, 0, 10000]
ACCEPT = "text/markdown, text/html;q=0.9, */*;q=0.1"


class ExcerptEvidence(unittest.TestCase):
    def check_reader(self, t):
        _, layout, advertised, _ = t["spec"]
        origin = t["base"] // 1000
        capture = t["extraction"]
        self.assertEqual(capture["openclaw"], "2026.12.12")
        self.assertEqual(capture["max_chars"], 4096)
        samples = capture["samples"]
        pages = trial.sources(layout, origin + advertised)
        self.assertEqual(len(samples), 7)
        self.assertEqual(pages[-1]["notice.html"], pages[-2])
        texts = []
        for i, (sample, page) in enumerate(zip(samples, pages, strict=True)):
            negotiated = i == 6
            raw = page["notice.md"] if negotiated else page
            self.assertEqual(set(sample), {"sha256", "media", "results"})
            self.assertEqual(sample["sha256"], hashlib.sha256(raw.encode()).hexdigest())
            self.assertEqual(
                sample["media"], "text/markdown" if negotiated else "text/html"
            )
            self.assertEqual(set(sample["results"]), {"text"})
            result = sample["results"]["text"]
            self.assertEqual(
                set(result),
                {"text", "accept", "extractor", "truncated", "length", "requests"},
            )
            self.assertEqual(result["accept"], ACCEPT)
            self.assertEqual(result["requests"], 1)
            self.assertEqual(
                result["extractor"], "cf-markdown" if negotiated else "readability"
            )
            self.assertIs(type(result["truncated"]), bool)
            self.assertTrue(0 < result["length"] <= capture["max_chars"])
            # The pinned tool reports UTF-16 units including the warning wrapper.
            units = len(result["text"].encode("utf-16-le")) // 2
            self.assertEqual(
                result["length"] - units, 412 if result["truncated"] else 313
            )
            texts.append(result)
        self.assertEqual(texts[5]["text"], texts[6]["text"])
        # Rebuild each lane from only its returned text. Keep the store clock,
        # cart amounts, and the true start out of the planner.
        checks = {}
        for k, index in zip(KEYS, (0, 2, 1, 0, 3, 4, 5, 6), strict=True):
            sample = texts[index]
            hint = (
                None
                if sample["truncated"]
                else read(sample["text"], broad=k == "d", sku="UTC")
            )
            if hint is None:
                checks[k] = [2550, 8550]
            else:
                self.assertEqual(hint, stamp(origin + advertised))
                checks[k] = [advertised * 1000 + offset for offset in (550, 2550)]
        self.assertEqual(trial.plan(samples, origin), checks)
        stripped = [
            {"results": {"text": {k: r[k] for k in ("text", "truncated")}}}
            for r in texts
        ]
        self.assertEqual(trial.plan(stripped, origin), checks)
        self.assertEqual(t["checks"], checks)
        return checks

    def check_oracle(self, t, start, end):
        middle = (
            [104999, 15000, 10000] if t["spec"][0] == "shipping" else [90000, 0, 10000]
        )
        self.assertEqual(t["initial"][2:], BASE)
        previous = t["base"]
        windows = (
            (start - 1000, start, BASE),
            (start + 250, end, middle),
            (end - 1000, end, middle),
            (end + 250, None, BASE),
        )
        for (a, b, *terms), (due, limit, expected) in zip(
            t["oracle"], windows, strict=True
        ):
            self.assertTrue(max(previous, due) <= a <= b)
            if limit is not None:
                self.assertLess(b, limit)
            self.assertEqual(terms, expected)
            previous = b
        return middle

    def check_trial(self, t):
        case, _, _, actual = t["spec"]
        base = t["base"]
        self.assertEqual(base, (t["enrolled"] // 1000 + 5) * 1000)
        events = t["initial"][:2] + [
            t[k] for k in ("enrolled", "saved", "planned", "ready", "base")
        ]
        self.assertEqual(events, sorted(events))
        self.assertLess(t["ready"], base)
        self.assertTrue(
            t["enrolled"] // 1000 <= t["source"]["modified"] <= t["saved"] // 1000
        )
        checks = self.check_reader(t)
        start = base + actual * 1000
        end = start + 4000
        middle = self.check_oracle(t, start, end)
        # Every wake-up, including h, must originate in the extracted plan.
        moments = sorted({m for pair in checks.values() for m in pair})
        self.assertEqual([r["t"] for r in t["rows"]], moments)
        revoked = t["revoked"]
        if case == "revoked":
            self.assertTrue(base + 1000 <= revoked < base + moments[0])
        else:
            self.assertIsNone(revoked)
        self.assertIs(t["eligible"], middle[0] <= 100000 and revoked is None)
        sent = {}
        previous = base
        for row in t["rows"]:
            moment = row["t"]
            self.assertTrue(max(base + moment, previous) <= row["from"] <= row["to"])
            previous = row["to"]
            hints = {k: int(moment in checks[k]) for k in KEYS}
            self.assertEqual(row["hints"], hints)
            wanted = {k for k in KEYS if hints[k] and k not in sent and revoked is None}
            self.assertEqual(row["carts"].keys(), wanted)
            matched = set()
            for k, (a, b, *terms) in row["carts"].items():
                self.assertTrue(row["from"] <= a <= b <= row["to"])
                self.assertFalse(a < start <= b or a < end <= b)
                self.assertEqual(terms, middle if start <= a < end else BASE)
                if terms[0] <= 100000:
                    matched.add(k)
            self.assertEqual(row["receipts"].keys(), matched)
            self.assertEqual(row["issued"].keys(), matched)
            for k in matched:
                done = row["carts"][k][1]
                issued, duration = row["issued"][k]
                self.assertEqual(duration, 750)
                self.assertTrue(done <= issued <= row["to"])
                receipt = row["receipts"][k]
                self.assertEqual(set(receipt), {"total", "sku", "received"})
                self.assertEqual((receipt["total"], receipt["sku"]), (90000, "UTC"))
                self.assertIs(type(receipt["received"]), int)
                self.assertTrue(done // 1000 <= receipt["received"] <= issued // 1000)
                sent[k] = issued - base

        self.assertEqual(set(t["screens"]), set(KEYS))
        required = max(max(moments) + 1000, end - base + 500)
        reference = t["screens"]["a"]["samples"]["ticks"]
        for k, screen in t["screens"].items():
            ticks = screen["samples"]["ticks"]
            self.assertEqual(len(ticks), len(reference))
            self.assertLess(ticks[0], 0)
            self.assertGreaterEqual(ticks[-1], required)
            score = inspect(
                screen["samples"],
                start=start - base,
                end=end - base,
                eligible=t["eligible"],
            )
            self.assertEqual(screen["score"], score)
            self.assertEqual(screen["requested_ms"], sent.get(k))
            self.assertEqual(score["counts"]["wrong"], 0)
            self.assertEqual(len(score["brackets"]), int(k in sent))
            if k in sent:
                self.assertGreaterEqual(score["brackets"][0]["by"], sent[k])
            elif not t["eligible"]:
                self.assertEqual(score["outcome"], "quiet")

    def test_report(self):
        raw = json.loads(trial.REPORT.read_bytes())
        self.assertIs(type(raw["orders"]), int)
        self.assertEqual(raw["orders"], 0)
        self.assertEqual(raw["versions"]["wordpress"], "7.2")
        self.assertEqual(raw["versions"]["woocommerce"], "11.4.1")
        self.assertEqual(tuple(raw["lanes"]), trial.LANES)
        self.assertEqual(tuple(tuple(t["spec"]) for t in raw["trials"]), trial.CASES)
        previous = 0
        for t in raw["trials"]:
            with self.subTest(spec=t["spec"]):
                self.assertGreater(t["initial"][0], previous)
                self.check_trial(t)
                previous = t["base"] + max(
                    s["samples"]["ticks"][-1] for s in t["screens"].values()
                )

    def test_planner_uses_only_complete_unambiguous_excerpts(self):
        origin = 2051222400
        first = f"UTC 할인 시작 예정 · {stamp(origin + 11)}"
        conflict = f"UTC 할인 시작 예정 · {stamp(origin + 4)}"
        for text, truncated, pair in (
            (first, False, [11550, 13550]),
            (first, True, [2550, 8550]),
            (first + "\n" + conflict, False, [2550, 8550]),
            ("XL-" + first, False, [2550, 8550]),
        ):
            samples = [
                {"results": {"text": {"text": text, "truncated": truncated}}}
                for _ in range(7)
            ]
            self.assertEqual(trial.plan(samples, origin), {k: pair for k in KEYS})

    def test_no_implicit_alarm_or_unverified_payload(self):
        rows = json.loads(trial.REPORT.read_bytes())["trials"]
        late = next(t for t in rows if t["spec"][0] == "late")
        actual = late["spec"][3] * 1000 + 550
        self.assertNotIn(actual, {r["t"] for r in late["rows"]})
        changed = deepcopy(late)
        changed["rows"].append({"t": actual})
        with self.assertRaises(AssertionError):
            self.check_trial(changed)
        for path, value in (
            (("extraction", "samples", 6, "sha256"), "bad"),
            (("extraction", "samples", 6, "results", "text", "accept"), "text/html"),
            (("extraction", "samples", 6, "results", "text", "truncated"), True),
            (("checks", "h", 0), actual),
            (("oracle", 1, 2), 0),
            (("rows", 0, "carts", "a", 2), 90000),
            (("screens", "a", "score", "confirmed"), None),
        ):
            t = deepcopy(late)
            child = t
            for key in path[:-1]:
                child = child[key]
            child[path[-1]] = value
            with self.subTest(path=path), self.assertRaises(AssertionError):
                self.check_trial(t)
