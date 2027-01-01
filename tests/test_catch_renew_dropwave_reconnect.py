"""Offline, independent checks of server/client pairing and identity across gaps."""

import copy
import itertools
import json
import unittest
from unittest.mock import patch

from optional import catch_renew_dropwave_reconnect as study


class ReconnectTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = study.frozen()
        cls.result = study.audit(cls.raw)

    def test_cursor_and_retry(self):
        overall = self.result["all"]
        self.assertEqual(
            [
                overall[k]
                for k in (
                    "trials",
                    "reconnect",
                    "headers",
                    "repeat",
                    "withdrawn",
                    "cancelled",
                    "quotes",
                    "stream_bytes",
                )
            ],
            [52, 48, 44, 48, 4, 4, 32, 79492],
        )
        self.assertEqual(
            self.result["wait_ms"], {240: [244, 244, 245], 600: [604, 604, 606]}
        )
        for row in self.raw["trials"]:
            if len(row["requests"]) == 1:
                self.assertEqual(row["plan"]["name"], "withdraw")
                self.assertNotIn("cart", row)
                continue
            head, reply = row["requests"]
            messages = row["client"]["received"]
            self.assertEqual(messages[0]["id"] or None, reply["header"])
            self.assertIsNone(head["header"])
            self.assertEqual(messages[1]["id"], messages[2]["id"])
            displays = row["client"]["display"]
            self.assertEqual(len({m["mode"] for m in displays}), len(displays))

    def test_method_parity_and_timing(self):
        keys = ["entries", "at_reconnect", "at_check", *study.MODES]
        for mask, expected in [
            (self.result["all"], [40, 28, 26, 10, 26, 18, 18, 26]),
            (self.result["by_retry"][240], [20, 16, 14, 6, 14, 10, 10, 14]),
            (self.result["by_retry"][600], [20, 12, 12, 4, 12, 8, 8, 12]),
        ]:
            self.assertEqual([mask[k] for k in keys], expected)
        by_case = self.result["by_case"]
        for name, summary in by_case.items():
            self.assertEqual(summary["markup"], summary["numeric"])
            self.assertEqual(summary["peak"], summary["hybrid"])
            if name not in ("trim", "reset"):
                self.assertEqual(summary["numeric"], summary["peak"])
            else:
                self.assertEqual((summary["numeric"], summary["peak"]), (0, 4))
        for name in ("return", "further"):
            self.assertEqual(by_case[name]["plain"], 0)
            self.assertEqual(by_case[name]["markup"], 4)
        for name in ("expired", "closing", "cancel", "withdraw", "equal", "lower"):
            self.assertTrue(all(by_case[name][key] == 0 for key in study.MODES))

    def test_every_replay_uses_only_visible_current_prices(self):
        for row in self.raw["trials"]:
            log = row["client"]
            if not log["display"]:
                continue
            self.assertIsNone(log["withdrawn"])
            for item in log["display"]:
                prior = [f["amount"] for f in row["frames"] if f["at"] <= item["at"]]
                self.assertLessEqual(prior[-1], 110000)
                self.assertGreater(max(prior[:-1]), 110000)
                self.assertEqual(prior[-1], row["cart"]["amount"])
                self.assertEqual(item["text"], f"{prior[-1]:,}원")
                self.assertEqual(len(prior), row["cart"]["rev"])

    def test_one_common_start_and_one_current_opportunity_only(self):
        # Check only presence, not the number of expired entries or their identifiers.
        for n in range(2, 8):
            for seq in itertools.product((95000, 110000, 110001), repeat=n):
                past, now = seq[:-1], seq[-1]
                end = now <= 110000 and max(past) > 110000
                eligible = False
                for a, b in itertools.pairwise(seq):
                    if b > 110000:
                        eligible = False
                    elif a > 110000:
                        eligible = True
                self.assertEqual(eligible, end)
        # A peak older than this registration would invent a crossing.
        prefix = [120000, 100000, 95000]
        self.assertGreater(max(prefix[:-1]), 110000)
        self.assertLessEqual(max(prefix[1:-1]), 110000)

    def test_no_dependency_on_an_external_store_or_past_archive(self):
        with patch.object(
            study.capture, "PRIOR", study.capture.ROOT / "missing-woo-sample"
        ):
            self.assertEqual(study.compute(), self.result)

    def test_tamper_behind_the_pin(self):
        for i, path, bad in [
            (0, ("requests", 1, "header"), None),
            (0, ("client", "received", 2, "id"), "3"),
            (2, ("client", "plan", "candidates", "plain"), True),
            (4, ("client", "display"), [{"mode": "plain"}]),
            (6, ("requests", 1, "batch", "markup"), []),
            (8, ("client", "display", 0, "text"), "105,000원"),
            (10, ("client", "plan", "latest"), [2, 105000]),
            (14, ("cart", "amount"), 110000),
            (16, ("cart", "rev"), 2),
            (18, ("requests", 1, "batch", "numeric"), []),
            (20, ("requests", 1, "header"), "1"),
            (22, ("client", "withdrawn"), None),
            (24, ("client", "withdrawn"), 1),
            (0, ("client", "errors", 0, "state"), 2),
        ]:
            with self.subTest(trial=i, change=path):
                data = copy.deepcopy(self.raw)
                item = data["trials"][i]
                for field in path[:-1]:
                    item = item[field]
                item[path[-1]] = bad
                with self.assertRaises(ValueError):
                    study.audit(data)
        data = json.loads(study.capture.MAIN.read_bytes())
        data["products"]["100000"]["cart"] = 100001
        with self.assertRaises(ValueError):
            study.audit(data)
