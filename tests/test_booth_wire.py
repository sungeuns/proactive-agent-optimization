"""Offline checks of the two-offer callback experiment and its persisted grants."""

import copy
import unittest
from collections import Counter, defaultdict

from optional import booth
from optional import booth_wire as wire

CHANNELS = (
    "visible",
    "keep",
    "missing",
    "lost",
    "duplicate",
    "revoked",
    "early",
    "full",
    "blind",
)
MODES = {"across": "single", "zone": "single", "joint": "full", "read": "read"}
CALLS = {"single": 1, "full": 3, "read": 2}
AMOUNTS = {"across": 9944, "zone": 9974, "joint": 9959, "read": 9944}


def expected_replies(coupled, rev):
    # IDs that were dropped before the callback do not produce a receipt.
    if rev == 1:
        return {
            "visible": [True],
            "keep": [True],
            "missing": [None],
            "lost": [None],
            "duplicate": [False, True],
            "revoked": [True],
            "early": [None],
            "full": [True],
            "blind": [not coupled],
        }
    next_receipts = {"keep": [True], "missing": [True], "lost": [True]}
    if coupled:
        next_receipts["blind"] = [False]
    return next_receipts


def visible(coupled, rev):
    if rev == 2:
        return {"missing"}
    issued = {"visible", "keep", "lost", "duplicate", "full"}
    if not coupled:
        issued.add("blind")
    return issued


