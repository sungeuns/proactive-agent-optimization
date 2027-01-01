"""Check observations, exact wire rows and frozen aggregate byte totals."""

import gzip
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from optional import catch_renew_bytes as lab


class SaleList(unittest.TestCase):
    times = ((1, 2), (3, 4), (5, 6), (7, 8))

    def setUp(self):
        self.history = {}
        for i, quotes in enumerate(
            (
                {10: -12000, 2: -4000, 5: -10900},
                {10: 9500, 2: 3900, 5: 0},
                {10: -12300, 2: 3800, 6: -9000},
            )
        ):
            lab.advance(self.history, quotes, i)
        self.rows = [
            ("6", 9100, 9100, 6),
            ("2", 4200, 3700, 2),
            ("10", 13000, 9400, 10),
            ("5", 10900, 10000, 5),
        ]
        self.cells = lab.evidence(self.rows, self.history, self.times)

    def test_sorted_strings_prices_and_last_regular(self):
        actual = lab.payload(self.times[-1], self.cells, "latest", "")
        self.assertEqual(
            actual,
            b'[7,8,[["10",13000,9400,5,6,12300],["2",4200,3700,1,2,4000],["5",10900,10000],["6",9100,9100]]]',
        )
        self.assertEqual(
            lab.measure(actual),
            {
                "raw": len(actual),
                "gzip": len(gzip.compress(actual, compresslevel=6, mtime=0)),
            },
        )

    def test_latest_and_plain_recoverable_from_history(self):
        for prefix in lab.PREFIX.values():
            parts = {
                name: json.loads(lab.payload(self.times[-1], self.cells, name, prefix))
                for name in lab.METHODS
            }
            full = parts["history"]
            self.assertEqual(full[2][0][3], [[1, 2, 12000], [5, 6, 12300]])
            expected = [
                row[:3] + (row[3][-1] if len(row) > 3 else []) for row in full[2]
            ]
            self.assertEqual(parts["latest"], [7, 8, expected])
            self.assertEqual(parts["current"], [7, 8, [row[:3] for row in full[2]]])

    def test_cli_reads_exact_experiment_bytes(self):
        csv = (
            lab.summer.model.HEADER
            + "\n"
            + "PEN,1,2,120,120\nPEN,3,4,130,130\nPEN,5,6,140,125\n"
        ).encode()
        history = {}
        lab.advance(history, {1: -120}, 0)
        lab.advance(history, {1: -130}, 1)
        cells = lab.evidence([("PEN", 140, 125, 1)], history, self.times[:3])
        blob = lab.payload((5, 6), cells, "latest", "")
        self.assertEqual(blob, lab.summer.model.pack(csv))
        self.assertEqual(lab.summer.model.inspect(blob, 2, 5)["check"], ["PEN"])
        self.assertEqual(lab.summer.model.inspect(blob, 3, 5)["check"], [])

    def test_pagination_has_separate_headers_and_last_partial_page(self):
        rows = [(str(i), 100, 80, i) for i in range(101)]
        spot = lab.experiment(rows, 0, {}, self.times, True)
        self.assertEqual(spot["pages"], 2)
        cells = lab.evidence(rows, {}, self.times)
        sizes = [
            lab.measure(lab.payload(self.times[-1], part, "latest", ""))
            for part in (cells[:100], cells[100:])
        ]
        self.assertEqual(spot["latest"], lab.summer.combine(sizes))

    def test_history_resets_on_absent_or_invalid(self):
        for source in ({}, {2: 0}):
            past = {}
            lab.advance(past, {2: -4000}, 0)
            lab.advance(past, source, 1)
            lab.advance(past, {2: 3900}, 2)
            self.assertEqual(past, {})
            lab.advance(past, {2: -4050}, 3)
            self.assertEqual(list(past[2]), [3, 4050])

    def test_invalid_sales_and_current_regular_do_not_get_history(self):
        result = lab.experiment(self.rows, 3, self.history, self.times)
        self.assertEqual(
            (result["sales"], result["paid"], result["excluded"]), (3, 4, 3)
        )
        self.assertEqual((result["with_prior"], result["observations"]), (2, 3))
        for name in lab.METHODS:
            self.assertEqual(
                result["prefix"][name]["raw"] - result["id"][name]["raw"],
                4 * len(lab.PREFIX["prefix"]),
            )

    def test_future_proof_rejected(self):
        lab.advance(self.history, {10: -12000}, 3)
        with self.assertRaises(ValueError):
            lab.evidence(self.rows, self.history, self.times)

    def test_compression_round_trip_is_checked(self):
        with (
            patch.object(gzip, "decompress", return_value=b"corrupt"),
            self.assertRaises(ValueError),
        ):
            lab.measure(b"a")

    def test_actual_regular_for_discounted_items_and_separate_markets(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "scan.csv"
            path.write_text(
                ",".join(lab.summer.source.HEADER) + "\n"
                "2,us,USD,4200,3700,12,0\n2,de,EUR,3900,3900,0,0\n3,de,EUR,0,0,0,1\n"
            )
            rows, excluded = lab.current(path, {16: 3700, 17: -3900, 25: 0})
            self.assertEqual(rows["us"], [("2", 4200, 3700, 16)])
            self.assertEqual(rows["de"], [("2", 3900, 3900, 17)])
            self.assertEqual(excluded, {"de": 1})
            with self.assertRaises(ValueError):
                lab.current(path, {16: 3701, 17: -3900, 25: 0})

    def test_none_or_no_discounts_no_payload_change(self):
        for inputs in ([], [("11", 100, 100, 11)], [("11", 100, 99, 11)]):
            result = lab.experiment(inputs, 0, {}, self.times)
            for prefix in lab.PREFIX:
                self.assertEqual(result[prefix]["current"], result[prefix]["latest"])
                self.assertEqual(result[prefix]["latest"], result[prefix]["history"])


class FrozenPanels(unittest.TestCase):
    def test_every_review_in_each_market_once(self):
        doc = json.loads(lab.FILE.read_bytes())
        for name, panel in doc["panels"].items():
            module = lab.PANELS[name]
            metadata = module.metadata()
            existing = json.loads(module.FILE.read_bytes())
            expected = {metadata[p["last"]]["start"] for p in existing["pairs"]}
            self.assertEqual(len(expected), 5)
            self.assertEqual(set(panel), expected)
            self.assertEqual(sum(len(m) for m in panel.values()), 40)
            for pair_id, pair in enumerate(existing["pairs"]):
                t = metadata[pair["first"]]["start"]
                if t in panel:
                    for market, cell in panel[t].items():
                        self.assertEqual(
                            cell["sales"],
                            existing["regions"][market][pair_id]["enrolled"],
                        )

    def test_measured_size_and_coverage(self):
        panels = lab.verify()
        all_rows = lab.summer.combine(list(panels.values()))
        self.assertEqual(
            [
                all_rows[k]
                for k in ("paid", "excluded", "sales", "with_prior", "observations")
            ],
            [1661983, 27201, 215587, 187829, 6624231],
        )
        for key, expected in (
            ("id", (8017196, 8822509, 25777247)),
            ("prefix", (8540530, 9315259, 26195405)),
        ):
            self.assertEqual(
                tuple(all_rows[key][mode]["gzip"] for mode in lab.METHODS), expected
            )
        self.assertEqual(
            tuple(all_rows["id"][mode]["raw"] for mode in lab.METHODS),
            (35439404, 41630204, 267677924),
        )

    def test_paged_actual_product_counts(self):
        panels = lab.verify_pages()
        self.assertEqual(panels["calendar"]["pages"], 4429)
        self.assertEqual(panels["spacing"]["pages"], 12228)
        all_rows = lab.summer.combine(list(panels.values()))
        other = lab.summer.combine(list(lab.verify().values()))
        self.assertEqual(
            tuple(all_rows[m]["gzip"] for m in lab.METHODS),
            (9765885, 11434324, 36475147),
        )
        # Each additional JSON container adds two millisecond timestamps,
        # two commas and four brackets, and replaces a single comma.
        for method in lab.METHODS:
            self.assertEqual(
                all_rows[method]["raw"] - other["id"][method]["raw"],
                (13 * 2 + 2 + 4 - 1) * (16657 - 80),
            )

    def test_cannot_substitute_payload_length(self):
        doc = json.loads(lab.FILE.read_bytes())
        endpoint = next(iter(doc["panels"]["calendar"].values()))
        endpoint["us"]["prefix"]["current"]["raw"] += 1
        with self.assertRaises(ValueError):
            lab.report(doc)
