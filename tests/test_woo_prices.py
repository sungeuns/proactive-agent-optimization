"""Replay local merchant trial evidence without WordPress or an agent runtime."""

import hashlib
import io
import json
import unittest
import zipfile

from optional.woo.batch import CEILING, SALES, panel
from optional.woo.lean import REPORT as BASELINE
from optional.woo.lean import body
from optional.woo.price_width import REPORT as WIDTH_REPORT
from optional.woo.price_width import WIDTHS, paired
from optional.woo.prices import BAD, BLOCK, REPORT, SIZES, VISIBILITY
from tools.pack_woo import ROOT, price_package
from tools.woo_list import unpack


class WooPrices(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads(REPORT.read_bytes())
        cls.stores = cls.data["stores"]

    def test_activated_package_matches_sources(self):
        data = price_package()
        self.assertEqual(self.data["plugin_sha256"], hashlib.sha256(data).hexdigest())
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            names = [
                "offerwatch-prices/offerwatch-prices.php",
                "offerwatch-prices/readme.txt",
            ]
            self.assertEqual(archive.namelist(), names)
            self.assertIsNone(archive.testzip())
            for name in names:
                self.assertEqual(
                    archive.read(name), (ROOT / "woocommerce" / name).read_bytes()
                )
                self.assertEqual(archive.getinfo(name).external_attr >> 16, 0o100644)

    def test_publication_permissions_and_withdrawal(self):
        checks = self.stores[0]["controls"]
        self.assertEqual(checks["invalid_lists"], len(BAD))
        self.assertEqual(checks["rejected_reads"], [*BLOCK, "replace"])
        self.assertEqual(checks["withheld"], dict.fromkeys(VISIBILITY, "withheld"))
        self.assertEqual((checks["competing_writers"], checks["winners"]), (2, 1))
        for key in (
            "password_price_in_native",
            "stale_stop_denied",
            "subscriber_denied",
            "missing_edit_denied",
            "bad_nonce_denied",
            "production_off",
            "serialized",
            "text_serialized",
            "expiry_clamped",
            "stop_verified",
        ):
            self.assertIs(checks[key], True, key)
        for store in self.stores:
            self.assertIs(store["removed"], True)
            self.assertEqual(store["orders"], 0)

    def test_compare_each_sku_and_decision_with_seed_and_edits(self):
        baseline = json.loads(BASELINE.read_bytes())["stores"]
        self.assertEqual(tuple(s["sales"] for s in self.stores), SALES)
        for store in self.stores:
            sales = store["sales"]
            products, _ = panel(sales)
            native = baseline[str(sales)]["full"]["pages"][0]
            self.assertEqual(tuple(s["size"] for s in store["sets"]), SIZES)
            for group in store["sets"]:
                size = group["size"]
                self.assertEqual(
                    group["before"]["native"]["bytes"], len(body(native[:size]))
                )
                for phase in ("before", "after"):
                    with self.subTest(sales=sales, size=size, phase=phase):
                        rows = []
                        expected = {
                            "above": [],
                            "confirm_cart": [],
                            "unavailable": [],
                            "unknown": [],
                        }
                        for i, (amount, _, stock) in enumerate(products[:size]):
                            available = stock == "instock"
                            if phase == "after":
                                amount = (79000, 90000, amount, amount)[i % 4]
                                available = i % 4 < 2
                            key = native[i]["id"]
                            rows.append([key, f"OW-{i}", amount, int(available)])
                            decision = "confirm_cart" if amount <= CEILING else "above"
                            expected[decision if available else "unavailable"].append(
                                key
                            )
                        cell = group[phase]
                        self.assertEqual(cell["items"], rows)
                        self.assertEqual(
                            len(
                                unpack(
                                    {
                                        "format": "ow-lab/1",
                                        "market": "lab-kr",
                                        "currency": "KRW",
                                        "observed": 1,
                                        "until": 31,
                                        "items": cell["items"],
                                    }
                                )
                            ),
                            size,
                        )
                        self.assertEqual(cell["decisions"], expected)
                        self.assertEqual("reader" in cell, size == 100)
                        for route in ("native", "prices"):
                            self.assertEqual(cell[route]["batches"], 1)
                            for measure in ("queries", "bytes", "gzip"):
                                self.assertGreater(cell[route][measure], 0)
                        self.assertLess(
                            cell["prices"]["bytes"], cell["native"]["bytes"]
                        )

    def test_complete_reader_prefixes_at_both_limits(self):
        for store in self.stores:
            for phase in ("before", "after"):
                reader = store["sets"][-1][phase]["reader"]
                self.assertEqual(reader["openclaw"], "2026.12.12")
                self.assertEqual(set(reader["limits"]), {"4096", "20000"})
                for limit, trials in reader["limits"].items():
                    self.assertEqual(
                        set(trials), {"native", "native_text", "prices", "prices_text"}
                    )
                    for name, trial in trials.items():
                        with self.subTest(phase=phase, limit=limit, reader=name):
                            lengths, n = trial["lengths"], trial["complete"]
                            self.assertEqual(trial["requests"], 100)
                            self.assertEqual(len(lengths), 100)
                            self.assertTrue(1 <= n <= 100)
                            self.assertTrue(all(0 < x <= int(limit) for x in lengths))
                            self.assertEqual(lengths[:n], sorted(set(lengths[:n])))
                    self.assertEqual(trials["prices_text"]["complete"], 100)
                    self.assertGreater(
                        trials["prices"]["complete"], trials["native"]["complete"]
                    )
                short = reader["limits"]["4096"]
                wide = reader["limits"]["20000"]
                for name, result in short.items():
                    n = result["complete"]
                    self.assertLessEqual(n, wide[name]["complete"])
                    self.assertEqual(result["lengths"][:n], wide[name]["lengths"][:n])

    def test_replay_longer_skus_keeps_prices_fixed(self):
        data = json.loads(WIDTH_REPORT.read_bytes())
        self.assertEqual([(r["sku_width"], r["shift"]) for r in data], list(WIDTHS))
        baseline = self.stores[0]["sets"][-1]["before"]["items"]
        for row, (width, shift) in zip(data, WIDTHS, strict=True):
            items = paired(width, shift)["prices"]["items"]
            self.assertEqual(
                [(key - shift, *r) for key, _, *r in items],
                [(key, *r) for key, _, *r in baseline],
            )
            self.assertTrue(all(len(sku) == width for _, sku, *_ in items))
            for group in row["reader"]["limits"].values():
                self.assertEqual(sum(v["requests"] for v in group.values()), 400)
        self.assertEqual(
            [r["reader"]["limits"]["4096"]["prices_text"]["complete"] for r in data],
            [100, 100, 100, 76, 41],
        )

    def test_shipping_can_reverse_the_lower_price(self):
        checkout = self.data["checkout"]
        self.assertIs(checkout["zero_rejected"], True)
        cell = checkout["cell"]
        self.assertEqual(
            [r[1:] for r in cell["items"]],
            [
                ["QUALIFY", 100000, 1],
                ["FEE", 99999, 1],
                ["HIGH", 110001, 1],
                ["GONE", 85000, 0],
            ],
        )
        names = {key: sku for key, sku, _, _ in cell["items"]}
        decisions = {
            k: [names[key] for key in ids] for k, ids in cell["decisions"].items()
        }
        self.assertEqual(
            decisions,
            {
                "confirm_cart": ["QUALIFY", "FEE"],
                "above": ["HIGH"],
                "unavailable": ["GONE"],
                "unknown": [],
            },
        )
        self.assertEqual(checkout["totals"], {"QUALIFY": 90000, "FEE": 104999})
        self.assertEqual(checkout["orders"], 0)
