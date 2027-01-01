"""Independent Runner score from the archived carts, CSV and labelled frames.

Only standard-library imports. The registration and withdrawal schedule is an
input from the experiment protocol. The archive does not log consent timestamps
or store per-frame pixels. This code checks labels and calibration consistency.
"""

import copy
import csv
import hashlib
import io
import json
import unittest
from collections import Counter
from itertools import pairwise, product
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "results/measured/catch-renew-runner.json"
DIGEST = "20ad2adfc8c712382e1b23fd8fa81cbc5318639fd9e1aebc156e0592f23a7fca"
ZONES = ("63122", "04524")
LIMIT = 100_000
REVOKED = 10  # zero-based position of the withdrawal control in the fixed schedule
# Everybody starts from A and receives D. These are the additional intermediate
# rows; text and marked omit unavailable rows from their history.
EXTRA = {
    "html": (),
    "offers": (),
    "early": (1,),
    "late": (2,),
    "both": (1, 2),
    "text": (1, 2),
    "marked": (1, 2),
    "csv": (1, 2),
}
HEADER = "shop,sku,zone,revision,observed_ms,unit_krw,shipping_krw,available,until_ms"


def final_amount(cart):
    """Compute the delivered amount independently from the cart components."""
    line = cart["cart"]
    if line == [400]:
        if cart["counts"] != [1, 1, 1]:
            raise ValueError("not a recorded stock rejection")
        return None
    if len(line) != 4 or line[0] != 201 or cart["counts"] != [1, 1, 0]:
        raise ValueError("unexpected cart state")
    _, unit, fee, total = line
    if (
        not all(type(n) is int for n in line)
        or unit <= 0
        or fee < 0
        or unit + fee != total
    ):
        raise ValueError("invalid cart amount")
    return unit + fee


def obligation(amounts, consent):
    high = any(value is not None and value > LIMIT for value in amounts[:3])
    current = all(value is not None and value <= LIMIT for value in amounts[3:])
    return consent and high and current


def predict(rows, mode, consent):
    """Historical evidence available to this policy, independent of the outcome."""
    if not consent:
        return "revoked"
    selected = {0, 3, *EXTRA[mode]}
    if mode in ("text", "marked"):
        selected -= {j for j in (1, 2) if rows[j][3] == 0}
    if not rows[3][3] or sum(rows[3][1:3]) > LIMIT:
        return "skip"
    if any(rows[j][3] and sum(rows[j][1:3]) > LIMIT for j in selected - {3}):
        return "ask"
    return "skip" if len(selected) == 4 else "incomplete"


def classify(lane, target, required, deadline):
    """Count only one complete labelled interval, bounded by send, close, blank and acknowledgement."""
    parts = lane["frames"]
    labels = [k for k, _ in parts]
    stamps = [t for _, seq in parts for t in seq]
    if not all(seq for _, seq in parts) or any(type(t) is not int for t in stamps):
        return "invalid"
    if any(b <= a for a, b in pairwise(stamps)):
        return "invalid"
    if labels == ["blank"]:
        return "missing" if required else "silent"
    if any(k in ("wrong", "item", "old") for k in labels):
        return "wrong"
    if "unknown" in labels:
        return "unknown"
    if not required or lane.get("card") != target:
        return "wrong"
    if labels != ["blank", "expected", "blank"]:
        return "multiple"
    samples = parts[1][1]
    first, last = samples[0], samples[-1]
    gap = max((b - a for a, b in pairwise(samples)), default=0)
    if last - first < 1000 or gap > 150:
        return "short"
    if not (
        parts[0][1][-1]
        <= lane["send"]
        <= first
        < last
        <= lane["close"]
        <= parts[-1][1][0]
        <= stamps[-1]
        <= lane["done"]
        < deadline
    ):
        return "timing"
    if (
        lane.get("ack") != "confirmed"
        or lane["after"] != "empty"
        or lane.get("evidence") != [first, last, len(samples), gap, target["revision"]]
    ):
        return "unconfirmed"
    return "hit"


