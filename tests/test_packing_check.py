"""Regrade the saved fee experiment and challenge its timeline, costs and screens."""

import json
import unittest
from copy import deepcopy

from optional import packing_check as check
from optional.woo.screen import decode, encode

MODES = ("html", "next", "label", "list", "twice", "refresh", "guard", "cart", "rescue")
# Expected winner after the fee change and private HTTP requests in MODES order.
# Two requests set up an empty cart, three reject a total, four confirm it.
EXPECTED = {
    "waive": (10, [4] * 9),
    "late": (10, [3, 3, 4, 4, 7, 4, 4, 4, 8]),
    "raise": (11, [3, 3, 3, 3, 7, 4, 3, 4, 4]),
    "other": (10, [4] * 9),
    "one": (11, [3, 3, 4, 4, 7, 4, 4, 4, 4]),
    "pair": (12, [3, 3, 4, 4, 6, 4, 4, 4, 4]),
    "low": (10, [4] * 9),
    "prior": (12, [4, 3, 4, 4, 7, 4, 4, 4, 4]),
    "reverse": (11, [3, 3, 4, 4, 7, 4, 4, 4, 4]),
    "plain": (10, [4] * 9),
    "all": (None, [3, 3, 0, 0, 6, 0, 0, 2, 2]),
    "steady": (None, [4] + [0] * 8),
    "empty": (None, [0] * 9),
}
# A, B, C or no selection, before grading the actual display frames.
PICKS = {
    "waive": "AABBAA-AA",
    "late": "--BBB---A",
    "raise": "----BB-BB",
    "other": "AAAAAAAAA",
    "one": "--BBBBBBB",
    "pair": "--CC-CCCC",
    "low": "AAAAAAAAA",
    "prior": "--CCCCCCC",
    "reverse": "--BBBBBBB",
    "plain": "AAAAAAAAA",
    "all": "---------",
    "steady": "---------",
    "empty": "---------",
}


