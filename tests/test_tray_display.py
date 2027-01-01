"""Cross-check the two local browser records without launching a store or Chromium."""

import json
import unittest
from copy import deepcopy
from hashlib import sha256
from itertools import accumulate
from pathlib import Path

from optional import tray_display as display
from tools.sale_times import unique

ROOT = Path(__file__).resolve().parents[1]
WIDTHS = {
    "single": [1] * 25,
    "five": [5] * 5,
    "all": [25],
    "lead": [5, 20],
    "changed": [5, 20],
}
CUTS = (350, 1000, 3000, 6000, 14000)


def evidence(name, pin):
    raw = (ROOT / "results" / "measured" / f"tray-{name}.json").read_bytes()
    if sha256(raw).hexdigest() != pin:
        raise AssertionError(f"Unexpected tray-{name} archive")
    return json.loads(raw, object_pairs_hook=unique)


def packet(items, prices, fee, reuse):
    # Equal-width stand-ins for the private request ID and observation time.
    token = "x" * 22
    rows = [[sku, str(prices[sku]), str(prices[sku] + fee)] for sku in items]

    def size(value):
        return len(json.dumps(value, separators=(",", ":")).encode())

    sent = size(["cart-1", token, items])
    received = size(["cart-1", token, 1800000000000, rows])
    # HTTP/1.1 fixed header lengths excluding the Content-Length digits.
    return {
        "count": len(items),
        "reuse": reuse,
        "sent": sent,
        "received": received,
        "request": sent + 122 + len(str(sent)),
        "response": received + 187 + len(str(received)),
    }


