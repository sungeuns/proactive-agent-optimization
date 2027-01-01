"""Check price controls, capture bounds and the frozen publisher audit offline."""

import hashlib
import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from optional import publisher as p

HEADER = "appid,cc,currency,initial,final,discount_pct,is_free\n"


def csv(*rows):
    return (HEADER + "".join(r + "\n" for r in rows)).encode()


class Publisher(unittest.TestCase):
    def test_sen_price_and_unknowns(self):
        sample = csv(
            "1,us,USD,990,290,71,0",
            "1,jp,JPY,99000,29000,71,0",
            "2,jp,JPY,10000,4901,51,0",
            "3,jp,,0,0,0,1",
            "4,jp,USD,10000,8000,20,0",
            "5,jp,JPY,10000,5000,50,0",
            "5,jp,JPY,10000,5000,50,0",
            "6,jp,JPY,10000,ABC,50,0",
            "7,jp,JPY,10000,10100,0,0",
            "8,jp,JPY,10000,9000,108,0",
        )
        obs = p.snapshot(sample, range(1, 10))
        self.assertEqual(obs.pop(1), (990, 290, 71))
        self.assertEqual(obs, dict.fromkeys(range(2, 10)))

    def test_fail_on_schema_drift(self):
        for sample in (b"price\n", csv("1,jp,JPY"), csv("01,jp,JPY,9000,1000,89,0")):
            with self.assertRaises(ValueError):
                p.snapshot(sample)

    def test_casework(self):
        values = p.compare(
            [(1, 10, 4, 60), (2, 11, 4, 63), (3, 12, 9, 25)],
            {1: (10, 4, 59), 2: None, 3: (12, 12, 0)},
        )
        self.assertEqual(values["same_sale"], 1)
        self.assertEqual(values["same_all"], 0)
        self.assertEqual(values["unknown"], 1)
        self.assertEqual(values["at_advertised_regular"], 1)

    def test_percent_counterexamples(self):
        rows = [(1, 905, 136, 85), (2, 400, 67, 83), (3, 4990, 3742, 25)]
        result = p.rounding(rows)
        self.assertEqual(
            result["floor"],
            {"exact": 1, "miss_at_sale": 1, "false_hit_at_one_yen_less": 1},
        )
        self.assertEqual(result["half_up"]["miss_at_sale"], 2)
        self.assertEqual(result["ceiling"]["miss_at_sale"], 2)

    def test_denominator_filter_and_changed_total(self):
        excluded = p.NOTICES["october"][0][0]
        first = {
            1: (10, 5, 50),
            2: (10, 6, 40),
            3: (12, 3, 75),
            4: (10, 10, 0),
            5: None,
            excluded: (20, 10, 50),
        }
        after = {1: (10, 6, 40), 3: (12, 2, 83)}
        comparison = p.transfer(first, after)
        self.assertEqual(comparison["discounted"], 3)
        self.assertEqual(
            comparison["next_sample"],
            {"unknown": 1, "same": 0, "higher": 1, "lower": 1},
        )

    def test_entire_capture_on_expected_side(self):
        start, end = map(datetime.fromisoformat, p.WINDOWS["october"][:2])
        file = "2026-10-08_1659.csv"
        record = {"start": "2026-10-08T16:59:00Z", "end": "2026-10-08T17:00:00Z"}
        for after in (True, False):
            with self.assertRaises(ValueError):
                p.window(file, record, start, end, after)
        p.window(file, {**record, "end": "2026-10-08T16:59:59Z"}, start, end, False)
        p.window(
            "2026-10-08_1700.csv", {**record, "start": record["end"]}, start, end, True
        )

    def test_incomplete_fixture_and_hash_mismatch(self):
        manifest = json.loads(p.MANIFEST.read_bytes())
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            for clock in p.WINDOWS["october"][-1]:
                name = f"2026-{clock}.csv"
                (record,) = [
                    m for m in manifest["files"] if m["path"].endswith("/" + name)
                ]
                raw = csv("1446780,jp,JPY,399000,39900,90,0")
                (folder / name).write_bytes(raw)
                record["sha256"] = hashlib.sha256(raw).hexdigest()
            report = p.audit("october", manifest, folder)
            self.assertEqual(report["all_in_window_samples_exact"], 1)
            self.assertEqual(len(report["after_window_sale_comparison"]["unknown"]), 12)
            (folder / name).write_bytes(b"edited")
            with self.assertRaisesRegex(ValueError, "hash"):
                p.audit("october", manifest, folder)

    def test_published_counts(self):
        data = json.loads(p.OUTPUT.read_bytes())
        manifest = json.loads(p.MANIFEST.read_bytes())
        self.assertEqual(data["revision"], manifest["revision"])
        self.assertEqual(data["unique_apps"], 17)
        for key, n, unchanged, other, errors in (
            ("october", 13, 5, 25021, 60),
            ("december", 9, 9, 5734, 11),
        ):
            report = data["events"][key]
            self.assertEqual(n, len(p.NOTICES[key]))
            self.assertEqual(n, report["all_in_window_samples_exact"])
            self.assertEqual(report["percent_only"], p.rounding(p.NOTICES[key]))
            for sample in report["in_window"].values():
                self.assertEqual(sample["same_all"], n)
                self.assertEqual(sample["unknown"], 0)
            post = report["after_window_sale_comparison"]
            self.assertEqual(len(post["unchanged"]), unchanged)
            self.assertEqual(len(post["return_to_regular"]), n - unchanged)
            self.assertCountEqual(
                post["unchanged"] + post["return_to_regular"],
                [row[0] for row in p.NOTICES[key]],
            )
            broad = report["other_japanese_quotes"]
            self.assertEqual(sum(broad["next_sample"].values()), other)
            self.assertEqual(broad["percent_only"]["floor"]["exact"], other - errors)
            for method in broad["percent_only"].values():
                self.assertEqual(sum(method.values()), other)