class RunnerExternal(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        data = DATA.read_bytes()
        if hashlib.sha256(data).hexdigest() != DIGEST:
            raise ValueError("Runner dataset changed")
        cls.record = json.loads(data)
        cls.trials = cls.record["main"]
        cls.cases = [c for trial in cls.trials for c in trial["cases"]]

    def test_input_provenance_and_design(self):
        for name in (
            "research/catch-renew-runner-plan.ko.md",
            "optional/catch_renew_runner_cases.py",
            "optional/catch_renew_runner_live.py",
        ):
            self.assertEqual(
                hashlib.sha256((ROOT / name).read_bytes()).hexdigest(),
                self.record["inputs"][name],
            )
        self.assertEqual([c["index"] for c in self.cases], list(range(12)))
        self.assertEqual([len(t["cases"]) for t in self.trials], [3] * 4)
        self.assertEqual(sum(len(c["steps"]) for c in self.cases), 49)
        for trial in self.trials:
            self.assertEqual(trial["initial"], [1, 1, 0])
            self.assertEqual(trial["end"], [0, 0, 0])
            flat = [s for c in trial["cases"] for s in c["steps"]]
            self.assertEqual(
                [s["revision"] for s in flat], list(range(1, len(flat) + 1))
            )
        for c in self.cases:
            self.assertEqual(len(c["steps"]), 5 if c["index"] == 9 else 4)
            self.assertEqual(
                sorted((x["zone"], x["mode"]) for x in c["lanes"]),
                sorted(product(ZONES, EXTRA)),
            )
            self.assertEqual(sorted(x["screen"] for x in c["lanes"]), list(range(16)))

    def test_reference_images_consistent_by_actual_revision(self):
        # The old-revision controls for D=9 and D=13 reuse D=8 and D=12 images.
        # Require equal hashes even across separate cases and Dunst processes.
        observed = {}
        for case in self.cases:
            rev = case["steps"][3]["revision"]
            key = {
                "blank": None,
                "old": (rev - 1, 100000, "CL-101"),
                "expected": (rev, 100000, "CL-101"),
                "wrong": (rev, 100001, "CL-101"),
                "item": (rev, 100000, "CL-102"),
            }
            self.assertEqual(len(case["templates"]), 16)
            for mapping in case["templates"]:
                self.assertCountEqual(mapping.values(), key.keys())
                for digest, label in mapping.items():
                    self.assertRegex(digest, r"^[a-f0-9]{64}$")
                    self.assertEqual(observed.setdefault(key[label], digest), digest)
        self.assertEqual((len(observed), len(set(observed.values()))), (19, 19))

    def read_area(self, case, j):
        zone = ZONES[j]
        source = csv.reader(io.StringIO(case["latest"][zone]))
        self.assertEqual(next(source), HEADER.split(","))
        rows = []
        for step, line in zip(case["steps"][:4], source, strict=True):
            self.assertEqual(line[:3], ["PocketLab", "CL-101", zone])
            rev, t, u, f, ok, end = map(int, line[3:])
            capture = step["capture"]
            self.assertEqual(
                (rev, t, end), (step["revision"], capture["t"], capture["t"] + 30000)
            )
            self.assertEqual(
                (u, f, ok), (capture["unit"], capture["fees"][j], capture["available"])
            )
            rows.append((rev, u, f, ok))
        amounts = []
        for i, step in enumerate(case["steps"]):
            cart = step["carts"][j]
            latest = step["capture"]
            amount = final_amount(cart)
            self.assertLessEqual(latest["end"], cart["begin"])
            self.assertLessEqual(cart["begin"], cart["start"])
            self.assertLessEqual(cart["start"], cart["finish"])
            self.assertLess(cart["finish"], latest["until"])
            self.assertEqual(latest["available"], int(amount is not None))
            if amount is not None:
                self.assertEqual(cart["cart"][1:3], [latest["unit"], latest["fees"][j]])
                if i < 4:
                    self.assertEqual(amount, sum(rows[i][1:3]))
            amounts.append(amount)
        return amounts, rows

    def test_independent_obligations_and_display_outcomes(self):
        stats = {m: Counter() for m in EXTRA}
        areas = Counter()
        for case in self.cases:
            idx = case["index"]
            consent = idx != REVOKED
            d = case["steps"][3]
            deadline = d["capture"]["t"] + 8000
            for j, zone in enumerate(ZONES):
                amounts, rows = self.read_area(case, j)
                required = obligation(amounts, consent)
                reentry = required and amounts[0] is not None and amounts[0] <= LIMIT
                areas["eligible"] += required
                areas["reenter"] += reentry
                areas["corrected"] += int(
                    obligation(amounts[:4], consent) and not required
                )
                areas["withheld"] += int(not consent and obligation(amounts, True))
                areas["held"] += amounts.count(None)
                for lane in case["lanes"]:
                    if lane["zone"] != zone:
                        continue
                    mode = lane["mode"]
                    counts = stats[mode]
                    with self.subTest(case=idx, zone=zone, mode=mode):
                        predicted = predict(rows, mode, consent)
                        self.assertEqual(lane["result"], predicted)
                        if "repeat" in lane:
                            self.assertEqual(lane["repeat"], predicted)
                        counts[predicted] += 1
                        counts["frames"] += sum(len(xs) for _, xs in lane["frames"])
                        counts["available"] += required
                        self.assertEqual(lane["after"], "empty")
                        self.assertLessEqual(d["carts"][-1]["finish"], lane["received"])
                        self.assertLessEqual(lane["frames"][-1][1][-1], case["end"])
                        request = predicted == "ask"
                        self.assertEqual("fresh" in lane, request)
                        if request:
                            cart = lane["fresh"]
                            actual = final_amount(cart)
                            self.assertEqual(actual, amounts[-1])
                            self.assertEqual(
                                cart["cart"], case["steps"][-1]["carts"][j]["cart"]
                            )
                            self.assertLessEqual(
                                max(
                                    lane["received"],
                                    case["steps"][-1]["carts"][-1]["finish"],
                                ),
                                cart["begin"],
                            )
                            self.assertTrue(
                                cart["begin"]
                                <= cart["start"]
                                <= cart["finish"]
                                <= lane["frames"][0][1][0]
                            )
                            self.assertEqual(
                                lane["quote"], "ready" if actual <= LIMIT else "skip"
                            )
                        else:
                            self.assertNotIn("quote", lane)
                        target = {
                            "sku": "CL-101",
                            "currency": "KRW",
                            "revision": rows[-1][0],
                            "status": "ready",
                            "total": amounts[-1],
                            "until": d["capture"]["until"],
                        }
                        outcome = classify(lane, target, required, deadline)
                        counts[outcome] += 1
                        counts["reentered"] += int(reentry and outcome == "hit")
                        if request and required:
                            self.assertEqual(lane["claim"], "claimed")
                            self.assertEqual(target["total"], 100000)
                            self.assertEqual(outcome, "hit")
                            self.assertLessEqual(lane["done"], case["end"])
                        else:
                            self.assertEqual(lane["claim"], "empty")
                            self.assertEqual(
                                outcome, "missing" if required else "silent"
                            )
                            self.assertTrue(
                                set(lane).isdisjoint(
                                    {"card", "send", "close", "done", "ack", "evidence"}
                                )
                            )

        self.assertEqual(
            areas,
            {"eligible": 12, "reenter": 10, "corrected": 2, "withheld": 2, "held": 6},
        )
        # (fresh carts, unresolved histories, qualifying displays, re-entries)
        reference = {
            "html": (2, 18, 2, 0),
            "offers": (2, 18, 2, 0),
            "early": (8, 12, 6, 4),
            "late": (8, 12, 8, 6),
            "both": (14, 0, 12, 10),
            "text": (14, 2, 12, 10),
            "marked": (14, 2, 12, 10),
            "csv": (14, 0, 12, 10),
        }
        for mode, t in stats.items():
            self.assertEqual(
                (t["ask"], t["incomplete"], t["hit"], t["reentered"]), reference[mode]
            )
            self.assertEqual(
                (t["available"], t["silent"], t["revoked"], t["wrong"]), (12, 12, 2, 0)
            )
            self.assertEqual(t["hit"] + t["missing"], 12)
            self.assertEqual(t["frames"], 1356)

    def test_timing_scope_for_displays_and_absent_candidates(self):
        # The 8-second condition is a deadline, not a recording duration.
        times = {
            k: [] for k in ("first", "ack", "span", "max_gap", "cart_age", "silent")
        }
        long_gaps = Counter()
        for c in self.cases:
            t = c["steps"][3]["capture"]["t"]
            for lane in c["lanes"]:
                series = [(name, x) for name, block in lane["frames"] for x in block]
                self.assertLessEqual(lane["received"], series[0][1])
                self.assertLess(series[-1][1], t + 8000)
                for (a, x), (b, y) in pairwise(series):
                    if y - x > 150:
                        long_gaps[a, b] += 1
                points = [x for name, x in series if name == "expected"]
                if not points:
                    self.assertEqual({name for name, _ in series}, {"blank"})
                    times["silent"].append(series[-1][1] - series[0][1])
                    continue
                times["first"].append(points[0] - t)
                times["ack"].append(lane["done"] - t)
                times["span"].append(points[-1] - points[0])
                times["max_gap"].append(max(y - x for x, y in pairwise(points)))
                times["cart_age"].append(lane["send"] - lane["fresh"]["finish"])
        self.assertEqual(long_gaps, {("blank", "blank"): 8, ("expected", "blank"): 4})
        self.assertEqual(
            {k: (len(v), min(v), max(v)) for k, v in times.items()},
            {
                "first": (66, 1633, 5406),
                "ack": (66, 2992, 6800),
                "span": (66, 1259, 1290),
                "max_gap": (66, 24, 45),
                "cart_age": (66, 47, 3276),
                "silent": (126, 1356, 1498),
            },
        )

    def test_registration_over_budget_is_not_a_d_only_crossing(self):
        for j in (0, 1):
            amounts, _ = self.read_area(self.cases[8], j)
            self.assertEqual(amounts, [104000, 102000, 98000, 100000])
            self.assertTrue(obligation(amounts, True))
            self.assertEqual(next(i for i, x in enumerate(amounts) if x <= LIMIT), 2)

    def test_disqualifying_displays_and_ambiguous_cart(self):
        case = self.cases[0]
        entry = next(
            x for x in case["lanes"] if x["zone"] == "63122" and x["mode"] == "csv"
        )
        card = entry["card"]
        by = case["steps"][3]["capture"]["t"] + 8000
        self.assertEqual(classify(entry, card, False, by), "wrong")
        self.assertEqual(classify(entry, card, True, entry["done"]), "timing")
        for control in ("item", "old", "wrong", "unknown"):
            lane = copy.deepcopy(entry)
            lane["frames"][1][0] = control
            self.assertEqual(
                classify(lane, card, True, by),
                "unknown" if control == "unknown" else "wrong",
            )
        for key in ("revision", "total"):
            lane = copy.deepcopy(entry)
            lane["card"][key] += 1
            self.assertEqual(classify(lane, card, True, by), "wrong")
        lane = copy.deepcopy(entry)
        lane["evidence"][2] += 1
        self.assertEqual(classify(lane, card, True, by), "unconfirmed")
        lane = copy.deepcopy(entry)
        del lane["frames"][1][1][2:16]
        self.assertEqual(classify(lane, card, True, by), "short")
        lane = copy.deepcopy(entry)
        lane["fresh"]["cart"][3] += 1
        with self.assertRaises(ValueError):
            final_amount(lane["fresh"])


if __name__ == "__main__":
    unittest.main()