class PackingReplay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        raw = check.lab.REPORT.read_bytes()
        cls.data = json.loads(raw)
        if raw != check.lab.c.compact(cls.data) + b"\n":
            raise ValueError("Noncanonical evidence")
        cls.report = check.verify(cls.data)

    def case(self, name="late"):
        return deepcopy(self.data["cases"][name])

    def score(self, row, mode, name="late"):
        state, old, new, trigger = check.merchant(name, row, set())
        ids = (12, 11, 10) if name == "reverse" else (10, 11, 12)
        return check.assess(
            row["lanes"][mode],
            row,
            mode,
            ids,
            EXPECTED[name][0],
            state,
            old,
            new,
            trigger,
        )

    def reject(self, edit, mode="rescue", name="late"):
        row = self.case(name)
        lane = row["lanes"][mode]
        edit(lane, lane["tick"]["result"])
        with self.assertRaises(ValueError):
            self.score(row, mode, name)

    def test_selection_is_relative_to_new_fees_and_private_preference(self):
        self.assertEqual(check.ORDER, MODES)
        self.assertEqual(tuple(self.report), tuple(check.lab.CASES))
        for name, result in self.report.items():
            goal = EXPECTED[name][0]
            self.assertEqual(result["goal"], goal, name)
            for m, key in zip(MODES, PICKS[name], strict=True):
                obs = result["methods"][m]
                selected = {"A": 10, "B": 11, "C": 12, "-": None}[key]
                self.assertEqual(obs["selected"], selected, (name, m))
                self.assertEqual(
                    obs["lower"], selected is not None and selected != goal
                )
                self.assertEqual(
                    obs["best"], obs["confirmed"] and obs["selected"] == goal
                )
        waive = self.report["waive"]["methods"]
        late = self.report["late"]["methods"]
        self.assertTrue(waive["list"]["lower"])
        self.assertEqual(waive["cart"]["attempted"], [10])
        self.assertEqual(late["twice"]["attempted"], [10, 11])
        self.assertTrue(late["twice"]["lower"])
        self.assertEqual(late["cart"]["state"], "reranked")
        self.assertIsNone(late["cart"]["selected"])
        self.assertEqual(late["rescue"]["attempted"], [11, 10])
        self.assertEqual(late["rescue"]["selected"], 10)

    def test_count_both_carts_empty_quotes_public_rechecks_and_bytes(self):
        summary = check.summary(self.report)
        self.assertEqual(set(summary), set(MODES))
        for i, mode in enumerate(MODES):
            cost = summary[mode]
            private = [EXPECTED[n][1][i] for n in self.report]
            self.assertEqual(cost["private"], sum(private), mode)
            self.assertEqual(
                cost["public"], len(private) * (2 if mode == "refresh" else 1)
            )
            self.assertEqual(cost["carts"], sum((k + 3) // 4 for k in private))
            lanes = [row["lanes"][mode] for row in self.data["cases"].values()]
            self.assertEqual(
                cost["bytes"],
                sum(r[3] for l in lanes for r in l["tick"]["result"]["traffic"]),
            )
            self.assertEqual(
                cost["unknown"],
                sum(s == "unknown" for l in lanes for _, s in decode(l["frames"])),
            )
            self.assertLessEqual(cost["gap"], 100)
            for name, k in zip(self.report, private, strict=True):
                self.assertEqual(
                    self.report[name]["methods"][mode]["private"], k, (name, mode)
                )

    def test_archive_integrity_rotation_cost_symmetry_and_types(self):
        for edit in (
            lambda d: d.update(kit="0" * 64),
            lambda d: d["cases"].pop("late"),
            lambda d: d.update(cases=dict(reversed(d["cases"].items()))),
            lambda d: d["calibration"][0].update(wrong=d["calibration"][0]["A"]),
            lambda d: d["calibration"][0].update(blank="a1"),
            lambda d: d["cases"]["late"]["lanes"]["cart"]["tick"]["result"].update(
                spent=True
            ),
            lambda d: d["cases"]["late"]["lanes"]["cart"]["tick"]["result"]["traffic"][
                0
            ].__setitem__(3, 1),
            lambda d: d["cases"]["late"]["lanes"]["cart"]["tick"]["result"]["traffic"][
                1
            ].__setitem__(2, 200.0),
        ):
            data = deepcopy(self.data)
            edit(data)
            with self.assertRaises(ValueError):
                check.verify(data)
        data = deepcopy(self.data)
        row = data["cases"]["late"]
        row["lanes"] = dict(reversed(row["lanes"].items()))
        with self.assertRaises(ValueError):
            check.verify(data)

    def test_transition_reuse_even_if_all_matching_proofs_are_replaced(self):
        data = deepcopy(self.data)

        def uid(name):
            return data["cases"][name]["edit"]["result"][0]["transition"]["id"]

        data["cases"]["late"] = json.loads(
            json.dumps(data["cases"]["late"]).replace(uid("late"), uid("waive"))
        )
        with self.assertRaises(ValueError):
            check.verify(data)

    def test_seller_event_and_cart_truth_before_after_and_at_expiry(self):
        for edit in (
            lambda r: r.pop("switch"),
            lambda r: r["switch"].update(result=[2200, 0, 0]),
            lambda r: r["initial"].update(completed=r["prior"]["before"] + 1),
            lambda r: r["truth"][0]["result"].update(fee=0, total=100000),
            lambda r: r["last"][0]["result"].update(fee=2200, total=102200),
            lambda r: r["after"][0]["result"].update(unit=97500, total=100000),
            lambda r: r["last"][1].update(before=r["epoch"] + 12999),
            lambda r: r["edit"]["result"].reverse(),
            lambda r: r["edit"]["result"][0]["transition"].update(regular_at=1),
        ):
            row = self.case()
            edit(row)
            with self.assertRaises(ValueError):
                check.merchant("late", row, set())

    def test_switch_must_fall_inside_the_intended_response(self):
        for name, index in (("waive", 0), ("late", 3)):
            row = self.case(name)
            wire = row["lanes"]["rescue"]["tick"]["result"]["traffic"][index]
            row["switch"].update(before=wire[0] - 1)
            with self.assertRaises(ValueError):
                self.score(row, "rescue", name)

    def test_pre_switch_prices_cannot_be_read_in_a_later_second(self):
        # Same-second changes cannot be resolved beyond the public clock.
        row = self.case()
        out = row["lanes"]["twice"]["tick"]["result"]
        late = row["switch"]["before"] // 1000 + 1
        if late <= out["traffic"][3][1] // 1000:
            out["attempts"][0]["proof"]["read"] = late
            with self.assertRaises(ValueError):
                self.score(row, "twice")
        row = self.case("waive")
        out = row["lanes"]["list"]["tick"]["result"]
        late = row["switch"]["before"] // 1000 + 1
        if late <= out["traffic"][0][1] // 1000:
            out["reads"][0][0]["offer"]["read"] = late
            with self.assertRaises(ValueError):
                self.score(row, "list", "waive")

    def test_same_order_prices_and_bound_private_carts(self):
        self.reject(lambda l, t: t["reads"][0][0].update(fee=0), "list", "waive")
        self.reject(lambda l, t: t["reads"][1][0].update(fee=2200), "refresh", "waive")
        for edit in (
            lambda l, t: t["reads"][0].reverse(),
            lambda l, t: t["reads"][0][0].update(fee=2200),
            lambda l, t: t["attempts"].reverse(),
            lambda l, t: t["attempts"][0].update(item=10),
            lambda l, t: t["attempts"][0]["before"][0].update(fee=0),
            lambda l, t: t["attempts"][0]["after"][0].update(fee=2200),
            lambda l, t: t["attempts"][0]["after"].reverse(),
            lambda l, t: t["attempts"][1]["proof"].update(product=11),
            lambda l, t: t["attempts"][1]["proof"].update(
                read=t["traffic"][-1][1] // 1000 + 1
            ),
            lambda l, t: t["attempts"][1].update(values=[97500, 2400, 100, 100000]),
            lambda l, t: t["attempts"][1].update(state="above"),
        ):
            self.reject(edit)

    def test_second_cart_starts_after_first_check_and_is_not_free(self):
        for m, index in (("twice", 4), ("rescue", 5)):
            self.reject(
                lambda l, t, index=index: t["attempts"][0].update(
                    checked=t["traffic"][index][0] + 1
                ),
                m,
            )
        for edit in (
            lambda l, t: t.update(spent=1),
            lambda l, t: t["traffic"].append(t["traffic"][-1]),
            lambda l, t: t["traffic"][3].__setitem__(2, 200),
            lambda l, t: t["traffic"][2].__setitem__(0, t["traffic"][1][1] - 1),
            lambda l, t: t["traffic"][-1].__setitem__(3, 0),
            lambda l, t: t["attempts"][-1].update(checked=t["traffic"][-1][1] - 1),
        ):
            self.reject(edit)

    def test_only_one_correct_alert_and_continuous_screen(self):
        for field in (
            "checked",
            "show_by",
            "hide_by",
            "expires",
            "total",
            "number",
            "sku",
        ):
            self.reject(lambda l, t, field=field: t["alerts"][0].update({field: 0}))
        self.reject(lambda l, t: t["alerts"].append(t["alerts"][0]))
        self.reject(lambda l, t: l.update(sent=l["tick"]["completed"] - 1))
        self.reject(lambda l, t: l.update(closed=t["alerts"][0]["expires"] + 1))
        self.reject(lambda l, t: l.update(display=False))
        self.reject(lambda l, t: l.update(sent=l["tick"]["completed"]), "cart")
        for label in ("blank", "wrong", "B", "unknown"):

            def change(lane, _, label=label):
                samples = decode(lane["frames"])
                j = next(i for i, (_, v) in enumerate(samples) if v == "A")
                samples[j + 1][1] = label
                lane["frames"] = encode(samples)

            self.reject(change)

    def test_screen_coverage_clearance_and_calibrated_gap_at_most_100_ms(self):
        for kind in ("coverage", "gap", "duplicate", "expiry", "malformed"):
            row = self.case("waive")
            lane = row["lanes"]["cart"]
            end = row["finish"] - row["epoch"]
            ticks = list(range(-100, end + 200, 100))
            if kind == "coverage":
                ticks = ticks[:-2]
            if kind == "gap":
                ticks[3] += 1
            if kind == "duplicate":
                ticks[3] = ticks[2]
            tail = 18000 if kind == "expiry" else 16000
            lane["frames"] = encode(
                [[t, "A" if 12000 <= t <= tail else "blank"] for t in ticks]
            )
            if kind == "malformed":
                lane["frames"]["states"].append([0, "blank"])
            with self.subTest(kind=kind), self.assertRaises(ValueError):
                self.score(row, "cart", "waive")

    def test_exact_screen_boundaries_and_uncertainty(self):
        # Synthetic time traces on a real alert. No desktop or live cart.
        for first, duration, unknown, ok in (
            (12000, 3000, False, True),
            (12001, 3000, False, False),
            (12000, 2999, False, False),
            (12000, 3000, True, False),
        ):
            row = self.case("waive")
            lane = row["lanes"]["cart"]
            end = first + duration
            ticks = sorted(
                {*range(-100, row["finish"] - row["epoch"] + 200, 100), first, end}
            )
            frames = [[t, "A" if first <= t <= end else "blank"] for t in ticks]
            if unknown:
                frames[1][1] = "unknown"
            lane["frames"] = encode(frames)
            result = self.score(row, "cart", "waive")
            self.assertEqual((result["duration"], result["first"]), (duration, first))
            self.assertEqual((result["confirmed"], result["best"]), (ok, ok))
