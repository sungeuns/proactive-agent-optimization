"""Compare the one-check screen log with the predeclared three-observation paths."""

import json
import unittest
from collections import Counter
from itertools import pairwise

from tests.test_stamp_screen import MARKET, ROOT, digest, unique

MODES = (
    "price",
    "wait",
    "move",
    "free",
    "feeSafe",
    "feePossible",
    "totalSafe",
    "totalPossible",
    "totalJSON",
    "full",
)
CASES = {
    "gain": (10000, (10001, 10000, 9999)),
    "under": (9999, (10001, 10000, 9999)),
    "paid": (10000, (10001, 10001, 10001)),
    "late": (10000, (10002, 10001, 10000)),
    "early": (10000, (9999, 10000, 10001)),
}
FIRST, LAST = 1, 3
GRID = 500
VIEWS = (
    ("first", "firstScreens", "firstStart", FIRST),
    ("recovered", "screens", "start", LAST),
)


def catalog(swapped, tick):
    # Order by SKU; the second store swaps assignments, not the row order.
    roles = (
        ("paid", "never", "flash", "late", "deep", "restock", "gain", "price")
        if swapped
        else ("gain", "price", "late", "flash", "restock", "deep", "paid", "never")
    )
    unit = {"late": 9701, "flash": 9725, "deep": 9750, "never": 9999}
    if tick == 2:
        unit["price"] = 9699
    rows = []
    for i, role in enumerate(roles, 34):
        absent = role == "restock" and tick == 1
        member = role in ("late", "flash", "gain", "restock")
        prices = [None, None] if absent else [str(unit.get(role, 9700)), "11000"]
        rows.append([f"X{i}", *prices, member])
    return {
        "items": rows,
        "zones": {"63122": [301, 301 - tick, 20000], "default": [301, 301, 20000]},
    }


def offers(case):
    tracks = {}
    for _, _, sample in case["samples"]:
        ordinary, member, _ = sample["zones"]["63122"]
        for sku, raw, _, discount in sample["items"]:
            pair = (
                (None, None)
                if raw is None
                else (int(raw), member if discount else ordinary)
            )
            tracks.setdefault(sku, []).append(pair)
    return tracks


