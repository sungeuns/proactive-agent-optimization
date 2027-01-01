"""Independent playback from Chromium records, outside the offline score helper."""

import hashlib
import json
import unittest
from collections import Counter
from copy import deepcopy
from datetime import datetime, timezone
from itertools import pairwise
from unittest.mock import patch

from optional import catch_renew_droplease_screen as screen

FIRST = "4c72a712a0240325ba859a18d6b80531606a4630c4fcc8b67a89de241239bfa9"


class Screen(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = screen.frozen()
        cls.cases = [c for r in cls.doc["runs"] for c in r["cases"]]
        cls.stats = screen.report(cls.doc)

    def test_pin_and_coverage(self):
        first = (
            json.dumps(
                self.doc | {"runs": self.doc["runs"][:1]},
                sort_keys=True,
                separators=(",", ":"),
            )
            + "\n"
        ).encode()
        self.assertEqual(hashlib.sha256(first).hexdigest(), FIRST)
        self.assertEqual([r["shop"] for r in self.doc["runs"]], [1, 2])
        for r in self.doc["runs"]:
            self.assertEqual(tuple(r["modes"]), screen.MODES)
        a, b = self.doc["runs"]
        for x, y in zip(a["cases"], reversed(b["cases"]), strict=True):
            self.assertNotEqual(x["restart"], y["restart"])
            self.assertEqual(
                [x[k] for k in ("scene", "span", "breach")],
                [y[k] for k in ("scene", "span", "breach")],
            )
        key = Counter(
            (c["scene"], c["span"], c["breach"], c["restart"]) for c in self.cases
        )
        self.assertEqual((len(key), sum(key.values())), (40, 40))
        with patch.object(screen, "PIN", "0" * 64), self.assertRaises(ValueError):
            screen.frozen()

    def test_worker_and_html(self):
        for c in self.cases:
            self.assertFalse(c["errors"])
            q, f = c["quote"], c["fresh"]
            self.assertEqual((q["amount"], f["version"]), (105000, q["version"] + 1))
            self.assertEqual(c["until"], q["end"] + c["span"])
            self.assertEqual(c["closed"], q["end"] + 1800)
            self.assertEqual(
                c["swap"], {0: 680, 680: 0, 320: 1100, 1100: 320}[c["span"]]
            )
            self.assertEqual(c["change"]["begin"] < c["until"], c["breach"])
            failed = [w for w in c["worker"] if w["op"] == "failed"]
            self.assertEqual(len(failed), 2)
            self.assertTrue(
                all(
                    w["error"] == "ECONNREFUSED" and c["cut"] <= w["at"] < c["resume"]
                    for w in failed
                )
            )
            replies = [w for w in c["worker"] if w["op"] == "received"]
            for sample, w, req, until in zip(
                (q, f), replies, c["requests"], (c["until"], c["closed"]), strict=True
            ):
                stamp = (
                    datetime.fromtimestamp(until / 1000, tz=timezone.utc)
                    .isoformat(timespec="milliseconds")
                    .replace("+00:00", "Z")
                )
                html = f'<time data-ow-total-until datetime="{stamp}">총액 유지</time>'
                self.assertEqual(w["html"], html)
                proof = {
                    k: sample[k] for k in ("version", "amount", "status", "end")
                } | {"until": until, "closed": c["closed"], "scope": "OW-D/1/guest/KRW"}
                self.assertEqual(w["watch"]["offer"], proof)
                size = (
                    len(
                        json.dumps(
                            {"p": proof, "html": html},
                            ensure_ascii=False,
                            separators=(",", ":"),
                        ).encode()
                    )
                    + 1
                )
                self.assertEqual(
                    (req["bytes"], req["version"]), (size, sample["version"])
                )
                self.assertTrue(
                    sample["end"] <= req["at"] <= w["watch"]["seen"] <= w["at"]
                )

    def test_restarts(self):
        loaded = Counter()
        for c in self.cases:
            w = c["worker"]
            self.assertEqual(c["restart"], w[0]["pid"] != w[-1]["pid"])
            for m in w:
                if "html" not in m:
                    continue
                deadline = m["watch"]["offer"]["until"] - 50
                should = (
                    m["watch"]["offer"]["amount"] in (105000, 110000)
                    and m["watch"]["seen"] < deadline
                )
                self.assertEqual(m["answer"]["status"], "show" if should else "hidden")
            if c["restart"]:
                self.assertEqual(w[4]["op"], "loaded")
                self.assertEqual(w[4]["watch"]["offer"], w[1]["watch"]["offer"])
                self.assertEqual(w[4]["html"], w[1]["html"])
                loaded[(c["span"], w[4]["answer"]["status"])] += 1
                self.assertTrue(c["killed"] <= w[4]["at"] <= c["restored"])
                self.assertTrue(any(s["phase"] == "off" for s in c["samples"]))
        self.assertEqual(
            loaded,
            {(0, "hidden"): 4, (320, "hidden"): 4, (680, "show"): 4, (1100, "show"): 8},
        )
        self.assertEqual(self.stats["offline_gap"], [141, 155.5, 174])

    def test_display_and_new_version(self):
        fresh = Counter()
        for c in self.cases:
            screen.check_frames(c)
            expected = {
                "same": 105000,
                "feeEdge": 110000,
                "feeHigh": 110001,
                "sold": None,
            }[c["scene"]]
            observed = c["fresh"]
            self.assertEqual(observed["amount"], expected)
            self.assertEqual(observed["status"], 201 if expected else 400)
            update = c["updates"][-1]
            self.assertEqual(
                (update["kind"], update["version"], update["parsed"]),
                ("fresh", observed["version"], c["closed"]),
            )
            self.assertTrue(
                c["resume"]
                <= observed["begin"]
                <= observed["end"]
                <= update["at"]
                <= c["stop"]
                < c["closed"]
            )
            for s in c["samples"]:
                self.assertEqual(s["values"][6], s["values"][8])
                if s["phase"] == "fresh":
                    shown = expected if expected and expected <= 110000 else None
                    self.assertEqual(s["values"], [shown] * 9)
                    fresh[shown] += 1
                elif s["at"] >= c["resume"]:
                    self.assertIsNone(s["values"][6])
            self.assertEqual(c["samples"][-1]["phase"], "fresh")
        self.assertEqual(sum(fresh.values()), 531)
        self.assertEqual(self.stats["ticks"], 4450)
        self.assertEqual(
            self.stats["reconnect"],
            {
                "fresh_live": 20,
                "fresh_hidden": 20,
                "old_event_ticks_after_resume": 56,
                "zero_term_first_tail_ms": 105,
            },
        )
        self.assertEqual(self.stats["fresh_after_resume"], [21, 41.5, 52])
        self.assertEqual(self.stats["fresh_after_cart"], [10, 27.0, 42])

    def test_normal_masks(self):
        # Independent per-millisecond intersection with a stable merchant board.
        expected = right = wrong = 0
        for c in self.cases:
            if c["breach"]:
                continue
            values = {}
            for a, b in pairwise(c["samples"]):
                values.update(
                    dict.fromkeys(
                        range(a["at"], min(a["at"] + 50, b["at"])), a["values"][6]
                    )
                )
            for t in range(c["cut"], c["resume"]):
                if c["change"]["begin"] <= t < c["change"]["end"]:
                    continue
                want = (c["quote"] if t < c["change"]["begin"] else c["fresh"])[
                    "amount"
                ]
                x = values[t]
                if want and want <= 110000:
                    expected += 1
                    right += int(x == want)
                wrong += int(x is not None and x != want)
        self.assertEqual((expected, right, wrong), (33523, 13292, 0))

    def test_timing_sensitivity(self):
        self.assertEqual(self.stats["positive_unbroken"], 24)
        self.assertEqual(
            self.stats["future_quote_if_slow"],
            {"5": 0, "10": 12, "15": 23, "25": 24, "50": 24},
        )
        lags = self.stats["shift_expiry_only_50ms_guard"]
        self.assertEqual(lags["50"], self.stats["zero_guard"])
        self.assertEqual(
            [x["past_ms"] for x in lags.values()],
            [0, 0, 0, 127, 1284, 3671, 4873, 7287],
        )
        self.assertEqual(
            [x["wrong_ms"] for x in lags.values()], [0, 0, 0, 0, 0, 0, 17, 1560]
        )
        self.assertEqual(lags["50"]["post_ticks"], 0)
        self.assertEqual(lags["250"]["wrong_cases"], 5)
        self.assertEqual(lags["350"]["wrong_cases"], 18)

    def test_reject_shift_and_resurrection(self):
        row = next(x for x in self.cases if x["scene"] == "sold" and x["restart"])
        for key, value in (("phase", "first"), ("values", [105000] * 9), ("at", 0)):
            c = deepcopy(row)
            c["samples"][-1][key] = value
            with self.assertRaises(ValueError):
                screen.check_frames(c)
