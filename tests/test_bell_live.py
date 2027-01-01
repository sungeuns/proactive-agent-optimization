"""The public notice, personal cart, screen and local replay must all agree."""

import json
import unittest
from copy import deepcopy

from optional import bell_check, bell_live, bell_offset
from tools import bell_page


class Evidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = [json.loads(bell_live.path(i).read_bytes()) for i in range(4)]

    def test_exact_public_pair_and_bounded_cart(self):
        for i, data in enumerate(self.data):
            with self.subTest(i=i):
                rows = bell_check.verify(data, i)["agents"]
                self.assertEqual(set(rows), set(bell_live.arms(i)))
                self.assertEqual(rows["amount"]["carts"], 4)
                self.assertEqual(rows["notice"]["carts"], 4)
                self.assertEqual(rows["extra"]["carts"], 5)
                self.assertEqual(rows["notice"]["events"], rows["amount"]["events"])
                for k, v in rows.items():
                    self.assertLessEqual(v["carts"], 6 if k == "extra" else 4)
                    self.assertEqual(v["requests"], 3 * v["carts"] + v["pages"])
                    self.assertLessEqual(v["max_gap"], 100)
                if i >= 2:
                    self.assertEqual(rows["echo"]["events"], 8)
                    self.assertEqual(rows["echo"]["carts"], 4)

    def test_changes_are_not_private_confirmation(self):
        for method in ("notice", "amount", "page7", "retry60"):
            trial = deepcopy(self.data[0])
            with self.subTest(method=method), self.assertRaises(ValueError):
                entries = trial["lanes"][method]["ticks"]
                hit = next(t for t in entries if t["reply"]["alerts"])
                hit["reply"]["traffic"].pop()
                bell_check.verify(trial)

    def test_cannot_change_event_contents(self):
        for which in (
            "clock",
            "grant",
            "cart",
            "message",
            "sale",
            "sku",
            "packet",
            "stale",
            "shift",
        ):
            trial = deepcopy(self.data[2])
            event = trial["public"][3]
            replay = trial["lanes"]["echo"]["ticks"]
            if which == "clock":
                event["total"]["ready"] += 1
            elif which == "grant":
                trial["starts"]["amount"]["limit"] = 1
            elif which == "cart":
                trial["lanes"]["lost"]["ticks"][0]["reply"]["spent"] = 2
            elif which == "message":
                event["notice"]["total"] = 102200
            elif which == "sale":
                trial["changes"][2]["actual"]["fee"] = 1
            elif which == "sku":
                trial["lanes"]["amount"]["ticks"][2]["reply"]["alerts"][0]["sku"] = "X"
            elif which == "packet":
                replay.pop(2)
            elif which == "stale":
                replay[3]["message"]["ready"] += 1
            else:
                replay[3]["due"] += 500
            with self.subTest(which=which), self.assertRaises(ValueError):
                bell_check.verify(trial, 2)

    def test_measured_clock_is_not_a_forecast(self):
        rows = bell_offset.run()["rows"]
        self.assertEqual(len(rows), 168)
        self.assertEqual(sum(r[2] for r in rows), 4440)
        for _, mode, p, _, wins, carts, extras in rows:
            self.assertTrue(0 <= wins <= p)
            self.assertTrue(p <= carts <= 4 * p)
            self.assertTrue(0 <= extras <= 120)
            if mode == "recover":
                self.assertEqual(extras, 0)
        for i, data in enumerate(self.data):
            direct = bell_offset.replay(data, "recover", 30, 30, 1000)
            echo = bell_offset.replay(data, "echo", 30, 30, 1000)
            self.assertEqual(direct[0], int(i in (0, 2)))
            self.assertEqual(echo, [1, 4, 4])

    def test_self_contained_comparison(self):
        page = bell_page.render()
        self.assertEqual(bell_page.DEST.read_bytes(), page)
        self.assertNotIn(b"/* DATA */", page)
        self.assertNotIn(b"/* APP */", page)
        self.assertIn(b"connect-src 'none'", page)
        self.assertNotIn(b"<script src=", page)