class TrayDisplay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = evidence(
            "display",
            "3e0710769084114181540c4badf31c94c3020e3c7a10b49dd80eb978cb7fa997",
        )
        wire = evidence(
            "wire", "f5c3de143cc087aa60f6cc7f05362658ea2459531b7618b8464806e28b2e6d95"
        )
        cls.reference = {
            row["batchSize"]: row
            for row in wire["stores"][0]["cases"]
            if row["kind"] == "all"
        }
        store = evidence(
            "store", "bdcb3eff3cd2d57ae5d65114e47a1724ffa1ed00d2cee1729a8f49ee1f205e70"
        )
        carts = store["cases"]["all"]["carts"]
        cls.prices = {c["sku"]: c["total"] - c["shipping"] for c in carts}
        cls.totals = {c["sku"]: c["total"] for c in carts}

    def test_plan_opposite_orders_and_no_purchases(self):
        plan = (ROOT / "research" / "tray-display-plan.ko.md").read_bytes()
        self.assertEqual(self.data["plan"], sha256(plan).hexdigest())
        self.assertEqual(display.check(deepcopy(self.data)), self.data)
        self.assertEqual(len(self.data["stores"]), 2)
        first, second = self.data["stores"]
        self.assertEqual(first["versions"], second["versions"])
        for i, shop in enumerate((first, second)):
            self.assertIs(shop["reverse"], i == 1)
            self.assertEqual(shop["orders"], 0)
            order = list(reversed(WIDTHS)) if i else list(WIDTHS)
            self.assertEqual(list(shop["cases"]), order)

    def test_each_visible_cell_matches_one_guest_cart_or_stays_empty(self):
        self.assertEqual(len(self.totals), 25)
        self.assertEqual(sum(self.totals.values()), 2490000)
        # Five remain affordable even after the change. The mismatch with the
        # published total must suppress their handoff as well.
        self.assertEqual(
            [s for s, p in self.prices.items() if p + 6000 <= 101000],
            ["A2", "B2", "C2", "C7", "C12"],
        )
        for shop in self.data["stores"]:
            for key, r in shop["cases"].items():
                fee = 6000 if key == "changed" else 3000
                accepted = {
                    sku: total
                    for sku, total in self.totals.items()
                    if self.prices[sku] <= 98000
                    and self.prices[sku] + fee == total <= 101000
                }
                self.assertEqual(len(accepted), 0 if key == "changed" else 25)
                self.assertEqual(
                    r["reports"], [[1, s, str(t)] for s, t in accepted.items()]
                )
                screen = r["screen"]
                self.assertEqual(screen["cleared"], 0)
                self.assertEqual(set(screen["stamps"]), set(accepted))
                for (sku, text, visible), s in zip(
                    screen["entries"], self.totals, strict=True
                ):
                    self.assertIs(visible, True)
                    self.assertEqual(sku, s)
                    if s not in accepted:
                        self.assertEqual(text, "")
                        continue
                    self.assertEqual(text, f"{accepted[s]:,}원")
                    observed, first, second = screen["stamps"][s]
                    self.assertEqual(observed, text)
                    self.assertIs(type(first), int)
                    self.assertIs(type(second), int)
                    self.assertTrue(0 <= first <= second < 14000)

    def test_second_frame_counts_and_first_five_from_raw_stamps(self):
        for i, shop in enumerate(self.data["stores"]):
            seen = {}
            for key, r in shop["cases"].items():
                stamps = r["screen"]["stamps"]
                ends = {s: pair[2] for s, pair in stamps.items()}
                counts = [sum(v < ms for v in ends.values()) for ms in CUTS]
                self.assertEqual(
                    display.profile(r),
                    (
                        min(ends.values(), default=None),
                        max(ends.values(), default=None),
                        counts,
                        r["total"],
                    ),
                )
                seen[key] = counts
            self.assertEqual(
                seen["single"], ([0, 4, 14, 25, 25], [1, 4, 15, 25, 25])[i]
            )
            self.assertEqual(seen["five"], [5, 15, 25, 25, 25])
            self.assertEqual(seen["all"], [0, 25, 25, 25, 25])
            self.assertEqual(seen["lead"], [5, 25, 25, 25, 25])
            self.assertEqual(seen["changed"], [0] * 5)
            lead = shop["cases"]["lead"]["screen"]["stamps"]
            full = shop["cases"]["all"]["screen"]["stamps"]
            early = {s for s, (_, _, t) in lead.items() if t < 350}
            self.assertEqual(early, set(list(self.totals)[:5]))
            self.assertEqual(max(lead[s][2] for s in early), (340, 326)[i])
            self.assertEqual(max(full[s][2] for s in early), (526, 519)[i])
            self.assertLess(
                max(lead[s][2] for s in early), min(t[2] for t in full.values())
            )
            self.assertEqual(max(t[2] for t in lead.values()), (761, 742)[i])
            self.assertEqual(max(t[2] for t in full.values()), (559, 552)[i])

    def test_cutoff_uses_strict_second_frame_time_not_first_frame_or_callback(self):
        r = deepcopy(self.data["stores"][0]["cases"]["lead"])
        for i, stamp in enumerate(r["screen"]["stamps"].values()):
            ms = CUTS[i % 5]
            stamp[1:] = [ms - 1, ms]
        self.assertEqual(display.profile(r), (350, 14000, [0, 5, 10, 15, 20], 2945))

    def test_each_cart_and_cumulative_http_cost_against_prior_reference(self):
        items = list(self.totals)
        for shop in self.data["stores"]:
            total = 0
            for key, r in shop["cases"].items():
                cap = 25 if key in ("lead", "changed") else WIDTHS[key][0]
                self.assertEqual(r["batchSize"], cap)
                self.assertEqual(r["loss"], "none")
                self.assertIs(r["retry"], False)
                self.assertEqual(r["cartCount"], len(items))
                ends = list(accumulate(WIDTHS[key]))
                batches = [
                    items[a:b] for a, b in zip([0] + ends[:-1], ends, strict=True)
                ]
                self.assertEqual(r["checks"], [[1, batch] for batch in batches])
                fee = 6000 if key == "changed" else 3000
                wire = [
                    packet(batch, self.prices, fee, i > 0)
                    for i, batch in enumerate(batches)
                ]
                self.assertEqual(r["wire"], wire)
                self.assertEqual((r["publicRequest"], r["publicResponse"]), (227, 1188))
                private = sum(x["request"] + x["response"] for x in wire)
                self.assertEqual(r["privateBytes"], private)
                self.assertEqual(r["total"], private + 1415)
                if key in ("lead", "changed"):
                    self.assertEqual(r["total"], 2945 if key == "lead" else 2955)
                else:
                    reference = self.reference[cap]
                    for field in ("total", "wire", "checks", "reports"):
                        self.assertEqual(r[field], reference[field])
                total += r["total"]
            self.assertEqual(total, 24758)

    def test_sequential_store_work_precedes_the_relevant_displays(self):
        for shop in self.data["stores"]:
            for key, r in shop["cases"].items():
                timing = r["timing"]
                work = timing["storeMs"]
                elapsed = timing["elapsedMs"]
                self.assertEqual(len(work), len(WIDTHS[key]))
                self.assertTrue(all(t > 0 for t in work))
                self.assertTrue(0 < elapsed < 14000)
                self.assertLessEqual(sum(work), elapsed + 1)
                first, last = timing["firstMs"], timing["lastMs"]
                if key == "changed":
                    self.assertEqual((first, last), (None, None))
                    continue
                self.assertTrue(0 < first <= last <= elapsed)
                self.assertLessEqual(work[0], first + 1)
                self.assertLessEqual(sum(work), last + 1)
                for spent, (_, skus) in zip(accumulate(work), r["checks"], strict=True):
                    for sku in skus:
                        self.assertLessEqual(spent, r["screen"]["stamps"][sku][1] + 1)

    def test_reject_missing_forged_or_stale_records(self):
        for key, edit in (
            ("lead", lambda r: r["screen"]["entries"].pop()),
            ("lead", lambda r: r["screen"]["stamps"].pop("A2")),
            ("lead", lambda r: r["screen"]["entries"][4].__setitem__(2, False)),
            ("lead", lambda r: r["screen"]["stamps"]["A0"].__setitem__(0, "10원")),
            ("lead", lambda r: r["screen"]["stamps"]["A2"].__setitem__(2, 14000)),
            ("lead", lambda r: r["screen"]["stamps"]["A3"].__setitem__(1, 500)),
            ("lead", lambda r: r["screen"].update(cleared=1)),
            ("lead", lambda r: r["reports"].append(r["reports"][0])),
            ("lead", lambda r: r["checks"][0][1].pop()),
            ("lead", lambda r: r["wire"][0].update(request=999)),
            ("lead", lambda r: r.update(total=0)),
            ("lead", lambda r: r.update(retry=True)),
            ("lead", lambda r: r.update(loss="batch")),
            ("lead", lambda r: r["wire"][0].update(sent=10000)),
            ("lead", lambda r: r["wire"][0].update(reuse=True)),
            ("lead", lambda r: r["wire"][0].update(count=0)),
            ("lead", lambda r: r["timing"].update(firstMs=-1)),
            ("lead", lambda r: r["timing"].update(storeMs=[])),
            ("lead", lambda r: r["screen"]["stamps"]["A0"].__setitem__(1, 1)),
            ("changed", lambda r: r["reports"].append([1, "A2", "98000"])),
            ("changed", lambda r: r["screen"]["entries"][2].__setitem__(1, "98,000원")),
            ("changed", lambda r: r["screen"]["stamps"].update(A2=["98,000원", 1, 2])),
        ):
            with self.subTest(case=key, edit=edit):
                data = deepcopy(self.data)
                edit(data["stores"][0]["cases"][key])
                with self.assertRaises(ValueError):
                    display.check(data)
        data = deepcopy(self.data)
        data["stores"][1]["cases"].pop("changed")
        with self.assertRaises(ValueError):
            display.check(data)
