"""Audit initial DOM reads, seller observations and the restart boundary."""

import hashlib
import json
import unittest
from collections import Counter
from datetime import datetime, timezone
from unittest.mock import patch

from optional import catch_renew_dropstart_screen as ui

FIRST = "b2bc387d0f36ac028ebdd5bad587dd5ff1addc77c548a60824997b084b5da42a"
EXPECTED = {
    "clean": 105000,
    "edge": 110000,
    "high": 110001,
    "sold": None,
    "change": 110000,
    "cancel": 120000,
    "out": None,
    "fee": 110001,
}


def encoded(obj):
    return (
        json.dumps(
            obj, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ).encode()
        + b"\n"
    )


def iso(ms):
    return (
        datetime.fromtimestamp(ms / 1000, tz=timezone.utc)
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z")
    )


class FirstRecord(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = ui.frozen()
        cls.cases = [c for run in cls.doc["runs"] for c in run["cases"]]
        cls.report = ui.report(cls.doc)

    def test_pins_design(self):
        with patch.object(ui, "PIN", "0" * 64), self.assertRaises(ValueError):
            ui.frozen()
        first = self.doc | {"runs": self.doc["runs"][:1]}
        self.assertEqual(
            hashlib.sha256(
                (
                    json.dumps(first, sort_keys=True, separators=(",", ":")) + "\n"
                ).encode()
            ).hexdigest(),
            FIRST,
        )
        a, b = self.doc["runs"]
        for x, y in zip(a["cases"], reversed(b["cases"]), strict=True):
            self.assertEqual(
                [x[k] for k in ("scene", "fixed", "gap")],
                [y[k] for k in ("scene", "fixed", "gap")],
            )
            self.assertNotEqual(x["restart"], y["restart"])
        cells = Counter(
            (c["scene"], c["fixed"], c["gap"], c["restart"]) for c in self.cases
        )
        self.assertEqual((sum(cells.values()), len(cells)), (60, 60))
        self.assertEqual(
            {s for s, f, _, _ in cells if f}, {"clean", "edge", "high", "sold"}
        )

    def test_carts(self):
        for r in self.doc["runs"]:
            version = 0
            self.assertEqual(tuple(r["modes"]), ui.MODES)
            for c in r["cases"]:
                p = c["plan"]
                version += 1
                self.assertEqual(
                    (p["version"], p["open"] - p["armed"], p["close"] - p["open"]),
                    (version, 500, 620),
                )
                self.assertEqual(c["pre"]["version"], version)
                self.assertTrue(
                    c["pre"]["end"]
                    < p["open"]
                    <= c["check"]["at"]
                    < c["check"]["end"]
                    < p["close"]
                    <= c["post"]["at"]
                )
                self.assertEqual(c["check"]["amount"], EXPECTED[c["scene"]])
                self.assertEqual(
                    bool(c["change"]), c["scene"] in ("cancel", "fee", "out", "change")
                )
                if c["change"]:
                    update = c["change"]
                    self.assertTrue(c["worker"][3]["at"] <= update["armed"] < p["open"])
                    version += 1
                    self.assertEqual(
                        (update["open"], update["close"], update["version"]),
                        (p["open"], p["close"], version),
                    )
                for k in ("pre", "check", "fresh", "post"):
                    q = c[k]
                    active = p["open"] <= q["begin"] < p["close"]
                    want = EXPECTED[c["scene"]] if active else 120000
                    self.assertEqual(
                        (q["at"], q["amount"], q["status"]),
                        (q["begin"], want, 201 if want else 400),
                    )
                    if k != "pre":
                        self.assertEqual(q["version"], version)
                self.assertEqual(c["fresh"]["at"] >= p["close"], c["gap"] == 780)

    def test_sender_and_restore(self):
        for c in self.cases:
            p = c["plan"]
            w = c["worker"]
            q = c["packet"]
            self.assertEqual(q["current"], p["html"])
            self.assertIn("120,000", q["current"])
            self.assertEqual(json.loads(q["basic"]), {"price": 120000})
            dates = {"open": p["open"], "close": p["close"]}
            self.assertEqual(q["dates"], dates)
            self.assertEqual(q["sticker"], dates | {"price": p["price"]})
            total = p["price"] + p["fee"]
            self.assertEqual(
                json.loads(q["json"]),
                dates
                | {
                    "scope": "OW-D/1/guest/KRW",
                    "version": p["version"],
                    "stock": p["stock"],
                    "total": total,
                    "fixed": c["fixed"],
                },
            )
            self.assertEqual(
                q["markup"],
                f'<article data-watch="OW-D/1/guest/KRW" data-version="{p["version"]}">'
                f'<time datetime="{iso(p["open"])}">시작</time><time datetime="{iso(p["close"])}">종료</time>'
                f'<data value="{total}">{total}원</data>'
                f'<data value="{p["stock"]}">{"구매 가능" if p["stock"] else "품절"}</data>'
                f'<data value="{int(c["fixed"])}">{"조건 유지" if c["fixed"] else "변경 가능"}</data></article>',
            )
            start, finish = c["requests"]
            self.assertEqual((start["url"], finish["url"]), ("/plan", "/cart"))
            self.assertEqual(
                (start["bytes"], finish["bytes"]),
                (
                    len(encoded(q)),
                    len(encoded({k: v for k, v in c["fresh"].items() if k != "begin"})),
                ),
            )
            self.assertEqual(
                [m["op"] for m in w],
                ["enroll", "plan", "offline", "failed"]
                + ["failed"] * int(c["restart"])
                + ["alarm", "cart"],
            )
            self.assertTrue(
                p["armed"]
                <= start["at"]
                <= w[1]["at"]
                <= c["cut"]
                <= w[2]["at"]
                <= w[3]["at"]
                < p["open"]
            )
            self.assertEqual(
                w[1]["result"], {"status": "armed", "wake": p["open"] + 20}
            )
            self.assertEqual(w[-2]["wake"], w[1]["result"]["wake"])
            self.assertTrue(
                w[-2]["wake"]
                <= w[-2]["at"]
                <= c["resume"]
                <= c["fresh"]["at"]
                <= c["fresh"]["end"]
                <= finish["at"]
                <= w[-1]["at"]
            )
            self.assertTrue(c["resume"] >= p["open"] + c["gap"])
            for m in w[3:-2]:
                self.assertEqual(m["error"], "ECONNREFUSED")
            self.assertEqual({m["pid"] for m in w[:4]}, {w[0]["pid"]})
            self.assertEqual({m["pid"] for m in w[4:]}, {w[-1]["pid"]})
            self.assertEqual(w[0]["pid"] != w[-1]["pid"], c["restart"])
            if c["restart"]:
                self.assertTrue(
                    w[3]["at"]
                    <= c["killed"]
                    < p["open"]
                    <= w[4]["at"]
                    <= c["restored"]
                    <= w[-2]["at"]
                )
            else:
                self.assertIsNone(c["killed"] or c["restored"])

    def test_add_once_and_dom(self):
        for c in self.cases:
            self.assertFalse(c["errors"])
            records = {}
            p = c["plan"]
            alarm = {"sticker": p["price"]}
            if p["stock"] and p["price"] + p["fee"] <= 110000:
                for m in ("markup", "json", "firm"):
                    if m != "firm" or c["fixed"]:
                        alarm[m] = p["price"] + p["fee"]
            fresh = c["fresh"]
            cart = {
                m: fresh["amount"]
                for m in ui.MODES
                if m not in alarm and fresh["amount"] and fresh["amount"] <= 110000
            }
            for w, u, expected in zip(
                c["worker"][-2:], c["updates"], (alarm, cart), strict=True
            ):
                added = w["result"]["added"]
                self.assertEqual({k: x["amount"] for k, x in added.items()}, expected)
                self.assertEqual(set(u["modes"]), set(added))
                self.assertTrue(w["at"] <= u["at"] <= c["stop"])
                for mode, x in added.items():
                    self.assertNotIn(mode, records)
                    self.assertEqual(x["source"], w["op"])
                    self.assertTrue(p["open"] + 20 <= x["at"] <= w["at"] < p["close"])
                    if w["op"] == "cart":
                        self.assertTrue(0 <= x["at"] - fresh["end"] < 250)
                    records[mode] = (u["at"], x["amount"])
            prev = 0
            for sample in c["samples"]:
                self.assertTrue(prev <= sample["at"] <= c["stop"])
                prev = sample["at"]
                # The first visible value arrived strictly after the JS update
                # in these traces. A tie denotes the earlier frame.
                self.assertEqual(
                    sample["values"],
                    [
                        records[m][1] if m in records and records[m][0] < prev else None
                        for m in ui.MODES
                    ],
                )
            self.assertEqual(
                [ui.first(c, m)[1] for m in ui.MODES],
                [records[m][1] if m in records else None for m in ui.MODES],
            )

    def test_equal_ticks_and_latency(self):
        repeats = []
        latencies = []
        for c in self.cases:
            for a, b in zip(c["samples"], c["samples"][1:]):
                if a["at"] == b["at"]:
                    repeats.append(a["at"])
                    self.assertEqual(a["values"], b["values"])
            if c["fixed"] and ui.truth(c):
                self.assertLess(
                    c["worker"][-2]["result"]["added"]["firm"]["at"], c["resume"]
                )
                delta = ui.first(c, "firm")[0] - c["resume"]
                if delta >= 0:
                    latencies.append(delta)
                    self.assertTrue(c["restart"] and c["gap"] == 80)
        self.assertEqual(len(repeats), 5)
        self.assertEqual(sorted(latencies), [5, 8])

    def test_first_stats(self):
        self.assertEqual((self.report["frames"], self.report["eligible"]), (5043, 30))
        self.assertEqual(
            (self.report["paired_valid"], self.report["paired_simultaneous"]), (20, 12)
        )
        self.assertEqual(
            self.report["paired_other_current_minus_firm_ms"],
            [17, 35, 50, 83, 267, 300, 434, 451],
        )
        rows = self.report["modes"]
        self.assertEqual(rows["current"], rows["dates"])
        self.assertEqual(rows["basic"], rows["dates"])
        self.assertEqual(rows["json"], rows["markup"])
        for m, expected in {
            "current": (20, 0, 0, 10, 5),
            "sticker": (12, 30, 18, 12, 6),
            "json": (24, 18, 6, 24, 12),
            "firm": (24, 0, 0, 18, 9),
        }.items():
            r = rows[m]
            self.assertEqual(
                (
                    *[
                        r["counts"].get(k, 0)
                        for k in ("valid", "ineligible", "wrong_total")
                    ],
                    *r["at_least_100_250_500"][1:],
                ),
                expected,
            )
        self.assertEqual(rows["firm"]["before_resume"], 10)
        self.assertEqual(rows["firm"]["left_ms"], [125, 414.5, 590])

    def test_clock_limits(self):
        r = self.report
        self.assertEqual(r["resume_after_open_at_80_restart"], [173, 202.5, 329])
        self.assertEqual(r["resume_after_open_at_80_no_restart"], [80, 80, 80])
        self.assertEqual(r["fixed_eligible"], 12)
        clocks = r["alarm_clock_ms"]
        self.assertEqual(clocks["30"]["decision_before_open"], 6)
        self.assertEqual(clocks["30"]["counts"], {"valid": 12})
        self.assertEqual(clocks["50"]["counts"], {"valid": 8, "early": 4})
        self.assertEqual(clocks["100"]["counts"], {"valid": 6, "early": 6})
        self.assertEqual(clocks["-100"]["usable_500"], 0)
        for c in self.cases:
            if c["fixed"] and ui.truth(c):
                actual = ui.first(c, "firm")[0]
                self.assertEqual(
                    ui.shift(c, 0), ("valid", c["plan"]["close"] - actual, False)
                )
                if c["restart"]:
                    self.assertEqual(ui.shift(c, 100), ui.shift(c, 0))
