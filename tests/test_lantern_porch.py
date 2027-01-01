"""Require page evidence, time order, product identity and the handoff boundary."""

import unittest
from copy import deepcopy

from optional import lantern_porch as study


class Surface(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = study.load()

    def change(self, case, path, value):
        doc = deepcopy(self.doc)
        row = doc["rows"][study.CASES.index(case)]
        *steps, key = path.split(".")
        for step in steps:
            row = row[int(step) if step.isdigit() else step]
        row[int(key) if key.isdigit() else key] = value
        with self.subTest(case=case, path=path), self.assertRaises(RuntimeError):
            study.check(doc)

    def test_both_formats_and_handoffs(self):
        rows = study.check(self.doc)
        for mode in study.MODES:
            same = mode.endswith("_same")
            for kind, answer in (
                ("stable", "within"),
                ("cap", "over"),
                ("rise", "over"),
                ("fall", "within"),
                ("one", "quantity"),
                ("none", "stock"),
            ):
                with self.subTest(mode=mode, kind=kind):
                    expected = answer if same or kind in ("one", "none") else "address"
                    self.assertEqual(
                        {r["verdict"] for r in rows[kind][mode]}, {expected}
                    )
            self.assertEqual(rows["withdrawn"][mode], [])
        self.assertEqual(study.summarize(rows)[390]["n"], 24)

    def test_host_read_is_later_than_first_available_frame(self):
        summary = study.summarize(study.check(self.doc))
        for width, checked, head, one, eligible, zeros in (
            (390, 736.5, 1933.5, 20, 2, 24),
            (1200, 2654.5, -13, 0, 0, 0),
        ):
            results = summary[width]
            self.assertEqual(results["checked"], checked)
            self.assertGreater(checked, results["ready"])
            self.assertEqual(results["head_start"], head)
            self.assertEqual(results["checked_by_1s"], one)
            self.assertEqual(results["within_by_1s"], eligible)
            self.assertEqual(results["details_by_1s"], 0)
            self.assertEqual(results["zeros"], zeros)
            self.assertEqual(results["first_positive_in_budget"], 16)
            self.assertEqual(results["unsupported_by_price_only"], 12)

    def test_zero_observation_cannot_be_silently_removed(self):
        prefix = "opened.json_same.reports.1."
        rep = self.doc["rows"][0]["opened"]["json_same"]["reports"][1]
        self.change("stable", prefix + "trace.money", rep["trace"]["money"][1:])
        self.change("stable", prefix + "trace.money.0.1", False)
        self.change("stable", prefix + "trace.zeroFrames", 0)
        self.change("stable", prefix + "at", rep["begin"] + rep["trace"]["ready"] - 1)

    def test_control_and_page_calls(self):
        self.change("stable", "opened.html_copy.page.copy", False)
        self.change("stable", "opened.json_copy.page.calls.0.address", True)
        self.change("cap", "opened.json_same.page.calls.1.total", "297700")
        self.change("cap", "opened.json_same.page.calls.1.order", False)
        self.change("one", "opened.html_same.page.calls.0.lines.0.1", 2)
        self.change("none", "opened.html_same.page.calls.1.errors", [])
        self.change("cap", "control.0.totals.3", 297700)
        self.change("withdrawn", "opened.html_copy", {"reports": []})

    def test_observation_not_just_server_or_model(self):
        for field, value in (
            ("blocked", 1),
            ("assets", 125),
            ("width", 390),
            ("reduced", 1),
            ("at", 0),
            ("errors", 1),
            ("trace.details", 0),
            ("trace.firstData", 999999),
            ("trace.rows.1.0", 51),
            ("trace.money.0.1", 1),
            ("trace.readyPrice", 9999),
            ("trace.data.currency", "USD"),
            ("trace.endData.free", False),
            ("trace.data.destination", False),
            ("trace.data.prec", False),
            ("verdict", "over"),
        ):
            self.change("stable", "opened.json_same.reports.0." + field, value)
        self.change("stable", "opened.json_copy.reports.1.verdict", "within")
        self.change("stable", "opened.json_copy.reports.1.expanded", None)
        self.change("none", "opened.json_same.reports.0.trace.error", None)

    def test_alert_dates_and_inventory(self):
        self.change("stable", "lanes.html_same.ms", 499)
        self.change("cap", "before.limit", 0)
        self.change("rise", "changed.stock.0.2", 104200)
        self.change("one", "check.counts.drafts", 1)
        self.change("none", "check.counts.reserved", 1)
