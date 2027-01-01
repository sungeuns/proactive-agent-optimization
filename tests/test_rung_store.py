"""Independent reconstruction of Rung lab conditions and rounded totals."""

import json
import shutil
import subprocess
import unittest
from hashlib import sha256
from statistics import median

from optional import rung_store as lab
from tools.sale_times import Invalid

PIN = "1a9c6b32fd0091cfdbb6f54c08a9e8e3d946fd86e750f0969c07e208498c4f23"
SKUS = [f"X{i}" for i in range(34, 42)]
ROLES = ("gain", "price", "late", "flash", "restock", "deep", "paid", "never")
CODES = ("04524", "63122")
LIMITS = [9499, 9500, 9501, 9600, 9750, 9900, 9999, 10000, 10001, 10030]
SIZES = [100, 500, 1000]
LOCAL = [301] * 3 + [300, 299, 275, 276] + [301] * 9
SPECIAL = [301, 300, 299, 275, 276, 250, 249, 200, 0, 301, 0, 0, 0, 301, 301, 301]


def expected(role, n):
    # One-based rounds. Rebuild each item's track from the written plan.
    p = {
        "gain": [9700] * 10 + [9499, 9500, 9501, 9501] + [9700] * 2,
        "late": [9701] * 10 + [8999, 9000, 9001, 9001] + [9701] * 2,
        "price": [9700, 9700, 9699, 9698] + [9700] * 12,
        "flash": [9725] * 16,
        "restock": [9700] * 10 + [9500, 9499, 9501, 9501] + [9700] * 2,
        "deep": [9750] * 5 + [9449, 9199, 8699] + [9750] * 8,
        "paid": [9700] * 16,
        "never": [9999] * 16,
    }[role][n - 1]
    member = role in ("gain", "late", "restock") or (
        role == "flash" and not 6 <= n <= 14
    )
    available = role != "restock" or n not in (2, 9)
    return p, member, available


def track(store, role, pc="63122"):
    j = SKUS.index(store["roles"][role])
    return [frame[pc][j] for frame in store["carts"]]


def first(rows, limit):
    return next(
        (
            n
            for n, (_, _, total, _) in enumerate(rows, 1)
            if total and int(total) <= limit
        ),
        None,
    )