class CallbackProof(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = wire.load()
        cls.reference = booth.load()

    def test_independent_receipts_carts_and_grant_reopen(self):
        counts = Counter()
        self.assertEqual([s["swap"] for s in self.data["shops"]], [False, True])
        for pos, shop in enumerate(self.data["shops"]):
            lab = self.reference["shops"][pos]
            by_scene = {x["scene"]: x["runs"] for x in lab["cases"]}
            self.assertEqual(shop["versions"], lab["versions"])
            self.assertEqual(len(shop["cases"]), 4)
            jobs = []
            for group, scenes in [
                ("normal", ["across", "zone"]),
                ("coupled", ["joint", "read"]),
            ]:
                coupled = group == "coupled"
                records = [r for r in shop["cases"] if r["group"] == group]
                self.assertEqual(
                    [r["scene"] for r in records], scenes[::-1] if pos else scenes
                )
                spent = set()
                displayed = {}
                for rev, record in enumerate(records, 1):
                    self.assertEqual(record["rev"], rev)
                    scene = record["scene"]
                    full = by_scene[scene]["full"]["rows"]["63122"]["X03"]
                    self.assertEqual(full, [AMOUNTS[scene] - 9703, 0, AMOUNTS[scene]])
                    replies = defaultdict(list)
                    for key, _, _, stop in record["requests"]:
                        self.assertTrue(stop is None or type(stop) is bool)
                        replies[key].append(stop)
                    wanted = expected_replies(coupled, rev)
                    self.assertEqual(set(replies), set(wanted))
                    for key, status in wanted.items():
                        self.assertCountEqual(replies[key], status)
                    counts["requests"] += len(record["requests"])
                    charged = (
                        set(CHANNELS) - {"missing", "early"}
                        if rev == 1
                        else {"missing"}
                    )
                    self.assertEqual(set(record["quotes"]), charged)
                    self.assertFalse(spent.intersection(charged))
                    spent.update(charged)
                    for key, q in record["quotes"].items():
                        jobs.append(q["job"])
                        method = {"full": "full", "blind": "single"}.get(
                            key, MODES[scene]
                        )
                        self.assertEqual(q["mode"], method)
                        self.assertEqual(q["calls"], CALLS[method])
                        self.assertEqual(
                            q["amount"], by_scene[scene][method]["rows"]["63122"]["X03"]
                        )
                        if key == "blind" and coupled:
                            self.assertEqual(q["amount"], [301, 0, 10004])
                            self.assertNotIn(key, record["shown"])
                        else:
                            self.assertEqual(q["amount"], full)
                        counts["carts"] += 1
                        counts["rest"] += q["calls"]
                    shown = visible(coupled, rev)
                    self.assertEqual(set(record["shown"]), shown)
                    counts["displays"] += len(shown)
                    displayed.update(dict.fromkeys(shown, rev))
                    # A reopened table keeps the prior display revision even when its receipt was lost.
                    self.assertEqual(
                        record["state"],
                        [
                            {
                                "id": key,
                                "spent": int(key in spent),
                                "displayed": displayed.get(key, 0),
                                "revoked": int(key == "revoked"),
                            }
                            for key in sorted(CHANNELS)
                        ],
                    )
            self.assertEqual(sorted(jobs), list(range(1, 17)))
        self.assertEqual(
            counts, {"requests": 54, "carts": 32, "rest": 58, "displays": 26}
        )

    def test_absolute_and_relative_clocks(self):
        for shop in self.data["shops"]:
            previous = 0
            for case in shop["cases"]:
                start = case["start"]
                self.assertGreaterEqual(start, previous)
                screen = case["screen"]
                previous = start + screen["last"]
                self.assertEqual(screen["late"], 0)
                self.assertEqual(screen["remaining"], 0)
                self.assertGreaterEqual(screen["last"], 4120)
                self.assertLessEqual(3940, screen["cleared"])
                self.assertLess(screen["cleared"], 4000)
                self.assertLessEqual(screen["maxGap"], 100)
                self.assertGreater(screen["frames"], 40)
                shown = case["shown"]
                for collection in ("runs", "writes"):
                    self.assertCountEqual(
                        [r[0] for r in screen[collection]], shown.keys()
                    )
                last = 0
                by_id = defaultdict(list)
                for key, sent, end, receipt in case["requests"]:
                    self.assertLessEqual(0, sent)
                    self.assertLessEqual(sent, end)
                    self.assertLessEqual(last, end)
                    self.assertLess(end, 4000)
                    last = end
                    by_id[key].append((sent, end, receipt))
                for key, q in case["quotes"].items():
                    # A duplicate may be rejected while the first quote is in flight.
                    req = next(
                        r for r in by_id[key] if key != "duplicate" or r[2] is True
                    )
                    self.assertLessEqual(start + req[0], q["begin"])
                    self.assertLess(q["begin"], q["end"])
                    self.assertLessEqual(q["end"], start + q["returned"])
                    self.assertLessEqual(q["returned"], req[1])
                    if key not in shown:
                        continue
                    first, confirmed = shown[key]
                    self.assertGreaterEqual(confirmed - first, 500)
                    self.assertLess(confirmed, 3940)
                    self.assertLessEqual(confirmed, req[1])
                    _, label, write = next(x for x in screen["writes"] if x[0] == key)
                    _, seen, left, right, frames = next(
                        x for x in screen["runs"] if x[0] == key
                    )
                    self.assertEqual(label, f"{AMOUNTS[case['scene']]:,}원")
                    self.assertEqual(seen, label)
                    self.assertLessEqual(q["returned"], write)
                    self.assertLessEqual(write, min(left, first))
                    self.assertGreaterEqual(right - left, 500)
                    self.assertGreater(frames, 5)
                    self.assertLessEqual(abs(left - first), screen["maxGap"] + 1)
                    self.assertLessEqual(right, screen["cleared"])

    def test_reject_premature_receipt(self):
        altered = copy.deepcopy(self.data)
        case = altered["shops"][0]["cases"][0]
        response = next(x for x in case["requests"] if x[0] == "visible")
        response[2] = case["shown"]["visible"][1] - 1
        case["requests"].sort(key=lambda x: x[2])
        with self.assertRaises(ValueError):
            wire.check(altered)

    def test_reject_expired_quote(self):
        altered = copy.deepcopy(self.data)
        case = altered["shops"][0]["cases"][1]
        quote = case["quotes"]["missing"]
        quote["end"] = case["start"] + 4000
        quote["returned"] = 4000
        with self.assertRaises(ValueError):
            wire.check(altered)

    def test_reject_unrecorded_display_and_bad_ledger(self):
        for field in ("shown", "state", "amount"):
            altered = copy.deepcopy(self.data)
            case = altered["shops"][1]["cases"][1]
            if field == "state":
                lost = next(r for r in case["state"] if r["id"] == "lost")
                lost["displayed"] = 2
            elif field == "amount":
                case["quotes"]["missing"]["amount"][2] += 1
            else:
                first = case["shown"]["missing"][0]
                case["shown"]["missing"][1] = first + 499
            with self.subTest(field=field), self.assertRaises(ValueError):
                wire.check(altered)


if __name__ == "__main__":
    unittest.main()
