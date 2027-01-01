"""Independent byte accounting and tamper checks on pinned local screen evidence."""

import hashlib
import struct
import unittest
from collections import Counter
from copy import deepcopy
from unittest.mock import Mock, patch

from optional import lantern_latch_pulse_pace_direct as screen

ARMS = ("current_html", "current_json", "compact", "direct")
SKUS = ("SKU0000", "SKU0001")
BLOCKED = {
    "rise_before_cart": "held",
    "out_of_stock": "held",
    "denied": "denied",
    "withdrawn": "withdrawn",
    "expired": "expired",
}


def price_bytes(total):
    # All observed KRW totals use exactly three ULEB128 octets.
    if not 2**14 <= total < 2**21:
        raise ValueError("Unexpected price width")
    return bytes((128 | (total & 127), 128 | ((total >> 7) & 127), total >> 14))


class DirectScreens(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.object(screen.run, "measure", side_effect=AssertionError):
            cls.doc = screen.read()
            cls.result = screen.grade(cls.doc)
        cls.cases = {r["case"]: r["steps"] for r in cls.doc["cases"]}

    def test_messages_rebuilt_from_edits_without_the_production_codec(self):
        counts = Counter()
        for steps in self.cases.values():
            self.assertEqual(len(steps), 4)
            previous = ()
            for t, step in enumerate(steps, 1):
                edit = step["edit"][1]
                prices = [sum(edit["items"][k][:2]) for k in SKUS]
                timing = struct.pack(">QQ", edit["at"] // 1000 * 1000, edit["until"])
                snapshot = (
                    timing + b"T" + bytes([t]) + b"".join(map(price_bytes, prices))
                )
                messages = {"compact": snapshot}
                if t == 1:
                    messages["direct"] = snapshot
                else:
                    drops = [i for i in range(2) if previous[i] > prices[i]]
                    if drops:
                        change = b"".join(
                            bytes([i])
                            + price_bytes(prices[i])
                            + price_bytes(previous[i])
                            for i in drops
                        )
                        messages["direct"] = (
                            timing + b"R" + bytes([t, len(drops)]) + change
                        )
                self.assertEqual(
                    set(step["sync"]),
                    {"current_html", "current_json"} | messages.keys(),
                )
                for arm, raw in messages.items():
                    record = step["sync"][arm]
                    self.assertEqual(record["sha256"], hashlib.sha256(raw).hexdigest())
                    self.assertEqual(record["raw"], len(raw))
                    self.assertGreater(record["gzip"], len(raw))
                    if t > 1:
                        counts[arm, "messages"] += 1
                        counts[arm, "body"] += len(raw)
                    else:
                        counts[arm, "initial"] += len(raw)
                previous = prices
        for arm, values in {
            "direct": (25, 671, 408),
            "compact": (51, 1224, 408),
        }.items():
            for k, expected in zip(
                ("messages", "body", "initial"), values, strict=True
            ):
                self.assertEqual(counts[arm, k], expected)
                self.assertEqual(self.result["arms"][arm][k], expected)

    def test_counts_coverage_and_controls(self):
        self.assertEqual(len(self.cases), 17)
        self.assertEqual(self.doc["before"], {"orders": 0, "sessions": 1})
        self.assertEqual(self.doc["before"], self.doc["after"])
        self.assertEqual(
            [
                self.result[k]
                for k in ("states", "carts", "calls", "max_gap", "duration")
            ],
            [68, 102, 48, 34, [545, 564]],
        )
        for arm, expected in zip(
            ARMS,
            (
                (51, 12575, 9474, 12738),
                (51, 2579, 2579, 5843),
                (51, 1224, 1224, 4488),
                (25, 671, 671, 2271),
            ),
            strict=True,
        ):
            row = self.result["arms"][arm]
            self.assertEqual(
                tuple(row[k] for k in ("messages", "raw", "body", "with64")), expected
            )
            self.assertEqual(
                (row["frames"], row["candidates"], row["calls"]), (3164, 20, 12)
            )
            for k in ("eligible", "correct_start", "single", "appearances"):
                self.assertEqual(row[k], 15)
            self.assertEqual((row["controls"], row["silent"]), (87, 87))
            for k in (
                "missed",
                "wrong",
                "unwanted",
                "unrequested",
                "duplicates",
                "short",
                "late",
                "unknown",
            ):
                self.assertEqual(row[k], 0)

    def test_independent_eligibility_and_silent_frames(self):
        eligible = set()
        silent = skipped = 0
        for name, steps in self.cases.items():
            previous = steps[0]["edit"][1]["items"]
            for t, step in enumerate(steps[1:], 2):
                current = step["edit"][1]["items"]
                cards = []
                for sku in SKUS:
                    total = sum(current[sku][:2])
                    cart = step["carts"][sku][1]
                    if (
                        sum(previous[sku][:2]) > 100000 >= total
                        and cart["stock"]
                        and cart["total"] == total
                        and name not in ("denied", "withdrawn", "expired")
                    ):
                        eligible.add((name, t, sku))
                        cards.append([sku, total, t])
                previous = current
                for arm, panel in step["screens"].items():
                    labels = {sample[1] for sample in panel["samples"]} - {"blank"}
                    self.assertEqual(
                        labels,
                        {",".join(f"{k}={v}" for k, v, _ in cards)} if cards else set(),
                    )
                    self.assertEqual(len(panel["notify"]), int(bool(cards)))
                    if arm not in step["sync"]:
                        self.assertEqual(arm, "direct")
                        self.assertEqual(set(panel), {"notify", "samples", "screen"})
                        self.assertFalse(cards)
                        skipped += 1
                        silent += len(panel["samples"])
                        continue
                    self.assertEqual(panel["first"][1]["cards"], cards)
                    self.assertEqual(panel["retry"][1]["cards"], [])
                    if name in BLOCKED and t == 4:
                        self.assertTrue(step["sync"][arm]["reply"]["pending"])
                        self.assertEqual(panel["first"][1]["status"], BLOCKED[name])
        self.assertEqual((len(eligible), skipped, silent), (15, 26, 1641))
        self.assertEqual(
            {(t, k) for name, t, k in eligible if name == "too_early"},
            {(2, SKUS[0]), (4, SKUS[0]), (4, SKUS[1])},
        )
        self.assertIn(("return", 4, SKUS[0]), eligible)

    def test_tampered_pin_and_proofs_fail_closed(self):
        for raw in (screen.FILE.read_bytes() + b" ", b'{"cases":[],"cases":[]}', b"{"):
            source = Mock()
            source.read_bytes.return_value = raw
            with patch.object(screen, "FILE", source), self.assertRaises(ValueError):
                screen.read()
        for path, value in (
            ((0, "sync", "compact", "raw"), 0),
            ((1, "sync", "direct", "sha256"), "0" * 64),
            ((1, "sync", "direct", "gzip"), 1),
            ((1, "sync", "direct", "reply", "pending", SKUS[0], "origin"), 1),
            ((1, "sync", "direct", "reply", "may_display"), True),
            ((1, "carts", SKUS[0], 1, "total"), 100000),
            ((1, "deadline"), 10**15),
            ((1, "screens", "direct", "notify", 0, "id"), 0),
            ((1, "screens", "direct", "retry", 1, "cards"), [[SKUS[0], 99000, 2]]),
            ((2, "screens", "direct", "samples", 1, 1), "SKU0000=99000"),
            ((2, "screens", "direct", "notify"), [{}]),
            ((2, "sync", "direct"), {}),
        ):
            first = deepcopy(self.doc["cases"][0])
            target = first["steps"]
            for key in path[:-1]:
                target = target[key]
            target[path[-1]] = value
            doc = self.doc | {"cases": [first, *self.doc["cases"][1:]]}
            with self.subTest(path=path), self.assertRaises(ValueError):
                screen.grade(doc)
        changed = self.doc["sources"] | {
            "tools/lantern_latch_pulse_pace_direct.py": "0" * 64
        }
        with self.assertRaises(ValueError):
            screen.grade(self.doc | {"sources": changed})

    def test_wrong_display_loses_credit_even_with_a_valid_cart_and_call(self):
        doc = deepcopy(self.doc)
        samples = doc["cases"][0]["steps"][1]["screens"]["direct"]["samples"]
        for sample in samples:
            if sample[1] != "blank":
                sample[1] = "SKU0000=100000"
        result = screen.grade(doc)["arms"]
        self.assertEqual(
            (
                result["direct"]["wrong"],
                result["direct"]["single"],
                result["direct"]["missed"],
            ),
            (1, 14, 1),
        )
        self.assertEqual(result["compact"]["single"], 15)
