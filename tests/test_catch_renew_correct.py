"""Check the measured upper bounds, selective closure and retransmission evidence."""

import json
from copy import deepcopy
from unittest import TestCase

from optional import catch_renew_correct as proof
from optional import catch_renew_correct_live as live


def page(at=100, end=110):
    return {
        "v": 1,
        "at": at,
        "next": None,
        "more": False,
        "items": [[10, "CL-01", 120000, 95000, 5000, True, 95000, 100, end]],
    }


class Correction(TestCase):
    def test_receiver_rejects_gaps_and_ambiguity(self):
        active = page()
        for content in (
            live.encode(1, []),
            live.encode(3, []),
            live.encode(2, {}),
            live.encode(2, [[10, 0], [10, 105]]),
            live.encode(2, [[10, 115]]),
            live.encode(2, [[10, False]]),
            live.encode(2, [[10, 100.3]]),
            live.encode(2, [[9, 0], [8, 0]]),
            live.encode(2, [])[:-1],
        ):
            with self.assertRaises(ValueError):
                live.action("delta", active, content, 101000)

    def test_delivery_delay_cannot_extend_or_resurrect(self):
        for kind in ("full", "delta", "full80", "retry80", "retry500"):
            for end, target in ((105, 105), (110, None), (115, None)):
                encoded = live.frame(kind, 2, page(), page(at=101, end=end))
                self.assertEqual(live.action(kind, page(), encoded, 101001), target)
                if end == 105:
                    self.assertEqual(live.action(kind, page(), encoded, 105000), 0)

    def test_delta_keeps_local_scope(self):
        self.assertIsNone(
            live.action("delta", page(), live.encode(2, [[11, 0]]), 101000)
        )
        new = page(101)
        new["items"][0][4] += 1
        self.assertEqual(live.frame("delta", 2, page(), new), live.encode(2, [[10, 0]]))
        for kind in ("total", "full", "delta"):
            frame = live.frame(kind, 2, page(), new)
            self.assertEqual(live.action(kind, page(), frame, 101001), 0)
        # A price reduction also supersedes the displayed amount.
        new["items"][0][4] -= 2
        self.assertEqual(
            live.action("total", page(), live.frame("total", 2, page(), new), 101001), 0
        )

    def test_reconstruct_screens_and_browser_rows(self):
        data = proof.digest()
        self.assertEqual(data, json.loads(proof.OUT.read_bytes()))
        self.assertEqual(proof.export(data), proof.PUBLIC.read_text())
        self.assertEqual(len(data["rows"]), 12)
        totals = data["totals"]
        self.assertEqual(
            [totals[k]["timely_and_retained"] for k in live.LANES],
            [4, 6, 8, 10, 12, 12],
        )
        self.assertEqual({v["initial_300ms"] for v in totals.values()}, {12})
        self.assertEqual([totals[k]["bytes"] for k in ("full", "delta")], [1636, 258])
        self.assertEqual(totals["delta"]["median_first_blank_ms"], 16.5)
        self.assertEqual(totals["fixed"]["median_first_blank_ms"], 2161.5)
        self.assertEqual(totals["delta"]["median_from_request_ms"], 638)
        self.assertEqual(totals["fixed"]["median_from_request_ms"], 2786)
        for row in data["rows"]:
            full, delta = (row["lanes"][k] for k in ("full", "delta"))
            for v in (full, delta):
                self.assertLess(v["last"], v["blank"])
                self.assertFalse(v["reappeared"])
                if row["case"] in proof.IMMEDIATE:
                    self.assertLessEqual(v["blank"], 150)
                else:
                    self.assertLessEqual(v["blank"], row["valid"])
                    self.assertGreaterEqual(v["last"], row["valid"] - 300)

    def test_replay_requires_both_sides_of_loss(self):
        r = proof.digest()["retry"]
        self.assertEqual(len(r["rows"]), 6)
        t = r["totals"]
        self.assertEqual([t[k]["blank_150ms"] for k in live.RETRY], [3, 0, 3, 3, 3, 0])
        self.assertEqual(
            [t[k]["timely_and_retained"] for k in live.RETRY], [6, 2, 3, 6, 6, 3]
        )
        self.assertEqual(t["retry80"]["extra_bytes"], 129)
        self.assertEqual(t["full80"]["extra_bytes"], 818)
        self.assertEqual(t["retry80"]["median_from_save_ms"], 107)
        self.assertEqual(t["retry80"]["median_first_blank_ms"], 91)
        for row in r["rows"]:
            self.assertEqual(
                row["command_to_save_ms"] + row["save_to_publish_ms"], row["publish_ms"]
            )

    def test_reject_mismatched_save_packet_and_handle(self):
        source = proof.raw("retry")
        for key in ("ticket", "packet", "price", "timer", "save", "too_soon", "wrong"):
            data = deepcopy(source)
            row = data["rows"][0]
            log = row["logs"]["retry80"]
            if key == "ticket":
                log["closed"][2] += 1
            elif key == "packet":
                log["events"][1][1] = live.encode(2, []).decode()
            elif key == "price":
                row["saves"][1][1]["items"][0][4] -= 1
            elif key == "timer":
                log["plan"][1] = None
            elif key == "save":
                row["save_calls"][1] = row["changes"][1][0] - 1
            elif key == "too_soon":
                log["events"][1][0] = row["saves"][1][0][0] + 79
            else:
                row["frames"][50][2] = "W" * 6
            with self.subTest(key=key), self.assertRaises(ValueError):
                proof.audit("retry", data)

    def test_blank_sample_alone_does_not_prove_withdrawal(self):
        row = proof.raw("first")["rows"][0]
        t = row["saves"][1][0][0]
        i = live.LANES.index("delta")
        normal = proof.bounds(row, i, "delta", t)
        # Inject a later occurrence of the old price after a confirmed blank.
        row["frames"][-3][2] = "." * i + "A"
        replay = proof.bounds(row, i, "delta", t)
        self.assertTrue(replay["reappeared"])
        self.assertGreater(replay["blank"], normal["blank"])
