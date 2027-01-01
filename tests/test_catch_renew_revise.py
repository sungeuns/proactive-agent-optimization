"""Offline reproduction only, without a browser or a session bus."""

import json
import unittest
from copy import deepcopy

from optional import catch_renew_revise as study

lab = study.lab
LABELS = {str(i) * 64: key for i, key in enumerate(("blank", "new", "old", "wrong"))}


def screen(changes):
    frames = []
    for t in range(-50, 3251, 50):
        label = str(max((at, key) for at, key in changes if at <= t)[1]) * 64
        if not frames or frames[-1][0] != label:
            frames.append([label, []])
        frames[-1][1].append(t)
    return {"events": [{"at": 100}], "frames": frames}


class Thresholds(unittest.TestCase):
    def test_distinguish_first_100_ms(self):
        for switch, valid in [(850, True), (900, True), (950, False)]:
            row = screen([(-50, 0), (100, 2), (switch, 1), (2900, 0)])
            result = study.pixels(row, LABELS, False)
            self.assertTrue(result["wrong_first_100"])
            self.assertEqual(result["stale"], not valid)
            self.assertEqual(result["correct"], valid)
            self.assertTrue(result["kept"])
            self.assertFalse(result["late"])

    def test_single_stale_sample_and_disjoint_runs(self):
        row = screen(
            [(-50, 0), (100, 2), (950, 0), (1500, 2), (1650, 0), (2200, 2), (2550, 0)]
        )
        stats = study.pixels(row, LABELS, True)
        self.assertEqual(stats["stale_span"], 400)
        self.assertFalse(stats["correct"])
        self.assertFalse(stats["missed"])

    def test_unknown_and_gap_do_not_earn_success(self):
        correct = screen([(-50, 0), (100, 2), (800, 1), (2900, 0)])
        self.assertTrue(study.pixels(correct, LABELS, False)["correct"])
        for mode in ("unknown", "wrong", "gap", "early"):
            row = deepcopy(correct)
            if mode == "unknown":
                row["frames"][1][0] = "4" * 64
            elif mode == "wrong":
                row["frames"][1][0] = "3" * 64
            elif mode == "gap":
                row["frames"][2][1].pop(4)
            else:
                row["frames"][-1][1].pop()
            result = study.pixels(row, LABELS, False)
            self.assertTrue(result["invalid"])
            self.assertFalse(result["correct"])

    def test_one_second_and_final_observation_required(self):
        for start, end, valid in [
            (1850, 2900, True),
            (1900, 2900, False),
            (900, 2850, False),
        ]:
            row = screen([(-50, 0), (100, 2), (800, 0), (start, 1), (end, 0)])
            self.assertEqual(study.pixels(row, LABELS, False)["correct"], valid)

    def test_reject_mismatched_price_stock_and_sku(self):
        signal = lab.view("plain", 2)
        self.assertEqual(lab.verify_terms(signal), "new")
        for idx, wrong in enumerate(("other", True, 0, 1, -9, 85001)):
            bad = signal.copy()
            bad[idx] = wrong
            with self.assertRaises(RuntimeError):
                lab.verify_terms(bad)


class Evidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = json.loads(lab.OUT.read_bytes())
        cls.data = study.verify()

    def test_complete_rotation_and_direct_recount(self):
        total = stale = 0
        for b in self.doc["blocks"]:
            for lane, row in enumerate(b["rows"]):
                total += sum(len(ts) for h, ts in row["frames"])
                stale += any(
                    self.doc["templates"][lane][h] == "old"
                    and any(900 <= t < 2900 for t in ts)
                    for h, ts in row["frames"]
                )
        self.assertEqual(total, 115856)
        self.assertEqual(self.data["overall"]["n"], total)
        self.assertEqual(self.data["overall"]["stale"], stale)
        self.assertEqual(self.data["overall"]["trials"], 512)
        self.assertEqual(self.data["overall"]["invalid"], 0)
        for arms in self.data["by_scene"].values():
            self.assertEqual([r["trials"] for r in arms.values()], [8] * 8)

    def test_old_close_can_cancel_a_new_price(self):
        groups = self.data["by_scene"]
        for scene, loss in [("callback", "dropped"), ("parked", "missed")]:
            entries = groups[scene]
            self.assertEqual(entries["newer_replace"]["callback_on_current"], 8)
            self.assertEqual(entries["newer_replace"][loss], 8)
            self.assertEqual(entries["fenced_replace"]["correct"], 8)
            self.assertEqual(entries["newer_repost"]["correct"], 8)

    def test_repost_does_not_block_old_prices(self):
        for scene in ["stock", "stock_wait", "replay"]:
            entries = self.data["by_scene"][scene]
            self.assertEqual(entries["arrival_repost"]["stale"], 8)
            self.assertEqual(entries["arrival_replace"]["stale"], 8)
            self.assertEqual(entries["newer_replace"]["stale"], 0)

    def test_reads_restore_the_last_price_but_not_perfect_coverage(self):
        entries = self.data["by_scene"]["lost"]
        for method in lab.METHODS:
            current = entries["refresh_" + method]
            seq = entries["fenced_" + method]
            self.assertEqual((current["kept"], seq["kept"]), (8, 0))
            self.assertLess(current["stale_span"], seq["stale_span"])
            self.assertEqual(current["correct"], 0)
            self.assertEqual(current["queries"], 16)

    def test_reject_corrupted_provenance(self):
        for key in ("pins", "rotation", "template"):
            d = deepcopy(self.doc)
            if key == "pins":
                d["pins"].clear()
            elif key == "rotation":
                d["blocks"][0]["rotation"] = 1
            else:
                d["templates"][0].clear()
            with self.assertRaises(ValueError):
                study.audit(d)

    def test_reject_impossible_callbacks_and_future_reads(self):
        for p, e, key in [
            ("newer_replace", 2, "reference"),
            ("refresh_replace", 0, "future"),
            ("newer_repost", 1, "reorder"),
            ("arrival_replace", 1, "price"),
            ("fenced_replace", 1, "state"),
            ("arrival_replace", 0, "ttl"),
        ]:
            r = deepcopy(self.doc["blocks"][1]["rows"][lab.POLICIES.index(p)])
            item = r["events"][e]
            if key == "reference":
                item["calls"][0][3] += 1
            elif key == "future":
                item["read"][1] = lab.view("callback", 2)
            elif key == "reorder":
                item["calls"].reverse()
            elif key == "price":
                item["signal"][-1] += 1
            elif key == "state":
                item["state"][0] = 0
            else:
                item["calls"][0][-1] = 1
            with self.assertRaises(ValueError):
                study.trace("callback", r)

    def test_sensitivity_does_not_change_the_primary_outcome(self):
        for key, expected in (("fenced_replace", 27), ("refresh_replace", 29)):
            data = self.data["by_policy"][key]
            self.assertEqual(data["correct"], 56)
            self.assertEqual(data["no_grace"], expected)
        self.assertEqual(self.data["overall"]["wrong_first_100"], 279)
