import json
import unittest

from optional import catch_bridge_woo as w
from optional import catch_bridge_woo_recheck as r


def first():
    return json.loads(w.FILE.read_bytes())


def second():
    return json.loads(r.FILE.read_bytes())


class BridgeWoo(unittest.TestCase):
    def test_exact_collision_of_visible_offers(self):
        data = first()
        stats = w.verify(data)
        self.assertEqual(
            stats["main"]["1"]["episode"],
            {"known": 18, "slots": 20, "hits": 18, "old": 0, "hold": 2},
        )
        self.assertEqual(stats["main"]["1"]["terms"]["hits"], 4)
        self.assertEqual(stats["main"]["1"]["automatic"]["hits"], 13)
        self.assertEqual(stats["stress"]["1"]["episode"]["hits"], 1)
        paused = [row for row in data["trials"] if row[0] == "pause"]
        self.assertEqual(len(paused), 2)
        activated = []
        for _, flip, a, b in paused:
            self.assertEqual(a["hash"][0], b["hash"][0])
            self.assertNotEqual(a["hash"][1], b["hash"][1])
            u = w.export(b)
            self.assertEqual(u["channel"], "web")
            self.assertEqual(u["offers"][flip]["episode"], "E2")
            self.assertEqual(u["offers"][1 - flip]["episode"], "E1")
            activated.append(u["offers"][flip]["sku"])
        self.assertEqual(activated, list(w.SKUS))
        self.assertEqual(paused[0][3]["hash"][0], paused[1][3]["hash"][0])

    def test_orders_must_be_zero(self):
        state = first()
        state["before"]["orders"] = state["after"]["orders"] = 1
        with self.assertRaises(ValueError):
            w.verify(state)

    def test_reject_invalid_basket_and_bad_date(self):
        for bad in ("hold", "html", "time", "missing", "stock"):
            state = first()
            row = state["trials"][0][3]["items"][0]
            if bad == "hold":
                row["cart"]["fee"] = 0
            elif bad == "html":
                row["html"] = row["html"].replace("95,000", "97,000")
            elif bad == "time":
                row["ld"][2] = row["ld"][3]
            elif bad == "missing":
                row["field"]["episode"] = ""
            else:
                row["batch"][1] = 0
            with self.assertRaises(ValueError):
                w.verify(state)

    def test_no_cart_when_permission_removed(self):
        no = [t for t in first()["trials"] if t[0] == "withdrawn"]
        self.assertEqual(len(no), 2)
        for key in w.MODES:
            self.assertEqual(w.tally(no, key, 2)["slots"], 0)

    def test_stopped_cannot_be_published_as_active(self):
        for name, flip, a, b in first()["trials"]:
            if name in ("stock", "stopped", "missing_id"):
                with self.assertRaises(ValueError):
                    w.export(b)
            if name in ("extend", "shorten", "correction", "reprice"):
                self.assertEqual(w.tally([(name, flip, a, b)], "episode", 2)["old"], 0)

    def test_exact_signal_bounds(self):
        self.assertEqual(
            {key: x["best"] for key, x in r.ceiling(first()).items()},
            {"native": 11, "counter": 16, "seller": 18},
        )

    def test_cached_paths_do_not_see_origin(self):
        def fail():
            raise AssertionError("unreported lookup")

        for mode in ("cached", "absent", "conflict", "capacity", "abstain"):
            self.assertEqual(r.decide(mode, ([1], False, False), fail), (False, 1))
        self.assertEqual(
            r.decide("capacity", ([0, 1], False, False), lambda: ([1], False, True)),
            (True, 1),
        )
        self.assertEqual(
            r.decide("abstain", ([0, 1], False, False), lambda: ([1], False, True)),
            (True, None),
        )

    def test_recheck_and_shared_mistakes(self):
        data = second()
        table = r.verify(data)["policies"]
        self.assertEqual(table["all"]["repaired"]["hits"], 10)
        self.assertEqual(
            table["all"]["unrepaired"], {**table["cached"]["unrepaired"], "extra": 6}
        )
        self.assertEqual(table["all"]["all"]["extra"], 24)
        data["rows"][0][-1]["items"][0]["auto"][1] += 1
        with self.assertRaises(ValueError):
            r.verify(data)
