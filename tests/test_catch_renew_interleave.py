import copy
import unittest
from collections import Counter
from unittest.mock import patch

from optional import catch_renew_interleave as v
from tools import offerwatch_renew_postage as postage


class Interleave(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = v.read()
        cls.raw = cls.doc["raw"]
        cls.rows = [r for group in cls.doc["cases"] for r in group]
        cls.primary = {(r["direction"], r["name"]): r for r in cls.raw[0]["runs"]}

    def test_frozen_store_replay(self):
        v.audit(self.doc)
        self.assertEqual(
            self.doc["raw_sha256"],
            "87696ae82209dc353cea0797b87a966eca6b67393ccb8cc90624a61f5e607f05",
        )
        self.assertEqual(
            Counter(c[0] for r in self.rows for c in r["cart"]), {201: 196, 400: 12}
        )
        self.assertEqual(len(self.rows), 52)
        for store in self.raw:
            self.assertEqual(store["end"], [0, 0, 0])
            self.assertEqual(
                Counter(
                    w["events"][0][1] for x in store["runs"] for w in x["writes"][1:]
                ),
                {"price": 26, "fee": 26},
            )
        for block in self.doc["stores"]:
            self.assertEqual(block["published"]["yes"], 8)
            self.assertEqual(block["visible"]["yes"], 14)

    def test_equal_intervals_opposite_merchant_intents(self):
        edit, split = (self.primary["price", k] for k in ("editing", "short"))
        for run in (edit, split):
            self.assertEqual(v.timings(run)["hook_gap_ms"], 343)
            self.assertEqual(
                [q["cart"][-1] for q in run["quotes"]], [99000, 102000, 99000, 99000]
            )
            self.assertEqual(
                [x["events"][0][1:] for x in run["writes"][1:]],
                [["price", 98000], ["fee", 1000]],
            )
            self.assertTrue(v.ground(run)["visible"])
        self.assertFalse(v.ground(edit)["published"])
        self.assertTrue(v.ground(split)["published"])
        hold = v.replay(self.primary["fee", "editing_wait"], "all")
        self.assertTrue(hold["decisions"]["wait1"])
        self.assertFalse(hold["decisions"]["recover"])
        self.assertEqual(self.doc["posthoc"]["duration"]["oracle_both"]["errors"], 8)

    def test_threshold_hold_and_terminal_barriers(self):
        for d in v.DIRECTIONS:
            for name, middle, last, verdict in (
                ("below", 99999, 99000, False),
                ("equal", 100000, 99000, False),
                ("above", 100001, 99000, True),
                ("end_equal", 102000, 100000, True),
                ("end_high", 102000, 100001, False),
                ("held_first", 400, 99000, False),
                ("held_last", 102000, 400, False),
                ("open", 102000, 99000, False),
            ):
                with self.subTest(direction=d, case=name):
                    run = self.primary[d, name]
                    self.assertEqual(run["quotes"][1]["cart"][-1], middle)
                    self.assertEqual(run["quotes"][-1]["cart"][-1], last)
                    for ch in v.CHANNELS:
                        self.assertEqual(
                            v.replay(run, ch)["decisions"]["recover"], verdict
                        )
                    self.assertEqual(v.postage(run, True)["alert"], verdict)
            self.assertTrue(
                v.replay(self.primary[d, "held_first"], "all")["decisions"]["batch"]
            )
            self.assertTrue(
                v.replay(self.primary[d, "open"], "all")["decisions"]["identity_only"]
            )
            self.assertEqual(v.postage(self.primary[d, "open"], True)["status"], "open")

    def test_delivery_reordering_creates_a_price_never_available(self):
        for direction in v.DIRECTIONS:
            run = self.primary[direction, "reverse"]
            self.assertEqual(
                [q["cart"][-1] for q in run["quotes"]], [99000, 96000, 99000, 99000]
            )
            out = v.replay(run, "reversed")["decisions"]
            self.assertTrue(out["fields"])
            self.assertFalse(out["sorted"])
            self.assertFalse(out["stock"])
            late = v.replay(run, "missing_first")["decisions"]
            self.assertTrue(late["sorted"])
            self.assertFalse(late["contiguous"])

    def test_live_probe_after_delayed_event_cannot_use_prior_quote(self):
        run = self.primary["price", "short"]
        self.assertTrue(v.replay(run, "all")["decisions"]["probe"])
        late = v.replay(run, "reversed")
        self.assertFalse(late["decisions"]["probe"])
        self.assertTrue(late["decisions"]["confirmed"])
        self.assertEqual(late["extra_carts"], 1)
        silent = v.replay(run, "silent")
        self.assertFalse(silent["decisions"]["confirmed"])
        self.assertTrue(silent["decisions"]["recover"])
        self.assertFalse(silent["decisions"]["lost_record"])
        self.assertEqual(silent["extra_carts"], 0)

    def test_no_lookahead_for_missing_intermediate_events(self):
        run = self.primary["price", "short"]
        before = v.replay(run, "silent")
        changed = copy.deepcopy(run)
        changed.pop("name")
        changed["quotes"][1] = {}
        changed["writes"][1] = {}
        self.assertEqual(v.replay(changed, "silent"), before)
        changed["quotes"][-1]["history"][1][3][-1] = 1
        after = v.replay(changed, "silent")
        for key in (
            "fields",
            "sorted",
            "confirmed",
            "probe",
            "batch",
            "stock",
            "lost_record",
        ):
            self.assertEqual(before["decisions"][key], after["decisions"][key])
        self.assertFalse(after["decisions"]["recover"])

    def test_all_denominators_and_declaration_failures(self):
        table = self.doc["total"]["published"]["channels"]
        for channel, rows in table.items():
            self.assertEqual(rows["recover"], {"tp": 16, "fp": 0, "fn": 0, "tn": 36})
            self.assertEqual(rows["bad_split"]["fp"], 8)
            self.assertEqual(rows["bad_merge"]["fn"], 8)
            for values in rows.values():
                self.assertEqual(sum(values.values()), 52)
                self.assertEqual(values["tp"] + values["fn"], 16)
                self.assertEqual(values["fp"] + values["tn"], 36)
            if channel in ("silent", "missing_first"):
                self.assertEqual(rows["lost_record"]["fn"], 16)
                self.assertEqual(
                    sum(r["replay"][channel]["unresolved_if_lost"] for r in self.rows),
                    40,
                )
        self.assertEqual(table["all"]["probe"]["fp"], 12)
        self.assertEqual(table["all"]["wait1"]["fn"], 12)

    def test_real_postage_bridge(self):
        for r in self.rows:
            self.assertEqual(r["postage"]["sealed"]["alert"], r["labels"]["published"])
            self.assertEqual(r["postage"]["physical"]["alert"], r["labels"]["visible"])
        observed = []
        original = postage.publish

        def capture(csv):
            observed.append(csv.splitlines()[1:])
            return original(csv)

        with patch.object(postage, "publish", capture):
            for seal in (False, True):
                v.postage(self.primary["price", "editing"], seal)
        self.assertEqual(len(observed[0]), 3)
        self.assertEqual(len(observed[1]), 2)
        self.assertEqual([line.split(",")[3] for line in observed[1]], ["1", "2"])

    def test_mutations_detected(self):
        for name in ("clock", "hook", "cart", "revision", "public", "hold", "cleanup"):
            store = copy.deepcopy(self.raw[0])
            run = store["runs"][0]
            if name == "clock":
                run["writes"][2]["before"] = 0
            elif name == "hook":
                run["writes"][1]["events"][0][2] += 1
            elif name == "cart":
                run["quotes"][1]["cart"][3] += 1
            elif name == "revision":
                run["quotes"][-1]["history"][1][2] = True
            elif name == "public":
                run["quotes"][2]["public"][1] = False
            elif name == "hold":
                run["quotes"][0]["state"][2] = 1
            else:
                store["end"][-1] = 1
            with self.assertRaises(ValueError):
                v.validate(store, 0)