def ceiling(amount):
    return -(-amount // GRID) * GRID


def publication(case, tracks, rev, mode):
    at = case["samples"][rev - 1][0]
    until = case["until"]
    original = mode in ("price", "wait", "move", "full")
    kind = {
        "price": "P",
        "wait": "P",
        "move": "S",
        "full": "F",
        "free": "Z",
        "feeSafe": "F",
        "feePossible": "F",
    }.get(mode, "T")
    step = 1 if mode == "free" else GRID
    version = "stamp-1" if original else "rung-1"
    field = {
        "P": "",
        "S": " LastFeeChange",
        "F": " Shipping" if original else " ShippingUpper",
        "Z": " IsFree",
        "T": " DeliveredUpper",
    }[kind]
    data = []
    for sku, track in tracks.items():
        price, fee = track[rev - 1]
        row = [sku, price]
        if kind == "S":
            changed = [
                t
                for t, (prev, cur) in enumerate(pairwise(track[:rev]), 2)
                if prev[1] != cur[1]
            ]
            row.append(max(changed, default=1))
        elif mode == "full":
            row.append(fee)
        elif not original:
            if fee is None:
                row.append(None)
            elif kind == "Z":
                row.append(int(fee == 0))
            else:
                row.append(ceiling(fee if kind == "F" else price + fee))
        data.append(row)
    if mode == "totalJSON":
        return json.dumps(
            [version, kind, MARKET, rev, at, until, data, step], separators=(",", ":")
        )
    header = f"{version} {kind} shop day KRW special {rev} {at} {until}"
    if not original:
        header += f" {step}"
    lines = [" ".join("-" if n is None else str(n) for n in row) for row in data]
    return "<pre>" + "<br>".join([header, "Item Price" + field, *lines]) + "</pre>"


def requested(mode, track, budget):
    """A device can spend its sole check at only one of the two visible rounds."""
    for rev in (FIRST, LAST):
        unit, fee = track[rev - 1]
        if unit is None or unit > budget:
            continue
        total = unit + fee
        if mode in (
            "feeSafe",
            "feePossible",
            "totalSafe",
            "totalPossible",
            "totalJSON",
        ):
            # Enumerate plausible receipts under the ceiling rather than
            # copying the production interval endpoint formulas.
            freight = mode.startswith("fee")
            shown = ceiling(fee if freight else total)
            end = shown if freight else shown - unit
            feasible = [
                unit + f
                for f in range(max(0, end - GRID), end + 1)
                if ceiling(f if freight else unit + f) == shown
            ]
            candidate = min(feasible) if mode.endswith("Possible") else max(feasible)
            ask = candidate <= budget
        else:
            moved = track[0][0] != unit or len({f for _, f in track}) > 1
            ask = {
                "price": True,
                "wait": rev == LAST,
                "move": rev == LAST and moved,
                "free": fee == 0,
                "full": total <= budget,
            }[mode]
        if ask:
            return rev
    return None


class RungScreen(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads(
            (ROOT / "results/measured/rung-screen-held.json").read_bytes(),
            object_pairs_hook=unique,
        )
        cls.stores = cls.data["stores"]
        cls.cases = [c for shop in cls.stores for c in shop["cases"]]

    def ordered(self, *values):
        self.assertTrue(all(type(v) is int for v in values))
        self.assertEqual(list(values), sorted(values))

    def test_two_stores_reversed_order_fixed_budgets_and_timing(self):
        self.assertEqual(self.data["plan"], digest("rung-screen-plan.ko.md"))
        self.assertEqual(self.data["main"], digest("rung-plan.ko.md"))
        self.assertEqual(self.data["hold"], digest("rung-hold.ko.md"))
        self.assertEqual([s["swapped"] for s in self.stores], [False, True])
        prior = 0
        for shop in self.stores:
            swapped = shop["swapped"]
            self.assertEqual(shop["orders"], 0)
            self.assertTrue(shop["browser"] and shop["versions"]["woocommerce"])
            roles = list(CASES)
            ids = (
                {"gain": "X40", "paid": "X34", "late": "X37"}
                if swapped
                else {"gain": "X34", "paid": "X40", "late": "X36"}
            )
            self.assertEqual(
                [c["role"] for c in shop["cases"]], roles[::-1] if swapped else roles
            )
            for c in shop["cases"]:
                key = c["role"]
                self.assertEqual(c["item"], ids.get(key, ids["gain"]))
                self.assertEqual(c["budget"], CASES[key][0])
                self.assertEqual(tuple(c["methods"]), MODES[::-1] if swapped else MODES)
                self.assertEqual(c["until"] - c["start"], 2500)
                a, b, d = c["samples"]
                x, y, z = (v["built"] for v in c["messages"])
                for name in ("first", "recovered", "replay"):
                    devices = c[name]["devices"]
                    self.assertEqual(len(devices), len(MODES))
                    for v in devices:
                        self.ordered(
                            c[name]["start"],
                            v["started"],
                            v["finished"],
                            c["until"] - 1,
                        )
                self.ordered(
                    prior,
                    a[0],
                    a[1],
                    c["until"] - 10000,
                    x,
                    c["firstStart"],
                    c["first"]["start"],
                    max(v["finished"] for v in c["first"]["devices"]),
                    b[0],
                    b[1],
                    d[0],
                    d[1],
                    y,
                    z,
                    c["start"] - 101,
                    c["start"],
                    c["recovered"]["start"],
                    max(v["finished"] for v in c["recovered"]["devices"]),
                    c["replay"]["start"],
                )
                self.assertLess(c["until"] - a[0], 30000)
                last_frame = c["firstStart"] + max(v["last"] for v in c["firstScreens"])
                self.ordered(
                    max(v["finished"] for v in c["first"]["devices"]),
                    c["firstStart"] + 2499,
                    c["firstStart"] + 2620,
                    last_frame,
                    c["advanced"],
                    b[0],
                    c["start"],
                )
                prior = c["start"] + max(v["last"] for v in c["screens"])

    def test_all_three_publications_for_every_sku_and_mode(self):
        for s in self.stores:
            for c in s["cases"]:
                tracks = offers(c)
                totals = tuple(p + f for p, f in tracks[c["item"]])
                self.assertEqual(totals, CASES[c["role"]][1])
                for i, (_, _, sample) in enumerate(c["samples"]):
                    tick = 2 - i if c["role"] == "early" else i
                    self.assertEqual(sample, catalog(s["swapped"], tick))
                    docs = {m: publication(c, tracks, i + 1, m) for m in MODES}
                    self.assertEqual(c["messages"][i]["docs"], docs)

    def test_receipts_one_attempt_even_after_overage_and_no_replay_effects(self):
        totals = Counter()
        for c in self.cases:
            item, deadline, budget = c["item"], c["until"], c["budget"]
            track = offers(c)[item]
            chosen = {mode: requested(mode, track, budget) for mode in MODES}
            self.assertEqual(len(c["carts"]), 2)
            for j, (stage, _, _, rev) in enumerate(VIEWS):
                wanted = {m for m in MODES if chosen[m] == rev}
                self.assertEqual(set(c["carts"][j]), wanted)
                for i, m in enumerate(c["methods"]):
                    v = c[stage]["devices"][i]
                    if rev == LAST and chosen[m] == FIRST:
                        self.assertEqual(
                            (v["outcome"], v["events"], v["writes"]), ("closed", [], [])
                        )
                        continue
                    ask = m in wanted
                    writes = v["writes"]
                    self.assertEqual(len(writes), 1 + int(ask))
                    self.assertEqual(
                        writes[0],
                        {
                            "at": writes[0]["at"],
                            "spent": int(ask),
                            "rev": rev,
                            "done": False,
                        },
                    )
                    self.ordered(v["started"], writes[0]["at"], v["finished"])
                    if not ask:
                        self.assertEqual((v["outcome"], v["events"]), ("held", []))
                        continue
                    a, b, row = c["carts"][j][m]
                    price, fee = track[rev - 1]
                    self.assertEqual(row, [item, price, price + fee, fee])
                    fit = price + fee <= budget
                    totals[m] += 1
                    self.assertEqual(v["outcome"], "reported" if fit else "over")
                    self.assertEqual(
                        [e["type"] for e in v["events"]],
                        ["quote", "report"] if fit else ["quote"],
                    )
                    quote = v["events"][0]
                    self.assertEqual(
                        quote["payload"],
                        {
                            "item": item,
                            "market": MARKET,
                            "rev": rev,
                            "before": deadline,
                        },
                    )
                    self.assertEqual(quote["cart"], {"at": b, "row": row})
                    self.assertGreater(deadline - quote["at"], 80)
                    saved = writes[1]["at"]
                    self.assertEqual(
                        writes[1], {"at": saved, "spent": 1, "rev": rev, "done": fit}
                    )
                    self.ordered(
                        writes[0]["at"],
                        quote["at"],
                        quote["received"],
                        a,
                        b,
                        quote["returned"],
                        saved,
                        v["finished"],
                    )
                    if fit:
                        report = v["events"][-1]
                        self.assertEqual(
                            report["payload"],
                            {
                                "localId": "one",
                                "item": item,
                                "rev": rev,
                                "unit": price,
                                "total": price + fee,
                                "shipping": fee,
                                "before": deadline,
                            },
                        )
                        self.ordered(
                            saved,
                            report["at"],
                            report["received"],
                            report["returned"],
                            v["finished"],
                        )
            for m, v in zip(c["methods"], c["replay"]["devices"], strict=True):
                self.assertEqual(v["outcome"], "closed" if chosen[m] else "duplicate")
                self.assertEqual((v["events"], v["writes"]), ([], []))
        self.assertEqual([totals[m] for m in MODES], [10, 10, 8, 0, 0, 10, 6, 8, 6, 8])

    def test_both_observation_windows_show_only_receipted_totals_in_the_first_run(self):
        hits = Counter()
        by_view = Counter()
        watched = eligible = 0
        for c in self.cases:
            budget, amounts = CASES[c["role"]]
            first_fit = next(
                (j for j, value in enumerate(amounts) if value <= budget), len(amounts)
            )
            stop = next(
                (j for j in range(first_fit, len(amounts)) if amounts[j] > budget),
                len(amounts),
            )
            window = range(first_fit + 1, stop + 1)
            shown = set()
            for stage, screens, offset, rev in VIEWS:
                start = c[offset]
                if rev in window:
                    eligible += len(MODES)
                for m, v, x in zip(
                    c["methods"], c[stage]["devices"], c[screens], strict=True
                ):
                    watched += 1
                    gap = x["maxGap"]
                    self.assertEqual((x["late"], x["remaining"]), (0, 0))
                    self.ordered(0, x["first"], gap, 200)
                    self.ordered(2440, x["cleared"], 2499, 2620, x["last"])
                    self.assertGreaterEqual(x["frames"] * gap, x["last"])
                    if v["outcome"] != "reported":
                        self.assertEqual((x["writes"], x["runs"]), ([], []))
                        continue
                    self.assertNotIn(m, shown)
                    shown.add(m)
                    self.assertIn(rev, window)
                    report = v["events"][-1]
                    expected = f"{amounts[rev - 1]:,}원"
                    [(sku, amount, t)] = x["writes"]
                    self.assertEqual((sku, amount), (c["item"], expected))
                    self.ordered(report["received"], start + t, report["returned"])
                    [(key, text, a, b, frames)] = x["runs"]
                    self.assertEqual((key, text), (sku, amount))
                    self.ordered(0, x["first"], t, a, b, x["cleared"])
                    self.ordered(start + b, start + 2499, c["until"] - 1)
                    self.assertTrue(2 <= frames <= x["frames"])
                    self.assertLessEqual(b - a, (frames - 1) * gap)
                    self.assertLessEqual(a - t, gap)
                    self.assertLessEqual(x["cleared"] - b, gap)
                    for threshold in (200, 500, 1000):
                        if b - a >= threshold:
                            hits[m, threshold] += 1
                            by_view[stage, threshold] += 1
        self.assertEqual((watched, eligible), (200, 80))
        for threshold in (200, 500, 1000):
            self.assertEqual(
                [hits[m, threshold] for m in MODES], [2, 6, 6, 0, 0, 2, 6, 8, 6, 8]
            )
            self.assertEqual(
                [by_view[v, threshold] for v in ("first", "recovered")], [12, 32]
            )

    def test_original_run_already_changed_the_price_during_initial_visibility(self):
        # Diagnose the original synchronization defect only; never pool the scores.
        old = json.loads(
            (ROOT / "results/measured/rung-screen.json").read_bytes(),
            object_pairs_hook=unique,
        )
        self.assertNotIn("hold", old)
        self.assertEqual(old["plan"], self.data["plan"])
        self.assertEqual([s["swapped"] for s in old["stores"]], [False, True])
        for s in old["stores"]:
            early = next(c for c in s["cases"] if c["role"] == "early")
            prices = tuple(map(sum, offers(early)[early["item"]]))
            self.assertEqual(prices, CASES["early"][1])
            # The old trace doesn't record the start of each edit. Both
            # subsequent sample starts are already after their edits.
            _, second, third = early["samples"]
            shown = [run for x in early["firstScreens"] for run in x["runs"]]
            self.assertEqual(len(shown), 6)
            for sku, text, a, b, _ in shown:
                self.assertEqual((sku, text), (early["item"], "9,999원"))
                self.ordered(
                    early["firstStart"] + a,
                    second[0],
                    third[0],
                    early["firstStart"] + b,
                )


if __name__ == "__main__":
    unittest.main()
