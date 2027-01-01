"""Compare the aggregate transport simulation with the public local pilot."""

import unittest
from copy import deepcopy
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory

from optional import catch_paths as paths
from tools import offerwatch_catch_fit as fit
from tools import offerwatch_catch_local as local


def ledger(shop):
    rows = ["hour,sku,total"]
    for t, prices in enumerate(zip(*shop, strict=True)):
        current = [f"{t},P{i:05d},{p}" for i, p in enumerate(prices) if p]
        rows.extend(current or [f"{t},,"])
    return "\n".join(rows).encode()


def costs(name, primary, down, backup_down):
    if name in ("parallel", "lost_receipts"):
        extra = primary
    elif name in ("instant", "bundle", "twice", "silent"):
        extra = []
    else:
        extra = [p for p in primary if p[0] in down]
    sent = primary + extra
    return {
        "primary": len(primary),
        "backups": 0 if name == "same_route" else len(extra),
        "retries": len(extra) if name == "same_route" else 0,
        "packets": len(sent),
        "duplicate_packets": sum(t not in down | backup_down for t, _, _ in extra),
        "bytes": sum(n for _, n, _ in sent),
        "at_eligible_shops": sum(ok for _, _, ok in sent),
    }


class PathReplay(unittest.TestCase):
    def test_crossings_and_traffic_against_the_csv_pilot(self):
        # Missing observations never imply a rise. Another product's drop can
        # carry a still-live proof. The last seller emits but has no crossing.
        shops = [
            [
                [0, 120, 90, 99, 0, 95, 110, 100, 110, 95, 95, 92, 110, 99],
                [0, 90, 95, 93, 0, 97, 90, 120, 97, 0, 105, 105, 0, 100],
            ],
            [[0, 120, 119, 118, 0, 111, 110, 119, 118, 120, 119, 109, 109, 101]],
        ]
        size = len(shops[0][0])
        data = paths.aggregate([[(100, p) for p in shop] for shop in shops], size)
        self.assertEqual(data["eligible_shops"], 1)
        self.assertEqual(data["target"], 5)
        self.assertEqual(data["one_observation"], 3)
        self.assertEqual(data["hourly"], {"packets": 26, "at_eligible_shops": 13})
        self.assertEqual(len(data["pairs"]), 80)
        # Record actual packet lengths once, including non-eligible traffic.
        packets = {}

        def capture(series, tick, boards, mode):
            body = local.offer(series, tick, boards, mode)
            if body:
                packets.setdefault(mode, []).append((tick, len(body), eligible))
            return body

        for i, shop in enumerate(shops):
            eligible = i == 0
            fit.evaluate(ledger(shop), 100, [], capture)

        def loss(phase):
            return {(phase + n) % period for n in range(width)}

        def offline(phase):
            return {t for t in range(2, size) if t % period in loss(phase)}

        raw = ledger(shops[0])
        for width in (1, 2):
            period = 4 * width
            for a, b in product(range(period), repeat=2):
                row = data["pairs"][f"{width}_{a}_{b}"]
                self.assertEqual(row["common"], len(loss(a) & loss(b)))
                down, backup_down = offline(a), offline(b)
                for missing, arms in (
                    (
                        down,
                        {
                            "instant": ["instant"],
                            "twice": ["twice"],
                            "bundle": ["bundle", "late", "silent", "same_route"],
                        },
                    ),
                    (
                        down & backup_down,
                        {
                            "instant": ["bare_fallback"],
                            "twice": ["long_fallback"],
                            "bundle": ["fallback", "parallel", "lost_receipts"],
                        },
                    ),
                ):
                    details = {}
                    report = fit.evaluate(
                        raw, 100, sorted(missing), local.offer, details
                    )
                    for mode, names in arms.items():
                        valid = report[mode]["valid"]
                        now = sum(d.get(mode) == t for (_, t), d in details.items())
                        short = sum(
                            t + 1 == size
                            or not 0 < shops[0][int(sku[1:])][t + 1] <= 100
                            for (sku, t), d in details.items()
                            if mode in d
                        )
                        counts = {
                            "valid": valid,
                            "immediate": now,
                            "one_observation": short,
                            "shops": int(valid > 0),
                        }
                        for name in names:
                            self.assertEqual(
                                row[name],
                                counts | costs(name, packets[mode], down, backup_down),
                                (width, a, b, name),
                            )

    def test_real_local_receipts_with_overlapping_or_staggered_loss(self):
        prices = [0, 110, 98, 99, 120, 99]
        pairs = paths.aggregate([[(100, prices)]], len(prices))["pairs"]
        with TemporaryDirectory() as tmp:
            shop = Path(tmp) / "shop"
            local.handle(shop, "shop", 1, ("Store", "bundle", {"P00000": 110}))
            packets = {
                t: local.handle(shop, "update", t, {"P00000": prices[t]})
                for t in range(2, len(prices))
            }
            config = {"series": "Store", "sku": "P00000", "cap": 100, "until": 6}
            for b in (2, 3):
                device = Path(tmp) / f"watch-{b}"
                local.handle(device, "watch", 1, config)
                reviews = []
                for t, body in packets.items():
                    if not body or (t % 4 == 2 and t % 4 == b):
                        continue
                    local.handle(device, "sync", t, body)
                    result = local.handle(device, "take", t)
                    if result["status"] == "review":
                        reviews.append((result["entry"], result["total"]))
                self.assertEqual(reviews, [(5, 99)] if b == 2 else [(2, 98), (5, 99)])
                row = pairs[f"1_2_{b}"]
                self.assertEqual(row["fallback"]["valid"], len(reviews))
                self.assertEqual(row["fallback"]["bytes"], row["same_route"]["bytes"])
                self.assertEqual(row["same_route"]["valid"], 1)

    def test_saved_phase_controls_and_gates(self):
        data = paths.read()
        for arm, field in (
            ("fallback", "bytes"),
            ("same_route", "valid"),
            ("late", "immediate"),
            ("parallel", "duplicate_packets"),
            ("silent", "packets"),
        ):
            changed = deepcopy(data)
            changed["panels"]["2014"]["pairs"]["2_7_0"][arm][field] += 1
            with self.assertRaises(ValueError):
                paths.check(changed)
        swapped = deepcopy(data)
        control = swapped["panels"]["2015"]["pairs"]["1_0_0"]["fallback"]
        control["retries"], control["backups"] = control["backups"], control["retries"]
        with self.assertRaises(ValueError):
            paths.check(swapped)
        data["panels"]["2015"]["passed"]["packets"]["fallback"]["10"] += 1
        with self.assertRaises(ValueError):
            paths.check(data)
