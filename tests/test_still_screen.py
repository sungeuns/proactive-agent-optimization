"""Independent replay of archived seller, cart, HTTP and browser observations."""

import hashlib
import json
import unittest
from collections import Counter
from itertools import pairwise
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PINS = {
    "screen": "494f148d59248323125ea88f39eb22075942e4d8927d9686f07c4414bfde0b48",
    "fast": "7d2f9a9f9c4fd2f387d3b3c29368e8fafdc4457a017f4ab1eca92338e84329ee",
    "solo-a": "ce31761e62b52dfad16ae7195e43cdd9688b1a731760ad542e2c0aa171b81bd4",
    "solo-b": "39a08ba11dfd77f921f8856682ecd9d13dc91782d7e623a15d8bd3f1e3c4e490",
}
EDITS = {
    "repeat": ("sale",),
    "outside": ("outside",),
    "zone": ("zone",),
    "oneWon": ("oneWon",),
    "over": ("over",),
    "price": ("price",),
    "sold": ("sold",),
    "restored": ("sold", "sale"),
    "feeBack": ("oneWon", "sale"),
    "revoke": ("outside", "price"),
    "gap": ("sold", "sale"),
    "expired": ("sale",),
}
SKUS = [f"X{i}" for i in range(34, 42)]
SIZE = {"store": 8, "pair": 2, "item": 1, "json": 1}
MODES = ("item", "pool", "inline", "repair")


def sample(swap, step):
    # Order by role first, then convert to the store's catalog order.
    ids = (40, 41, 37, 36, 39, 38, 34, 35) if swap else range(34, 42)
    prices = [9700, 9699, 9700, 9725, 9700, 9750, 9700, 9999]
    if step == "start":
        prices = [9999] * 8
    elif step == "outside":
        prices[5] = 9698
    elif step == "price":
        prices[1] = 9698
    rows = []
    for i, product in enumerate(ids):
        price = [None, None] if i == 4 and step == "sold" else [str(prices[i]), "11000"]
        rows.append([f"X{product}", *price, i in (0, 2, 3, 4)])
    default = 299 if step == "zone" else 301
    charge = {"oneWon": 300, "over": 301}.get(step, 299)
    return {
        "items": sorted(rows),
        "zones": {"63122": [301, charge, 20000], "default": [default, default, 20000]},
    }


def cart(snapshot):
    out = {}
    base, special, minimum = snapshot["zones"]["63122"]
    for sku, price, _, member in snapshot["items"]:
        if price is None:
            out[sku] = [sku, None, None, None]
        else:
            p = int(price)
            fee = 0 if p >= minimum else special if member else base
            out[sku] = [sku, p, p + fee, fee]
    return out


def design(name, swap):
    result = []
    for i, scenario in enumerate(EDITS):
        modes = (None,)
        if name == "fast":
            modes = ("pool", "inline") if i % 2 == 0 else ("inline", "pool")
        if name.startswith("solo"):
            start = i % 4
            modes = MODES[start:] + MODES[:start]
        result.extend((scenario, mode) for mode in modes)
    return result[::-1] if swap else result


def span(sku, method):
    width = SIZE[method]
    start = SKUS.index(sku) // width * width
    return SKUS[start : start + width]


def verdict(c, sku, method, frames, revoked):
    if sku in revoked:
        return "revoked"
    keep = 200 if c["name"] == "expired" else 20_000
    if c["times"]["read"] >= c["early"][sku][1] + keep:
        return "expired"
    if c["name"] == "gap":
        return "unverified"
    # Check every intermediate observation, including a change followed by a restoration.
    for frame in frames[2:]:
        if any(frame[k] != frames[1][k] for k in span(sku, method)):
            return "changed"
    return "ready"


