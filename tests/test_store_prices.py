"""Small in-memory controls and arithmetic checks on published aggregate files."""

import copy
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from optional import store_agent
from optional import store_followup as extra
from optional import store_prices as main


class PriceTests(unittest.TestCase):
    def test_inputs_offline_by_default_and_reject_unexpected_data(self):
        from optional import store_inputs

        with (
            TemporaryDirectory() as folder,
            patch.object(store_inputs, "urlopen") as network,
        ):
            with self.assertRaises(ValueError):
                store_inputs.check(Path(folder))
            network.assert_not_called()
            target = Path(folder) / "2026-09-24_1149.csv"
            target.write_bytes(b"old")
            with self.assertRaises(ValueError):
                store_inputs.check(Path(folder), fetch=True)
            self.assertEqual(target.read_bytes(), b"old")
            network.assert_not_called()

    def test_offline_claims(self):
        panels = [
            v["badge"]["20"] for v in json.loads(extra.REPORT.read_bytes()).values()
        ]
        page = (main.ROOT / "docs" / "discount.ko.html").read_text(encoding="utf8")
        counts = [sum(p["known"] for p in panels), sum(p["qualifying"] for p in panels)]
        counts.extend(
            sum(p["false_label_detail"][k] for p in panels)
            for k in ("lowered", "unchanged", "increased")
        )
        counts.extend(
            sum(p["rules"]["label"][k] for p in panels)
            for k in ("false", "candidates", "missed")
        )
        self.assertEqual(counts, [738712, 360754, 1921, 79824, 613, 82358, 443106, 6])
        for value in counts:
            self.assertIn(f"{value:,}", page)
        self.assertEqual(sum(p["next_observation"]["lost"] for p in panels), 0)
        self.assertEqual(sum(p["next_observation"]["lowered"] for p in panels), 24)
        self.assertEqual(sum(p["next_observation"]["raised"] for p in panels), 1)

    def test_source_schema_and_conflicts(self):
        def row(i=1, price="42", cur="USD", free="0"):
            return [str(i), "us", cur, "65", price, "35", free]

        badges = {}
        rows = iter(
            [
                main.HEADER,
                row(),
                row(),
                row(2),
                row(2, "41"),
                row(2),
                row(3, cur="JPY"),
                row(4, price="0"),
                row(5, free="1"),
            ]
        )
        prices, counts = main.read_rows(rows, badges)
        self.assertEqual(prices, {8: 42})
        self.assertEqual(badges[8], 35)
        self.assertEqual(counts["unsupported"], 3)
        self.assertEqual(counts["repeat"], 3)
        with self.assertRaises(ValueError):
            main.read_rows(iter([main.HEADER[::-1]]))

    def test_manifest_event_window_and_duplicates(self):
        data = json.loads(main.MANIFEST.read_bytes())
        self.assertEqual(len(main.validate_files(data)), 27)
        for at, key, value in [
            (3, "end", "2026-10-01T17:00:01Z"),
            (4, "start", "2026-10-01T22:42:00+01:00"),
            (2, "path", data["files"][0]["path"]),
            (2, "end", "2026-10-01T14:00:00Z"),
        ]:
            bad = copy.deepcopy(data)
            bad["files"][at][key] = value
            with self.assertRaises(ValueError):
                main.validate_files(bad)

    def test_unobserved_and_changed_prices(self):
        self.assertTrue(main.qualifies(100, 80))
        self.assertFalse(main.qualifies(101, 81))
        self.assertEqual(main.outcome(100, 80, 79), "different")
        self.assertEqual(main.outcome(100, None, 79), "unknown_read")
        self.assertEqual(main.outcome(100, 80, None), "unknown_follow")
        expected = {"new_exact": 1, "displaced_exact": 0, "lower": 0, "upper": 2}
        labels = {1: "exact", 2: "unknown_read", 3: "unknown_follow", 4: "unknown_read"}
        self.assertEqual(main.comparisons({1, 2, 3}, {2, 4}, labels), expected)

    def test_regional_priority_uses_us_only(self):
        prices = dict.fromkeys(range(8, 32), 100)
        del prices[27]
        apps, flags, orders = main.prioritize(
            prices, {9: 50, 17: 60}, {8: 100, 16: 79, 9: 10}
        )
        self.assertEqual(apps, [8, 16])
        self.assertEqual(flags, set(range(17, 24)))
        self.assertEqual(orders["local_history"][0], 9)
        self.assertEqual(orders["signal_history"][0], 17)
        self.assertEqual(
            main.prioritize(prices, {9: 50, 17: 60}, {8: 100, 16: 79})[2], orders
        )

    def test_badge_has_no_baseline(self):
        result = extra.badge(
            {1: 80, 2: 80, 3: 80, 4: 80, 5: 80},
            {1: 80, 2: 68, 3: 64, 4: 65, 6: 100},
            {1: 80, 2: 68, 3: 65},
            {1: 20, 2: 20, 3: 0, 4: 0},
            {1: 20, 2: 30, 3: 0, 4: 20},
            20,
        )
        self.assertEqual(result["missing_price"], 1)
        self.assertEqual(result["no_baseline"], 1)
        self.assertEqual(result["rules"]["label"]["false"], 3)
        self.assertEqual(result["rules"]["label_and_lower"]["false"], 2)
        self.assertEqual(result["rules"]["new_label"]["false"], 1)
        self.assertEqual(result["rules"]["label"]["missed"], 1)
        self.assertEqual(result["next_observation"]["lost"], 1)

    def test_archived_summaries_agree(self):
        data = json.loads(main.REPORT.read_bytes())
        extra_data = json.loads(extra.REPORT.read_bytes())
        agent = json.loads(store_agent.REPORT.read_bytes())
        self.assertEqual(data["observations"]["rows"], 6300065)
        self.assertEqual(sum(v["compared"] for v in agent.values()), 738712)
        self.assertEqual(sum(v["watches"] for v in agent.values()), 391)
        self.assertEqual(sum(v["receipts"] for v in agent.values()), 135)
        for name, event in data["events"].items():
            for cut, summary in event["cuts"].items():
                a = summary["event"]
                b = extra_data[name]["badge"][cut]
                self.assertEqual(a["qualifying"], b["qualifying"])
                self.assertEqual(a["initial"], b["known"] + b["missing_price"])
                self.assertEqual(
                    sum(b["false_label_detail"].values()), b["rules"]["label"]["false"]
                )
                self.assertEqual(
                    b["rules"]["observed"]["same_later"],
                    summary["retention"]["second"]["same"],
                )
                for row in summary["retention"].values():
                    self.assertEqual(sum(row.values()), a["qualifying"])
            for section in event["targeting"]["budgets"].values():
                options = section["options"]
                self.assertEqual(len({v["cost"] for v in options.values()}), 1)
                for arm, stats in section["signal_history_minus"].items():
                    diff = options["signal_history"]["exact"] - options[arm]["exact"]
                    self.assertEqual(
                        diff, stats["new_exact"] - stats["displaced_exact"]
                    )
                    self.assertLessEqual(stats["lower"], diff)
                    self.assertGreaterEqual(stats["upper"], diff)
            for group in extra_data[name]["overlap"].values():
                for rows in group["budgets"].values():
                    self.assertEqual(
                        len({v["cost"] for v in rows.values() if "cost" in v}), 1
                    )
            single = extra_data[name]["overlap"]["1"]["budgets"]["plus10"]
            self.assertEqual(single["shared"], single["same_clock"])
