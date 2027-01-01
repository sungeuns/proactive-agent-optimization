"""Independent reconstruction of each observed fee and every planned visibility gap."""

import json
import shutil
import subprocess
import unittest
from collections import Counter
from hashlib import sha256
from itertools import pairwise
from statistics import median

from optional import stamp_store as source
from tools.sale_times import Invalid

PIN = "8b15b867473f65498ce8a50bc60e7b3c6ba78438676362f0eaef0ae9f81425cf"
SKUS = [f"X{i}" for i in range(34, 42)]
ROLES = ("gain", "loss", "flash", "quiet", "restock", "price", "paid", "free")
REGIONS = ("04524", "63122")
OFFLINE = {
    "all": set(),
    "firstGap": {1},
    "lateStart": {0, 1},
    "quietGap": {5},
    "rateGap": {8},
    "thresholdGap": {10, 12},
    "mixed": {1, 5, 8, 10, 12},
    "even": set(range(1, 15, 2)),
    "endpoints": set(range(1, 14)),
}


def planned(role, tick):
    # Independent per-item timelines instead of the collector's frame codes.
    unit = 9700
    if role in ("gain", "restock", "free"):
        unit += int(tick >= 2) + int(tick >= 9)
    if role == "loss":
        unit += int(tick >= 2) + int(tick >= 11) + int(tick >= 13)
    if role == "paid":
        unit += int(tick >= 2) + int(tick >= 4) + int(11 <= tick < 13)
    if role == "price" and tick >= 2:
        unit = 9699
    if role == "quiet" and tick >= 9:
        unit = 9701
    if (role, tick) in (("restock", 1), ("price", 5)):
        unit = None
    assigned = {
        "gain": tick >= 1,
        "loss": tick == 0,
        "flash": tick == 1,
        "quiet": tick >= 5,
        "restock": tick >= 2,
        "price": False,
        "paid": False,
        "free": True,
    }
    return unit, assigned[role]


def cart(sku, role, tick, pc):
    p, member = planned(role, tick)
    if p is None:
        return [sku, None, None, None]
    waived = member and tick != 7 if pc == "63122" else tick in (10, 11) and p >= 9701
    fee = 0 if waived else 301
    return [sku, str(p), str(p + fee), str(fee)]


def track(shop, role, pc="63122"):
    j = SKUS.index(shop["roles"][role])
    return [step[pc][j] for step in shop["carts"]]


