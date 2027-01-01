"""Cross-check boundaries of the two local readers and grouping estimates."""

import json
import unittest
import zlib
from collections import Counter
from copy import deepcopy
from itertools import combinations

from optional import catch_renew_firstgrid_extract as study
from tools import offerwatch_renew_firstgrid_split as exported

SAMPLE = "상품 번호 701 · SKU OW-D\n행사 가격 105,000원 · 재고 있음\n시작 2026-12-31T04:56:40Z · 종료 2026-12-31T05:06:40Z"
NEAR = (
    SAMPLE.replace("701", "702")
    .replace("OW-D", "OW-D0")
    .replace("105,000", "119,900")
    .replace("재고 있음", "품절")
)
SHORT = (
    "UTC 2026-12-31 · "
    + study.groups.LABELS
    + "\n701 · OW-D · 105,000원 · 있음 · 04:56:40 · 05:06:40 · 가방"
)


class Association(unittest.TestCase):
    def test_precise_neighbor(self):
        expected = study.lab.offers(1)[0]
        parsed = study.visible(NEAR + "\n" + SAMPLE)
        self.assertEqual(study.outcomes([expected], parsed)["right"], 1)
        self.assertEqual(parsed["OW-D0"][:3], (702, 119900, False))
        self.assertNotIn("OW-D", study.visible(NEAR))

    def test_no_filling_from_another_row(self):
        values = study.visible(SAMPLE.splitlines()[0] + "\n" + NEAR)
        self.assertNotIn("OW-D", values)
        self.assertIn("OW-D0", values)
        self.assertEqual(study.visible(SAMPLE[:-1]), {})

    def test_no_dupe_or_invalid_time(self):
        self.assertEqual(study.visible(SAMPLE + "\n" + SAMPLE), {})
        self.assertEqual(study.visible(SAMPLE.replace("05:06:40", "04:56:40")), {})
        self.assertEqual(study.visible(SAMPLE.replace("-12-31", "-02-31")), {})
        self.assertEqual(study.visible(SAMPLE.replace("원", "달러")), {})

    def test_compact_requires_context(self):
        self.assertEqual(study.compact(SHORT), study.visible(SAMPLE))
        self.assertEqual(study.compact(SHORT.splitlines()[1]), {})
        self.assertEqual(study.compact(SHORT + "\n" + SHORT), {})
        self.assertEqual(study.compact(SHORT + "\n" + SHORT.splitlines()[1]), {})
        rows = study.lab.offers(1)
        rows[0]["stop"] += 86400
        with self.assertRaises(ValueError):
            study.groups.compact(rows)

    def test_structured_requires_known_currency_and_type(self):
        graph = study.lab.grid.graph(study.lab.offers(1))
        self.assertEqual(study.structured([graph]), study.visible(SAMPLE))
        for left, right in (
            ("KRW", "USD"),
            ("InStock", "PreOrder"),
            ("Product", "Service"),
            ('"105000"', "true"),
            ('"sku":', '"sku":"OW-D0","sku":'),
        ):
            self.assertEqual(study.structured([graph.replace(left, right)]), {})
        self.assertEqual(study.structured([graph, graph]), {})

    def test_structured_local_failure(self):
        a, b = study.lab.offers(2)
        doc = study.lab.grid.graph([b, a, a | {"price": 118000}])
        self.assertEqual(list(study.structured([doc])), ["OW-D0"])

    def test_ledger_and_currency(self):
        bad = study.visible(SAMPLE.replace("105,000", "118,000"))
        self.assertFalse(study.trusted(bad, study.visible(SAMPLE)))
        self.assertEqual(
            study.outcomes(study.lab.offers(1), study.trusted(bad, bad))["wrong"], 1
        )

    def test_product_code_variation(self):
        rows = study.groups.catalog("stride")
        self.assertEqual(len({study.groups.group(r, "id") for r in rows}), 2)
        self.assertEqual(len({study.groups.group(r, "sku") for r in rows}), 16)
        with self.assertRaises(ValueError):
            study.groups.group(rows[0], "region")


class Evidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.main = study.freeze(study.MAIN, study.PIN)
        cls.report = study.verify()

    def test_counts(self):
        stats = [self.report[k]["totals"] for k in ("paired", "partitioned", "unseen")]
        self.assertEqual(sum(row["fetch"] for row in stats), 1732)
        self.assertEqual(sum(row["read"] for row in stats), 183)
        self.assertEqual(stats[0]["dom"], 25)
        self.assertEqual(stats[0]["sameTextFetchPairs"], 42)

    def test_normal(self):
        data = self.report["paired"]["regular"]
        for n in (1, 8, 24, 100):
            for reader in study.lab.MODES:
                for cap in ("default", "4096", "1536"):
                    ends = f"{reader}/{cap}"
                    row = data[f"{n}/plain/{ends}/first"]
                    self.assertEqual(row, data[f"{n}/linked/{ends}/first"])
                    self.assertEqual(
                        row["targets"], data[f"{n}/linked/{ends}/restored"]["right"]
                    )
        self.assertEqual(data["100/linked/markdown/1536/first"]["endRight"], 0)
        self.assertEqual(data["100/plain/text/4096/first"]["right"], 60)
        self.assertEqual(data["100/linked/markdown/4096/first"]["right"], 58)

    def test_edit_both(self):
        edits = self.report["paired"]["controls"]
        self.assertEqual(
            Counter(z["agreement"] for z in edits.values()), {"absent": 10, "wrong": 1}
        )
        self.assertEqual(edits["edit/both/price"]["agreement"], "wrong")
        self.assertEqual(edits["edit/text/duplicate"]["first"]["right"], 2)
        self.assertEqual(edits["edit/text/duplicate"]["restored"]["absent"], 6)

    def test_raw_corruption(self):
        for case in ("source", "script", "read", "view"):
            d = deepcopy(self.main)
            entry = d["pages"][11]
            if case == "source":
                entry["source"] = "0" * 64
            if case == "script":
                entry["dom"]["ld"] = []
            if case == "read":
                entry["fetch"][2]["reads"] = []
            if case == "view":
                d["texts"][entry["dom"]["text"]] += "x"
            with self.assertRaises(ValueError):
                study.first(d)

    def test_new_catalogs(self):
        data = self.report["unseen"]["summary"]
        for mode in study.lab.MODES:
            self.assertEqual(data[f"sku16/{mode}/1536"]["whole"], 607)
            self.assertEqual(data[f"sku32/{mode}/1536"]["whole"], 800)
        for row in data.values():
            self.assertEqual(row["restored"], 800)
            self.assertEqual(row["wrong"] + row["restoredWrong"], 0)

    def test_independent_pair_cost(self):
        # Brute-force all 39,600 pairs, independent of the binomial estimator.
        charges = []
        for i in range(8):
            slots = [zlib.crc32(r["sku"].encode()) % 32 for r in study.hold.catalog(i)]
            charges.extend(1 + (a != b) for a, b in combinations(slots, 2))
        measured = self.report["cost"]["sample"]["2"]["sku32"]
        self.assertEqual(len(charges), 39600)
        self.assertEqual(
            measured["getsMilli"], round(1000 * sum(charges) / len(charges))
        )

    def test_exported_pages_match_tested_bodies(self):
        expected = {
            name: body.encode()
            for name, _, body in study.hold.fixtures()
            if "/sku" in name
        }
        got = {}
        for index in range(8):
            doc = {
                "store": "sample",
                "asof": 1798693100,
                "public": study.hold.catalog(index),
            }
            for width in (16, 32):
                for name, raw in exported.pages(doc, width).items():
                    if name.startswith("text-"):
                        number = int(name.removeprefix("text-").removesuffix(".html"))
                        got[f"{index}/sku{width}/{number}"] = raw
        self.assertEqual(len(got), 367)
        self.assertEqual(got, expected)

    def test_switches(self):
        for size, limit in ((32, 17), (256, 14), (1024, 9)):
            self.assertEqual(
                self.report["cost"]["lowestBytes"][str(size)],
                [
                    {"first": 1, "last": limit, "best": "sku32"},
                    {"first": limit + 1, "last": 100, "best": "short"},
                ],
            )

    def test_no_duplicate_fields(self):
        with self.assertRaises(ValueError):
            json.loads('{"run":1,"run":2}', object_pairs_hook=study.unique)