def expected(c, interests, solo):
    frames = [cart(raw) for _, _, raw in c["samples"]]
    revoked = {interests[0]} if c["name"] == "revoke" else set()
    active = {
        k
        for k in interests
        if k not in revoked
        and frames[-1][k][2] is not None
        and frames[-1][k][2] <= 10000
    }
    arms = list(SIZE)
    if solo:
        arms = ["json"] if c["mode"] in ("item", "repair") else []
    statuses = {k: {} for k in (*SIZE, "fresh")}
    for method in arms:
        statuses[method] = {
            k: verdict(c, k, method, frames, revoked) for k in interests
        }
    for k in interests:
        if solo and (c["mode"] == "item" or statuses["json"].get(k) == "ready"):
            continue
        statuses["fresh"][k] = (
            "revoked" if k in revoked else "ready" if k in active else "outside"
        )
    return statuses, active


class StillScreen(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = {}
        for name in PINS:
            raw = (ROOT / f"results/measured/still-{name}.json").read_bytes()
            cls.data[name] = (hashlib.sha256(raw).hexdigest(), json.loads(raw))

    def cases(self):
        for name, (_, record) in self.data.items():
            solo = name.startswith("solo")
            for shop in [record["store"]] if solo else record["stores"]:
                for case in shop["cases"]:
                    yield name, solo, shop, case

    def test_archives_plans_store_order_and_isolation(self):
        for name, (digest, record) in self.data.items():
            self.assertEqual(digest, PINS[name])
            suffix = "" if name == "screen" else "-" + name.split("-")[0]
            plan = ROOT / f"research/still{suffix}-plan.ko.md"
            self.assertEqual(
                record["plan"], hashlib.sha256(plan.read_bytes()).hexdigest()
            )
            shops = [record["store"]] if name.startswith("solo") else record["stores"]
            self.assertEqual(
                [s["swap"] for s in shops],
                [name == "solo-b"] if name.startswith("solo") else [False, True],
            )
            previous = 0
            for shop in shops:
                swap = shop["swap"]
                self.assertEqual(shop["orders"], 0)
                self.assertEqual(shop["versions"]["woocommerce"], "11.4.1")
                self.assertEqual(shop["versions"]["wordpress"], "7.2")
                self.assertEqual(
                    shop["interests"],
                    ["X40", "X41", "X37", "X39"]
                    if swap
                    else ["X34", "X35", "X36", "X38"],
                )
                self.assertEqual(
                    [(c["name"], c.get("mode")) for c in shop["cases"]],
                    design(name, swap),
                )
                for c in shop["cases"]:
                    self.assertLess(previous, c["samples"][0][0])
                    previous = c["reads"][-1][2]

    def test_all_catalog_states_and_eight_independent_oracle_carts(self):
        for name, _, shop, c in self.cases():
            with self.subTest(archive=name, case=c["name"], mode=c.get("mode")):
                steps = ("start", "sale", *EDITS[c["name"]])
                for step, (a, b, snap) in zip(steps, c["samples"], strict=True):
                    self.assertLessEqual(a, b)
                    self.assertEqual(snap, sample(shop["swap"], step))
                for prev, nxt in pairwise(c["samples"]):
                    self.assertLess(prev[1], nxt[0])
                self.assertLessEqual(c["samples"][0][1], c["offline"])
                self.assertLessEqual(c["offline"], c["samples"][1][0])
                self.assertLessEqual(c["samples"][1][1], c["stored"]["at"])
                self.assertLessEqual(c["stored"]["at"], c["samples"][2][0])
                self.assertLessEqual(c["samples"][-1][1], c["start"])
                rows = []
                rejected = []
                for sku, unit, total, fee in cart(c["samples"][-1][2]).values():
                    if unit is None:
                        rows.append([sku, None, None, None])
                        rejected.append(
                            [sku, 400, "woocommerce_rest_product_out_of_stock"]
                        )
                    else:
                        rows.append([sku, str(unit), str(total), str(fee)])
                self.assertEqual(c["oracle"], {"rows": rows, "rejected": rejected})

    def test_public_read_order_disconnection_and_guest_cart_counts(self):
        for name, solo, shop, c in self.cases():
            with self.subTest(archive=name, case=c["name"], mode=c.get("mode")):
                channels = ["json"] if solo else list(SIZE)
                old = not solo or c["mode"] in ("item", "repair")
                self.assertEqual(
                    set(c["early"]), set(shop["interests"]) if old else set()
                )
                self.assertEqual(c["stored"]["saved"], len(channels) * len(c["early"]))
                rev = len(c["samples"])
                passes = [
                    (rev, c["received"][0], c["times"]["read"]),
                    (rev, c["start"] + c["screen"]["last"], c["samples"][0][0] + 60000),
                ]
                if old:
                    passes.insert(
                        0,
                        (
                            2,
                            c["samples"][1][1],
                            min(a for a, _, _ in c["early"].values()),
                        ),
                    )
                width = len(channels)
                self.assertEqual(len(c["reads"]), width * len(passes))
                for i, (edition, first, last) in enumerate(passes):
                    calls = c["reads"][i * width : (i + 1) * width]
                    self.assertCountEqual([v[1] for v in calls], channels)
                    for v, _, at, length in calls:
                        self.assertEqual(v, edition)
                        self.assertTrue(first <= at <= last)
                        self.assertGreater(length, 0)
                self.assertEqual(
                    {v[1]: v[3] for v in c["reads"][-width:]},
                    {v[1]: v[3] for v in c["reads"][-2 * width : -width]},
                )
                self.assertTrue(
                    c["start"]
                    <= c["received"][0]
                    <= c["times"]["read"]
                    <= c["times"]["request"]
                    <= c["times"]["complete"]
                )
                for key, sample_index, first, last in (
                    ("early", 1, c["samples"][1][1], c["stored"]["at"]),
                    ("fresh", -1, c["times"]["request"], c["times"]["complete"]),
                ):
                    wanted = cart(c["samples"][sample_index][2])
                    for sku, (a, b, row) in c[key].items():
                        self.assertTrue(first <= a < b <= last)
                        self.assertEqual(row, wanted[sku])
                        self.assertLessEqual(row[2], 10000)
                if name != "screen":
                    writer = c["writer"]
                    inline = c["mode"] == "inline"
                    self.assertEqual(writer["guests"], len(c["fresh"]) if inline else 0)
                    a, b, _ = c["samples"][-1]
                    self.assertTrue(
                        writer["invoked"] <= a <= b <= writer["received"] <= c["start"]
                    )
                    self.assertTrue(
                        c["times"]["complete"] <= writer["closed"] <= a + 3000
                    )
                    if inline:
                        visits = sorted(c["fresh"].values())
                        for left, right in pairwise(visits):
                            self.assertLessEqual(left[1], right[0])

    def test_verdicts_repair_only_on_eligible_holds_and_no_double_claim(self):
        for name, solo, shop, c in self.cases():
            with self.subTest(archive=name, case=c["name"], mode=c.get("mode")):
                decisions, eligible = expected(c, shop["interests"], solo)
                self.assertEqual(c["status"], decisions)
                fresh = {k for k, r in decisions["fresh"].items() if r == "ready"}
                self.assertEqual(set(c["fresh"]), fresh)
                if solo and c["mode"] == "repair":
                    self.assertEqual(
                        fresh,
                        eligible
                        - {k for k, r in decisions["json"].items() if r == "ready"},
                    )
                slots = {}
                for arm, group in decisions.items():
                    for sku, status in group.items():
                        if status != "ready":
                            continue
                        self.assertIn(sku, eligible)
                        slot = ("single" if solo else arm) + "." + sku
                        self.assertNotIn(slot, slots)
                        slots[slot] = (sku, arm)
                self.assertCountEqual(
                    [slot for slot, _, _ in c["events"]], slots.keys()
                )
                current = {
                    sku: int(t) for sku, _, t, _ in c["oracle"]["rows"] if t is not None
                }
                for slot, at, total in c["events"]:
                    sku, arm = slots[slot]
                    self.assertEqual(total, current[sku])
                    if arm == "fresh":
                        self.assertTrue(
                            c["fresh"][sku][1] <= at <= c["times"]["complete"]
                        )
                    else:
                        self.assertTrue(
                            c["times"]["read"] <= at <= c["times"]["request"]
                        )
                        self.assertEqual(total, c["early"][sku][2][2])
                self.assertEqual(c["replay"], 0)

    def test_each_claim_reached_exactly_one_continuous_correct_screen_slot(self):
        for name, solo, _, c in self.cases():
            with self.subTest(archive=name, case=c["name"], mode=c.get("mode")):
                screen = c["screen"]
                start = c["start"]
                duration = 1200 if name == "screen" else 700
                self.assertEqual(c["duration"], duration)
                self.assertEqual((screen["late"], screen["remaining"]), (0, 0))
                self.assertTrue(duration - 60 <= screen["cleared"] < duration)
                self.assertGreaterEqual(screen["last"], duration + 120)
                received = [at for at, n in c["received"][1:] for _ in range(n)]
                writes = {}
                for (slot, at, total), arrived, (key, price, t) in zip(
                    c["events"], received, screen["writes"], strict=True
                ):
                    self.assertEqual(key, slot)
                    self.assertEqual(price, f"{total:,}원")
                    self.assertTrue(at <= arrived <= start + t)
                    self.assertNotIn(slot, writes)
                    writes[slot] = (price, t)
                self.assertCountEqual([r[0] for r in screen["runs"]], writes.keys())
                hits = Counter()
                for slot, amount, first, last, n in screen["runs"]:
                    price, t = writes[slot]
                    self.assertEqual(amount, price)
                    self.assertTrue(0 <= t <= first <= last <= screen["cleared"])
                    self.assertTrue(1 <= n <= screen["frames"])
                    self.assertLessEqual(last - first, (n - 1) * screen["maxGap"])
                    if last - first >= 500:
                        hits[slot.split(".")[0]] += 1
                labels = ("single",) if solo else (*SIZE, "fresh")
                self.assertEqual(c["counts"], [hits[k] for k in labels])

    def test_paired_denominators_cart_costs_and_threshold_sensitivity(self):
        # Keep the first four paired counterfactuals out of the isolated runs.
        costs = Counter()
        visible = Counter()
        for archive, solo, shop, c in self.cases():
            path = (
                ("solo-" if solo else "fast-") + c["mode"] if "mode" in c else "screen"
            )
            allowed = set(shop["interests"])
            if c["name"] == "revoke":
                allowed.remove(shop["interests"][0])
            costs[path, "eligible"] += sum(
                sku in allowed and total is not None and int(total) <= 10000
                for sku, _, total, _ in c["oracle"]["rows"]
            )
            for key in ("early", "fresh", "events"):
                costs[path, key] += len(c[key])
            for slot, _, a, b, _ in c["screen"]["runs"]:
                for cutoff in (480, 500, 520):
                    visible[path, slot.split(".")[0], cutoff] += b - a >= cutoff
        for path, early, fresh, claims, thresholds in (
            ("screen", 96, 86, 246, (86, 86, 86)),
            ("fast-pool", 96, 86, 246, (32, 6, 0)),
            ("fast-inline", 96, 86, 246, (84, 82, 64)),
            ("solo-item", 96, 0, 52, (52, 52, 52)),
            ("solo-pool", 0, 86, 86, (61, 15, 0)),
            ("solo-inline", 0, 86, 86, (86, 86, 79)),
            ("solo-repair", 96, 34, 86, (80, 66, 52)),
        ):
            with self.subTest(path=path):
                self.assertEqual(
                    [costs[path, k] for k in ("eligible", "early", "fresh", "events")],
                    [86, early, fresh, claims],
                )
                arm = "single" if path.startswith("solo") else "fresh"
                self.assertEqual(
                    tuple(visible[path, arm, n] for n in (480, 500, 520)), thresholds
                )
                if arm == "fresh":
                    self.assertEqual(
                        [visible[path, k, 500] for k in SIZE], [16, 40, 52, 52]
                    )