class StampStore(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        raw = source.OUT.read_bytes()
        cls.pin = sha256(raw).hexdigest()
        cls.data = json.loads(raw)
        cls.stores = cls.data["stores"]

    def test_pinned_plan_geometry_and_chronology(self):
        self.assertEqual(self.pin, PIN)
        self.assertEqual(
            self.data["plan"], sha256(source.PLAN.read_bytes()).hexdigest()
        )
        self.assertEqual(self.data["budget"], 10000)
        self.assertEqual(set(self.data["masks"]), set(OFFLINE))
        for key, hidden in OFFLINE.items():
            self.assertEqual(self.data["masks"][key], sorted(set(range(15)) - hidden))
        a, b = self.stores
        self.assertEqual(a["roles"], dict(zip(ROLES, SKUS, strict=True)))
        self.assertEqual(
            b["roles"],
            dict(
                zip(
                    ROLES,
                    [f"X{i}" for i in (40, 41, 37, 36, 39, 38, 34, 35)],
                    strict=True,
                )
            ),
        )
        self.assertEqual(a["versions"], b["versions"])
        self.assertEqual(a["steps"], b["steps"])
        self.assertEqual(a["node"], b["node"])
        previous = 0
        durations = []
        for store in self.stores:
            self.assertEqual(store["orders"], 0)
            self.assertEqual(len(set(store["steps"])), 15)
            for k in ("timing", "samples", "carts"):
                self.assertEqual(len(store[k]), 15)
            for t, (start, end, _) in zip(
                store["timing"], store["samples"], strict=True
            ):
                self.assertTrue(
                    previous <= t["start"] < t["applied"] <= start < end <= t["sampled"]
                )
                for pc in REGIONS:
                    first, last = t[pc]
                    self.assertTrue(t["sampled"] <= first < last)
                    previous = max(previous, last)
                durations.append(end - start)
        self.assertEqual(
            (len(durations), min(durations), median(durations), max(durations)),
            (30, 722, 817.5, 1022),
        )

    def test_cart_and_seller_independently_match_each_planned_state(self):
        for shop in self.stores:
            denied = []
            for tick, (_, _, raw) in enumerate(shop["samples"]):
                special = 301 if tick == 7 else 0
                floor = 9701 if tick in (10, 11) else 20000
                edit = source.config(tick, shop["roles"])
                self.assertEqual(edit["special"], special)
                self.assertEqual(edit["minimum"], floor)
                self.assertIs(edit["outside"], tick == 3)
                self.assertEqual(
                    raw["zones"],
                    {"default": [301, 301, floor], "63122": [301, special, 20000]},
                )
                self.assertEqual([r[0] for r in raw["items"]], SKUS)
                self.assertEqual(set(shop["carts"][tick]), set(REGIONS))
                for role, sku in shop["roles"].items():
                    j = SKUS.index(sku)
                    unit, group = planned(role, tick)
                    self.assertEqual(edit["members"][j], str(int(group)))
                    self.assertEqual(edit["missing"] == j, unit is None)
                    expected_price = (
                        unit if unit is not None else (9700 if tick == 1 else 9699)
                    )
                    self.assertEqual(edit["codes"][j], "LABCD"[expected_price - 9699])
                    prices = [None, None] if unit is None else [str(unit), "11000"]
                    self.assertEqual(raw["items"][j], [sku, *prices, group])
                    for pc in REGIONS:
                        self.assertEqual(
                            shop["carts"][tick][pc][j], cart(sku, role, tick, pc)
                        )
                        if unit is None:
                            denied.append(
                                [
                                    tick,
                                    pc,
                                    sku,
                                    400,
                                    "woocommerce_rest_product_out_of_stock",
                                ]
                            )
            self.assertEqual(shop["rejected"], denied)
            self.assertEqual(len(denied), 4)
            self.assertEqual(shop["samples"][2][2], shop["samples"][3][2])
            self.assertEqual(shop["samples"][13][2], shop["samples"][14][2])

    def test_same_observable_inputs_opposite_eligibility(self):
        for store in self.stores:
            for changed, control, stale, target in (
                ("gain", "paid", 10002, 9701),
                ("loss", "free", 9701, 10002),
            ):
                rows = track(store, changed)
                same = track(store, control)
                self.assertEqual(rows[0][1:], same[0][1:])
                for r in (rows, same):
                    self.assertEqual([v[1] for v in r[:3]], ["9700", "9700", "9701"])
                    self.assertEqual(r[1][3], r[2][3])
                    self.assertEqual(int(r[2][1]) + int(r[0][3]), stale)
                self.assertEqual(int(rows[2][2]), target)
                self.assertEqual(int(same[2][2]), stale)
                self.assertNotEqual(target <= 10000, stale <= 10000)

    def test_unrecoverable_short_windows_and_silent_changes(self):
        for shop in self.stores:
            for role, only, mask in (
                ("flash", 1, "firstGap"),
                ("loss", 0, "lateStart"),
            ):
                rows = track(shop, role)
                self.assertEqual(
                    [i for i, r in enumerate(rows) if r[2] and int(r[2]) <= 10000],
                    [only],
                )
                self.assertNotIn(only, self.data["masks"][mask])
            quiet = track(shop, "quiet")
            self.assertEqual(quiet[5], quiet[6])
            self.assertEqual([quiet[i][2] for i in (4, 6)], ["10001", "9700"])
            self.assertEqual(
                [track(shop, "loss", "04524")[i][2] for i in (9, 11, 13)],
                ["10002", "9702", "10004"],
            )

    def test_independent_visibility_and_stale_fee_comparison(self):
        report = source.check(self.data)
        self.assertEqual((report["samples"], report["carts"]), (30, 480))
        for store in self.stores:
            for key, visible in self.data["masks"].items():
                summary = Counter()
                for role in ROLES:
                    for pc in REGIONS:
                        rows = track(store, role, pc)
                        fit = [
                            i
                            for i, r in enumerate(rows)
                            if r[2] is not None and int(r[2]) <= 10000
                        ]
                        live = sorted(set(fit).intersection(visible))
                        summary[
                            "never"
                            if not fit
                            else "missed"
                            if not live
                            else "same"
                            if fit[0] == live[0]
                            else "later"
                        ] += 1
                        for a, b in pairwise(visible):
                            if b == a + 1:
                                continue
                            if rows[a][3] is None or rows[b][1] is None:
                                summary["unavailable"] += 1
                                continue
                            estimate = int(rows[b][1]) + int(rows[a][3])
                            summary[
                                "agree"
                                if (estimate <= 10000) == (b in fit)
                                else "falseNegative"
                                if b in fit
                                else "falsePositive"
                            ] += 1
                self.assertEqual(dict(summary), report["perShop"][key])
        altered = json.loads(source.OUT.read_bytes())
        altered["stores"][0]["carts"][1]["63122"][0][2] = "10001"
        with self.assertRaises(Invalid):
            source.check(altered)

    @unittest.skipUnless(shutil.which("node"), "Optional Node cross-check")
    def test_decoded_fee_change_markers_against_real_cart_fees(self):
        program = """
        const stamp = require("./tools/stamp.js");
        const samples = JSON.parse(require("node:fs").readFileSync(0, "utf8"));
        console.log(JSON.stringify(["default","63122"].map(zone => {
          let state = null;
          return samples.map(([at, finish, raw]) => {
            const [normal,member,min] = raw.zones[zone];
            const rows = raw.items.map(([sku,unit,regular,assigned]) => {
              if (unit === null) return [sku, null, null];
              const fee = Number(unit) >= min ? 0 : assigned ? member : normal;
              return [sku, Number(unit), fee];
            });
            state = stamp.next(state, {
              market:["shop","winter","KRW",zone], at, until:samples.at(-1)[1]+1,
              rows, approved:true,
            });
            return ["stamp","json","bit"].map(method =>
              stamp.decode(stamp.pack(state,method),method)[6]);
          });
        })));
        """
        for store in self.stores:
            decoded = json.loads(
                subprocess.check_output(
                    ["node", "-e", program],
                    text=True,
                    input=json.dumps(store["samples"]),
                    cwd=source.PLAN.parent.parent,
                    timeout=10,
                )
            )
            for pc, steps in zip(REGIONS, decoded, strict=True):
                changes = {}
                previous = {}
                for rev, (carts, (html, doc, dirty)) in enumerate(
                    zip(store["carts"], steps, strict=True), 1
                ):
                    marker = []
                    bit = []
                    for sku, p, _, fee in carts[pc]:
                        if sku not in previous or previous[sku] != fee:
                            changes[sku] = rev
                        previous[sku] = fee
                        price = None if p is None else int(p)
                        marker.append([sku, price, changes[sku]])
                        bit.append([sku, price, int(changes[sku] == rev)])
                    self.assertEqual(html, marker)
                    self.assertEqual(doc, marker)
                    self.assertEqual(dirty, bit)
