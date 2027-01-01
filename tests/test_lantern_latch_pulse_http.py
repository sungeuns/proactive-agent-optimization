"""No sockets needed to test day boundaries, ETag reversion and fixture integrity."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from optional import lantern_latch_pulse_http as lab


class PulseHTTP(unittest.TestCase):
    def test_csv_sample_includes_unchanged_total_and_shipping_rebound(self):
        boards = [lab.prices(100, False, i) for i in range(1, 13)]
        for day, board in enumerate(boards, 1):
            parsed = lab.p.importer.read(lab.csv(board, day))
            self.assertEqual(
                board, {k: v[0] + v[1] for k, v in parsed["items"].items()}
            )
        self.assertEqual(boards[1], boards[2])
        self.assertEqual(boards[2], boards[5])
        self.assertNotEqual(boards[2], boards[3])
        self.assertEqual(
            [k for k in boards[0] if boards[0][k] != boards[1][k]], ["SKU0000"]
        )

    def test_equal_current_tables_and_distinct_histories(self):
        with tempfile.TemporaryDirectory() as tmp:
            rows = lab.fixtures(Path(tmp), 1, False)
        self.assertEqual(rows[2][0], rows[5][0])
        self.assertNotEqual(rows[2][1], rows[5][1])
        for mode in ("current_html", "current_json"):
            old = lab.render(rows[2][0], mode)
            recent = lab.render(rows[5][0], mode)
            self.assertEqual(lab.digest(old), lab.digest(recent))
            self.assertEqual(lab.decode(old, mode), rows[2][0])
        gap = rows[5][2]["gap"]
        self.assertEqual([r[0] for r in gap["steps"]], [4, 5, 6])
        self.assertEqual(gap["steps"][2][2], [])
        html = lab.render(gap, "pulse_html")
        self.assertIn("이전 원", html.decode())
        self.assertEqual(lab.decode(html, "pulse_html"), gap)
        self.assertEqual(lab.decode(lab.render(gap, "pulse_json"), "pulse_json"), gap)
        with self.assertRaises(ValueError):
            lab.decode(html + b"tail", "pulse_html")

    def test_changed_price_cases_replay_through_both_device_readers(self):
        def offline(pair, doc, mode, path, day, cache, counts):
            return lab.decode(lab.render(doc, mode), mode)

        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(lab, "request", offline),
        ):
            root = Path(tmp)
            rows = lab.fixtures(root, 3, True)
            for mode in lab.MODES:
                full = lab.observe(rows, None, root, "daily", mode)["scores"]
                self.assertEqual(
                    (full["episodes"], full["exact"], full["missed"]), (6, 6, 0)
                )
                gap = lab.observe(rows, None, root, "gap", mode)["scores"]
                self.assertEqual((gap["eligible"], gap["expired"]), (5, 1))
                self.assertEqual((gap["extra"], gap["duplicates"]), (0, 0))
                self.assertEqual(
                    (gap["discovered"], gap["exact"], gap["delayed"]),
                    (5, 5, 3) if mode.startswith("pulse") else (4, 2, 2),
                )

    def test_replay_keeps_registration_and_revalidations(self):
        cases = lab.read()["cases"]
        self.assertEqual(len(cases), 16)
        requests = 0
        for case in cases:
            arms = case["arms"]
            for key, record in arms.items():
                requests += record["total"]["requests"]
                self.assertEqual(record["init"]["cached"], 0)
                self.assertGreater(record["init"]["gzip_bytes"], 0)
                self.assertEqual(
                    bool(record["updates"]["cached"]), not key.startswith("pulse")
                )
            self.assertEqual(
                arms["current_html"]["scores"], arms["current_json"]["scores"]
            )
            self.assertEqual(arms["pulse_html"]["scores"], arms["pulse_json"]["scores"])
        self.assertEqual(requests, 45080)

    def test_bad_byte_count_and_wrong_reentry_fall_out_of_bounds(self):
        for item, key in (
            ("updates", "response_headers"),
            ("init", "request_bytes"),
            ("scores", "exact"),
            ("total", "cached"),
        ):
            data = lab.read()
            data["cases"][0]["arms"]["pulse_json"][item][key] += 1
            with self.assertRaises(ValueError):
                lab.validate(data)