class RungStore(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        raw = lab.OUT.read_bytes()
        cls.pin = sha256(raw).hexdigest()
        cls.data = json.loads(raw)
        cls.stores = cls.data["stores"]

    def test_pinned_geometry_and_separate_shop_chronology(self):
        self.assertEqual(self.pin, PIN)
        self.assertEqual(self.data["plan"], sha256(lab.PLAN.read_bytes()).hexdigest())
        self.assertEqual(self.data["budgets"], LIMITS)
        self.assertEqual(self.data["quanta"], SIZES)
        self.assertEqual(self.data["budget"], 10000)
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
        self.assertEqual(a["node"], b["node"])
        self.assertEqual(a["steps"], b["steps"])
        previous = 0
        ms = []
        for store in self.stores:
            self.assertEqual(store["orders"], 0)
            self.assertEqual(len(set(store["steps"])), 16)
            for key in ("samples", "steps", "carts", "timing"):
                self.assertEqual(len(store[key]), 16)
            for (a, b, _), time in zip(store["samples"], store["timing"], strict=True):
                self.assertTrue(
                    previous
                    <= time["start"]
                    < time["applied"]
                    <= a
                    < b
                    <= time["sampled"]
                )
                for pc in CODES:
                    x, y = time[pc]
                    self.assertTrue(time["sampled"] <= x < y)
                    previous = max(previous, y)
                ms.append(b - a)
        self.assertEqual(
            (len(ms), min(ms), median(ms), max(ms)), (32, 691, 821.5, 1049)
        )

    def test_planned_changes_match_seller_and_all_independent_carts(self):
        stock = refused = 0
        for store in self.stores:
            denied = []
            for n, (_, _, raw) in enumerate(store["samples"], 1):
                command = lab.config(n - 1, store["roles"])
                local, special = LOCAL[n - 1], SPECIAL[n - 1]
                self.assertEqual(
                    raw["zones"],
                    {"default": [local, local, 20000], "63122": [301, special, 20000]},
                )
                self.assertEqual(
                    (command["base"], command["special"]), (local, special)
                )
                self.assertEqual([r[0] for r in raw["items"]], SKUS)
                for role, sku in store["roles"].items():
                    j = SKUS.index(sku)
                    p, member, active = expected(role, n)
                    self.assertEqual(command["prices"][j], p)
                    self.assertIs(command["members"][j], member)
                    self.assertEqual(command["missing"] != j, active)
                    prices = [str(p), "11000"] if active else [None, None]
                    self.assertEqual(raw["items"][j], [sku, *prices, member])
                    for pc, fee in zip(
                        CODES, (local, special if member else 301), strict=True
                    ):
                        if active:
                            row = [sku, str(p), str(p + fee), str(fee)]
                            stock += 1
                        else:
                            row = [sku, None, None, None]
                            denied.append(
                                [
                                    n - 1,
                                    pc,
                                    sku,
                                    400,
                                    "woocommerce_rest_product_out_of_stock",
                                ]
                            )
                            refused += 1
                        self.assertEqual(store["carts"][n - 1][pc][j], row)
            self.assertEqual(store["rejected"], denied)
        self.assertEqual((stock, refused), (504, 8))

    def test_equal_public_prices_and_ceilings_can_hide_opposite_eligibility(self):
        for store in self.stores:
            gain = track(store, "gain")
            self.assertEqual(
                [r[1:] for r in gain[:3]],
                [
                    ["9700", "10001", "301"],
                    ["9700", "10000", "300"],
                    ["9700", "9999", "299"],
                ],
            )
            for q in SIZES:
                self.assertEqual(
                    [lab.upper(int(r[2]), q) for r in gain[1:3]], [10000, 10000]
                )
            self.assertEqual([first(gain, b) for b in (9999, 10000, 10001)], [3, 2, 1])
            self.assertEqual([r[2] for r in track(store, "paid")], ["10001"] * 16)
            self.assertEqual(
                [r[2] for r in track(store, "price")[:3]], ["10001", "10001", "10000"]
            )
            self.assertEqual(
                [r[2] for r in track(store, "late")[:3]], ["10002", "10001", "10000"]
            )
            self.assertEqual(
                [r[2] for r in track(store, "flash")[3:6]], ["10000", "10001", "10026"]
            )
            self.assertEqual([r[2] for r in gain[-3:]], ["9802", "10001", "10001"])

    def test_flooring_budget_gives_same_decision_as_rounding_up_total(self):
        report = lab.check(self.data)
        self.assertEqual((report["samples"], report["carts"]), (32, 512))
        for store in self.stores:
            for limit in LIMITS:
                for size, expected_counts in zip(
                    SIZES, report["perShop"][limit], strict=True
                ):
                    counts = [0] * 4
                    for pc in CODES:
                        for role in ROLES:
                            rows = track(store, role, pc)
                            actual = first(rows, limit)
                            known = first(rows, limit - limit % size)
                            if actual is None:
                                self.assertIsNone(known)
                                counts[3] += 1
                            elif known is None:
                                counts[2] += 1
                            else:
                                self.assertGreaterEqual(known, actual)
                                counts[int(known != actual)] += 1
                    self.assertEqual(counts, expected_counts)
                    if limit % size == 0:
                        self.assertEqual(counts[1:3], [0, 0])

    def test_free_delivery_can_be_inferred_from_rounded_totals(self):
        for store in self.stores:
            rows = [
                (int(price), int(total), int(fee))
                for frame in store["carts"]
                for pc in CODES
                for _, price, total, fee in frame[pc]
                if price is not None
            ]
            self.assertEqual(len(rows), 252)
            for size, expected in zip(SIZES, (4, 3, 1), strict=True):
                inferred = []
                for price, total, fee in rows:
                    cap = total + (-total) % size
                    low = max(0, cap - size + 1 - price)
                    high = cap - price
                    self.assertTrue(low <= fee <= high)
                    if low == high:
                        inferred.append(fee)
                self.assertEqual(inferred, [0] * expected)

    def test_reject_a_mutated_price_cart_or_window(self):
        for change in ("cart", "sample", "time", "orders"):
            data = json.loads(lab.OUT.read_bytes())
            shop = data["stores"][0]
            if change == "cart":
                shop["carts"][1]["63122"][0][2] = "9999"
            elif change == "sample":
                shop["samples"][1][2]["zones"]["63122"][1] = 299
            elif change == "time":
                shop["timing"][1]["applied"] = shop["samples"][1][1] + 1
            else:
                shop["orders"] = 1
            with self.assertRaises(Invalid):
                lab.check(data)

    @unittest.skipUnless(shutil.which("node"), "Optional Node integration")
    def test_real_seller_round_trip_compared_with_independent_cart_ceiling(self):
        script = """
        const Stamp = require("./tools/stamp.js");
        const Rung = require("./tools/rung.js");
        const log = require("./tools/patrol.cjs").recorder();
        const samples = JSON.parse(require("node:fs").readFileSync(0,"utf8"));
        for (const record of samples) log.push(record);
        const trace = log.finish();
        const history = ["default","special"].map(zone=>{
          let state = null;
          return require("./tools/patrol.cjs").project(trace,zone).map((prices,i)=>{
            const rows = prices.map((p,j)=>["P"+(j+1),...(p ?? [null,null])]);
            state = Stamp.next(state,{rows, market:["shop","trial","KRW",zone],
                 at:samples[i][0],until:samples.at(-1)[1]+1,approved:true});
            return [100,500,1000].map(g=>{
              const result = ["totalJSON","totalSafe"].map(mode=>{
                const opt=Rung.spec(mode,g);
                return Rung.decode(Rung.pack(state,opt),opt);
              });
              require("node:assert/strict").deepEqual(...result);
              return result[0][6];
            });
          });
        });
        console.log(JSON.stringify(history));
        """
        for store in self.stores:
            result = json.loads(
                subprocess.check_output(
                    ["node", "-e", script],
                    text=True,
                    input=json.dumps(store["samples"]),
                    cwd=lab.PLAN.parent.parent,
                    timeout=10,
                )
            )
            for pc, frames in zip(CODES, result, strict=True):
                for prices, cart in zip(frames, store["carts"], strict=True):
                    for size, doc in zip(SIZES, prices, strict=True):
                        for j, (_, unit, total, _) in enumerate(cart[pc]):
                            expected = [f"P{j + 1}", None, None]
                            if total is not None:
                                t = int(total)
                                expected[1:] = [int(unit), t + (-t) % size]
                            self.assertEqual(doc[j], expected)
