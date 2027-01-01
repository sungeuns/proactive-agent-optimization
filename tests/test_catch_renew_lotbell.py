"""Disclosure boundaries, missing rules, exact set semantics and recorded timing."""

import copy
import json
import runpy
import tempfile
import unittest
from pathlib import Path

from optional import catch_renew_lotbell as lab
from optional import catch_renew_lotbell_kit as kit
from optional import catch_renew_lotbell_selective as selective
from tools import offerwatch_renew_lotbell as lot
from tools import offerwatch_renew_twinbell_choices as old


class Menu(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = lab.load("grid")
        cls.source = kit.measured(cls.raw, "even")["seller"]
        cls.menu = lot.publish(cls.source, lab.SKUS)

    def test_no_shrink_assumption_or_old_client(self):
        self.assertEqual(
            self.menu,
            {
                "format": "OfferWatch-Lot-1",
                "skus": lab.SKUS,
                "units": [96000, 96000],
                "allowed": ["11", "22"],
            },
        )
        self.assertTrue(lot.choose(self.menu, lab.SKUS, 2, 2, 4000, 388000)["enough"])
        self.assertFalse(lot.choose(self.menu, lab.SKUS, 2, 1, 4000, 292000)["enough"])
        with self.assertRaises(ValueError):
            old.choose(self.menu, lab.SKUS, 2, 1, 4000, 292000)
        legacy = old.publish(self.source["stock"])
        with self.assertRaises(ValueError):
            lot.choose(legacy, lab.SKUS, 2, 1, 4000, 292000)

    def test_every_mask_and_unequal_unit_at_each_threshold(self):
        for mask in range(16):
            allowed = [p for i, p in enumerate(lot.PAIRS) if (1 << i) & mask]
            row = self.menu | {"allowed": allowed, "units": [96000, 101000]}
            for code in lot.PAIRS:
                q, s = map(int, code)
                total = 96000 * q + 101000 * s + 4000
                for delta in (-1, 0, 1):
                    result = lot.choose(row, lab.SKUS, q, s, 4000, total + delta)
                    verdict = (
                        "short"
                        if code not in allowed
                        else "over"
                        if delta < 0
                        else "possible"
                    )
                    self.assertEqual(
                        result,
                        {"total": total, "enough": code in allowed, "verdict": verdict},
                    )

    def test_user_scope_strict(self):
        for bad in (
            {"allowed": None},
            {"allowed": ["12", "11"]},
            {"allowed": ["11", "11"]},
            {"allowed": [11]},
            {"allowed": "11"},
            {"format": "Lot-1"},
            {"skus": list(reversed(lab.SKUS))},
            {"units": [0, 1]},
            {"units": [True, 2]},
            {"user": 1},
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                lot.choose(self.menu | bad, lab.SKUS, 1, 1, 0, 1)
        for params in (
            (3, 1, 0, 1),
            (1, 0, 0, 1),
            (True, 2, 0, 1),
            (1, 1, 0.5, 5),
            (1, 2, 5, -1),
        ):
            with self.assertRaises(ValueError):
                lot.choose(self.menu, lab.SKUS, *params)

    def test_order_of_variation_links_is_not_the_requested_order(self):
        source = copy.deepcopy(self.source)
        source["product"]["variations"].reverse()
        self.assertEqual(lot.publish(source, lab.SKUS), self.menu)
        source["variations"].reverse()
        with self.assertRaises(ValueError):
            lot.publish(source, lab.SKUS)

    def test_tampered_profile(self):
        for bad in (
            {"id": True},
            {"id": 11},
            {"combine_variations": True},
            {"group_of_quantity": 0},
            {"max_quantity": 3},
            {"min_quantity": 1},
            {"max_quantity": "4.00"},
            {"variations": [11, 11]},
            {"variations": [True, 12]},
            {"variations": [12, 13]},
            {"overrides": False},
        ):
            source = copy.deepcopy(self.source)
            source["product"].update(bad)
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                lot.publish(source, lab.SKUS)
        for uid in (11, 0, 10, True):
            source = copy.deepcopy(self.source)
            source["variations"][1]["id"] = uid
            with self.assertRaises(ValueError):
                lot.publish(source, lab.SKUS)
        for maximum in ("", "4", 4):
            source = copy.deepcopy(self.source)
            source["product"]["max_quantity"] = maximum
            self.assertEqual(lot.publish(source, lab.SKUS), self.menu)

    def test_unknown_and_empty(self):
        d = lot.publish(self.source | {"product": None}, lab.SKUS)
        self.assertEqual(
            lot.choose(d, lab.SKUS, 2, 2, 4000, 388000),
            {"verdict": "review", "total": None, "enough": None},
        )
        source = copy.deepcopy(self.source)
        source["stock"]["items"][0]["left"] = 0
        self.assertEqual(lot.publish(source, lab.SKUS)["allowed"], [])
        source["stock"]["relation"] = "shared"
        with self.assertRaises(ValueError):
            lot.publish(source, lab.SKUS)

    def test_local_cart_confirmation(self):
        checks = dict(zip(lot.PAIRS, [196000, None, None, 388000], strict=True))
        trial = {"local": self.source, "checks": checks}
        self.assertEqual(lot.audit(trial, lab.SKUS, 4000)["next"], "shadow")
        changed = trial | {"checks": checks | {"11": 196002, "12": 292000, "22": None}}
        self.assertEqual(
            lot.audit(changed, lab.SKUS, 4000),
            {
                "next": "stop",
                "eligible": 2,
                "differences": [["11", "total"], ["12", "miss"], ["22", "false"]],
            },
        )
        for other in ({}, {"22": 0}, {"11": True}, {"21": "292000"}):
            sample = trial | {"checks": (checks | other) if other else {}}
            with self.assertRaises(ValueError):
                lot.audit(sample, lab.SKUS, 4000)
        trial["local"] = self.source | {"product": None}
        self.assertEqual(lot.audit(trial, lab.SKUS, 4000)["next"], "review")

    def test_read_cli_round_trip_and_duplicate_key(self):
        with tempfile.TemporaryDirectory() as f:
            path = Path(f) / "자료.json"
            path.write_bytes(kit.encode(self.source))
            self.assertEqual(lot.main(["publish", str(path), *lab.SKUS]), self.menu)
            raw = kit.encode(self.menu)
            for invalid in (
                b'{"format":"OfferWatch-Lot-1",' + raw[1:],
                raw + b" " * (65537 - len(raw)),
                raw.replace(b"96000", b"96000.0"),
            ):
                path.write_bytes(invalid)
                with self.assertRaises(ValueError):
                    lot.main(
                        ["choose", str(path), *lab.SKUS, "2", "1", "4000", "292000"]
                    )


class Evidence(unittest.TestCase):
    def test_do_not_probe_when_given_a_complete_menu(self):
        first = selective.load("first")
        matched, stats = selective.inspect(first)
        self.assertEqual(
            (stats["checks"], stats["withoutCart"], stats["unknownStarts"]), (3, 337, 2)
        )
        self.assertTrue(
            all(
                (r["carts"] == [None]) == (req["rule"] != "other")
                for req, r, _, _ in matched
            )
        )
        first["rows"][0]["store"]["carts"][0] = {"cart": 295000}
        with self.assertRaises(ValueError):
            selective.inspect(first)

    def test_do_not_invent_a_price_for_unsupported_policy(self):
        docs = lab.load("first")
        r = next(
            row["store"] for row in docs["rows"] if row["request"]["rule"] == "other"
        )
        self.assertEqual(
            selective.pick.local(r, "seller"), ["unknown", None, None, None]
        )
        self.assertEqual(selective.pick.local(r, "selective"), ["limit", None, None, 0])
        with self.assertRaises(ValueError):
            selective.pick.local(r | {"carts": [None]}, "selective")

    def test_same_public_incompatible_menu(self):
        grid = lab.load("grid")
        first, second = [kit.measured(grid, k) for k in ("even", "open")]
        self.assertEqual(lab.base.signature(first), lab.base.signature(second))
        self.assertEqual(first["seller"]["stock"], second["seller"]["stock"])
        self.assertEqual(
            [c["cart"] for c in first["carts"]], [196000, None, None, 388000]
        )
        self.assertEqual(second["carts"][2]["cart"], 292000)

    def test_saved_alarms(self):
        result = json.loads(lab.OUT.read_text())
        for key in ("grid", "mirror"):
            d = result[key]["all"]
            self.assertEqual(
                (d["requests"], d["falseIf201"], d["lostIfStopAtWarning"]),
                (5112, 792, 304),
            )
        self.assertEqual(result["screens"]["never"], 34)
        self.assertEqual(result["crossed"]["eligible"], 96)
        self.assertEqual(result["screens"]["lanes"][3]["false"], 0)

    def test_reject_wrong_order_amount_and_packet(self):
        for field in ("qty", "amount", "packet"):
            doc = lab.load("first")
            step = doc["rows"][1]
            if field == "qty":
                step["store"]["carts"][0]["qty"] = [1, 2]
            elif field == "amount":
                step["store"]["carts"][0]["cart"] = 4000
            else:
                step["packets"][0]["body"][3] = 4
            with self.assertRaises(ValueError):
                lab.trace(doc)

    def test_local_history_must_preserve_both_skus_and_a_real_change(self):
        demo = runpy.run_path(str(kit.ROOT / "examples/renew-lotbell/pipe_demo.py"))
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for k, buf in kit.engine().items():
                if k in ("history.jsonl", "lot.py", "compare.py"):
                    (root / k).write_bytes(buf)
            self.assertEqual([r[-1] for r in demo["signals"](root)], [0, 3, 3])
            f = root / "history.jsonl"
            rows = [json.loads(s) for s in f.read_bytes().splitlines()]
            rows[2]["seller"] = rows[1]["seller"]
            f.write_text("\n".join(map(json.dumps, rows)))
            with self.assertRaises(RuntimeError):
                demo["signals"](root)


if __name__ == "__main__":
    unittest.main()
