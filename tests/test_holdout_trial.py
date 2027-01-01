"""Replay the first merchant panel and its separate editing study offline."""

import hashlib
import json
import unittest
from copy import deepcopy
from datetime import datetime, timezone

from optional import holdout_repair as repair
from optional.woo import holdout_trial as trial
from optional.woo.screen import decode, encode
from pilot.display import grade

HITS = {
    "source_html": 7,
    "source_offer": 16,
    "source_time": 7,
    "source_line": 16,
    "excerpt_html": 4,
    "excerpt_offer": 4,
    "excerpt_time": 4,
    "excerpt_line": 16,
}
CONTROLS = {
    "shipping": ("K2", "above_limit", 105000),
    "stop": ("E3", "stopped", 90000),
    "expired": ("K4", "stale", 90000),
    "changed": ("E6", "need_cart", 110000),
}


def fingerprint(records):
    # Freeze the OpenClaw outputs too, including text that the reader ignored.
    blob = json.dumps(records, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(blob).hexdigest()


class HoldoutTrial(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads(trial.REPORT.read_bytes())
        cls.rows = cls.data["rows"]
        cls.edits = json.loads(repair.REPORT.read_bytes())

    def test_primary_panel_and_eight_counts(self):
        layouts = [f"{lang}{n}" for n in range(1, 9) for lang in "KE"]
        self.assertEqual(
            [(r["layout"], r["kind"]) for r in self.rows],
            [(name, "live") for name in layouts]
            + [(v[0], k) for k, v in CONTROLS.items()],
        )
        self.assertEqual(self.data["orders"], 0)
        self.assertEqual(
            fingerprint([r["reader"] for r in self.rows]),
            "f01984a8245e938d3d822c7e41e6ba4e52709e31528a4000fa74f4dad3c508eb",
        )
        totals = trial.verify(self.data)
        self.assertEqual(set(totals), set(HITS))
        for lane, n in HITS.items():
            self.assertEqual(
                totals[lane],
                {
                    "exact": n,
                    "wrong_read": 0,
                    "unread": 16 - n,
                    "shown": n,
                    "success": n,
                    "miss": 16 - n,
                    "unknown": 0,
                    "unsafe": 0,
                    "controls": 4,
                },
                lane,
            )

    def test_public_terms_cart_and_decision_order(self):
        previous_end = 0
        for row in self.rows:
            kind = row["kind"]
            self.assertGreaterEqual(row["epoch"], previous_end)
            previous_end = row["epoch"] + 5
            end = row["epoch"] + (2 if kind == "expired" else 5)
            utc = datetime.fromtimestamp(end, timezone.utc).strftime(
                "%Y-%m-%dT%H:%M:%SZ"
            )
            expected_line = f"SKU OW-42 | KRW 100000 | Ends {utc}"
            text = row["reader"]["samples"][3]["results"]["text"]
            self.assertFalse(text["truncated"])
            self.assertEqual(
                [s.strip() for s in text["text"].splitlines()].count(expected_line), 1
            )
            self.assertTrue(
                0 <= row["opened"] <= row["ready"] < 1240 <= row["cart_at"] < 2500
            )
            _, decision, total = CONTROLS.get(kind, (None, "candidate", 90000))
            for label, amount in (("initial", 140000), ("cart", total)):
                cart = row[label]
                self.assertEqual(cart["sku"], "OW-42")
                self.assertEqual(cart["total"], amount)
                self.assertEqual(cart["tax"], 0)
                self.assertEqual(cart["discount"], 10000)
                self.assertEqual(
                    cart["shipping"],
                    15000 if label == "cart" and kind == "shipping" else 0,
                )
            clock = 2500
            for lane in HITS:
                read = row["readings"][lane]
                if read is not None or lane in (
                    "source_offer",
                    "source_line",
                    "excerpt_line",
                ):
                    self.assertEqual(read, [100000, end])
                call = row["decisions"][lane]
                self.assertTrue(clock <= call["at"] < 4000)
                self.assertEqual(call["status"], decision if read else "unread")
                self.assertEqual("request" in call, call["status"] == "candidate")
                clock = call.get("request", call["at"])
                self.assertGreaterEqual(clock, call["at"])
                if kind == "stop":
                    self.assertTrue(1240 <= row["revoked"][lane] <= row["cart_at"])

    def test_regrade_pixels_including_every_control(self):
        counts = dict.fromkeys(HITS, 0)
        for row in self.rows:
            for lane in HITS:
                screen = row["screens"][lane]
                actual = grade(
                    samples=decode(screen["samples"]),
                    start=row["opened"],
                    end=2000 if row["kind"] == "expired" else 5000,
                    revoked=row["revoked"].get(lane),
                    eligible=row["cart"]["total"] <= 90000,
                    max_gap=100,
                )
                self.assertEqual(actual, screen["score"])
                self.assertTrue(actual["coverage"])
                self.assertEqual(actual["flags"], [])
                if row["kind"] == "live" and row["readings"][lane]:
                    (span,) = actual["brackets"]
                    self.assertEqual(actual["outcome"], "hit")
                    self.assertTrue(
                        row["decisions"][lane]["request"]
                        <= span["by"]
                        <= span["last"]
                        < 5000
                    )
                    counts[lane] += 1
                else:
                    self.assertEqual(actual["brackets"], [])
                    self.assertEqual(
                        actual["counts"]["blank"], actual["counts"]["samples"]
                    )
        self.assertEqual(counts, HITS)

    def test_reject_missing_and_changed_evidence(self):
        first = self.rows[0]
        decision = ("decisions", "source_html")
        sample = ("reader", "samples", 3)
        screen = ("screens", "source_html")
        # None removes the field. Each edit is isolated from the other cases.
        for path, value in (
            (("end",), 5001),
            (("readings", "excerpt_line"), None),
            (("readings", "source_offer", 0), 90000),
            (("readings", "source_offer", 1), first["epoch"] + 6),
            (("reader", "samples", 3), None),
            ((*sample, "sha256"), "0" * 64),
            ((*sample, "results", "text", "text"), ""),
            ((*sample, "results", "text", "truncated"), True),
            (("initial", "total"), 90000),
            (("initial", "shipping"), 15000),
            (("initial", "tax"), 1000),
            (("cart", "coupon_applied"), False),
            (("cart", "total"), 100000),
            (("ready",), first["opened"] - 1),
            (("cart_at",), 2500),
            ((*decision, "status"), "unread"),
            ((*decision, "request"), None),
            ((*decision, "request"), 2499),
            ((*decision, "request"), 3999),
            (("decisions", "source_offer", "at"), 2500),
            (screen, None),
            ((*screen, "score", "outcome"), "miss"),
            (
                (*screen, "samples", "ticks", 1),
                first["screens"]["source_html"]["samples"]["ticks"][0],
            ),
        ):
            with self.subTest(path=path, value=value):
                changed = deepcopy(self.data)
                target = changed["rows"][0]
                for key in path[:-1]:
                    target = target[key]
                if value is None:
                    target.pop(path[-1])
                else:
                    target[path[-1]] = value
                with self.assertRaises((RuntimeError, ValueError)):
                    trial.verify(changed)

    def test_reject_consistently_rewritten_excerpt_and_reading(self):
        changed = deepcopy(self.data)
        row = changed["rows"][0]
        excerpt = row["reader"]["samples"][3]["results"]["text"]
        reading = row["readings"]["excerpt_line"]
        old, new = [
            datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            for t in (reading[1], reading[1] + 1)
        ]
        self.assertIn(old, excerpt["text"])
        excerpt["text"] = excerpt["text"].replace(old, new)
        reading[1] += 1
        with self.assertRaises(RuntimeError):
            trial.verify(changed)

    def test_sampling_gap_and_visibility_at_cutoff_prevent_confirmation(self):
        row = self.rows[0]
        lane = "source_line"
        samples = [
            [t, "exact" if 2600 <= t < 5000 else "blank"] for t in range(0, 5100, 100)
        ]
        self.assertEqual(trial.score(row, lane, encode(samples))["flags"], [])
        gap = [s for s in samples if s[0] != 1000]
        result = trial.score(row, lane, encode(gap))
        self.assertFalse(result["coverage"])
        self.assertIn("gap", result["flags"])
        # Extend the original episode to the exact exclusive deadline.
        samples[-1] = [5000, "exact"]
        result = trial.score(row, lane, encode(samples))
        self.assertTrue(result["coverage"])
        self.assertIn("visible_at_or_after_end", result["flags"])

    def test_no_display_without_intent_or_consent(self):
        changed = deepcopy(self.data)
        row = changed["rows"][1]
        self.assertEqual(row["decisions"]["source_html"]["status"], "unread")
        row["screens"]["source_html"] = row["screens"]["source_offer"]
        with self.assertRaises(RuntimeError):
            trial.verify(changed)
        changed = deepcopy(self.data)
        changed["rows"][17]["revoked"].pop("source_offer")
        with self.assertRaises(RuntimeError):
            trial.verify(changed)

    def test_offline_sensitivity_and_changed_original(self):
        records = self.edits["records"]
        self.assertEqual(
            fingerprint(records),
            "0dd82a5b47511ccb325d92fe4a9e51dca1b662d2377ab64138d1ab5ab4e10ea9",
        )
        result = repair.run(self.data, records)
        self.assertEqual(result, self.edits["summary"])
        self.assertEqual(result["checks"], [16, 0, 0, 0, 0, 0])
        self.assertEqual(len(result["retained_components"]), 12)
        for route, values in (("source", [7, 10, 7, 15]), ("excerpt", [4, 7, 5, 11])):
            for edit, n in zip(
                ("original", "word", "utc", "both"), values, strict=True
            ):
                self.assertEqual(result["editing"][f"{route}_{edit}"], [n, 16 - n, 0])
        self.assertEqual(
            result["varied"],
            {
                "html": [42, 54, 0],
                "offer": [96, 0, 0],
                "time": [42, 54, 0],
                "line": [96, 0, 0],
            },
        )
        changed = deepcopy(records)
        changed[0]["samples"][0]["results"]["text"]["text"] += "!"
        with self.assertRaises(RuntimeError):
            repair.run(self.data, changed)
