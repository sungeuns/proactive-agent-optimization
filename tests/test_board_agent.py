"""Replay an offline OpenClaw board capture, including partial JSON and changing ranks."""

import json
import unittest
from copy import deepcopy
from itertools import product

from optional import board_agent as a


class BoardAgentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.saved = json.loads(a.REPORT.read_bytes())
        cls.capture = a.unpack(cls.saved["capture"])
        cls.pages = a.corpus()
        cls.index = a.validate(cls.capture)
        cls.tables = cls.saved["results"]

    def test_capture(self):
        a.verify(self.saved)
        self.assertEqual(len(self.pages), 126)
        self.assertEqual(len(self.index), 504)
        self.assertEqual(sum(r["gets"] for r in self.capture["out"]), 504)
        self.assertEqual(sum(len(r["reads"]) for r in self.capture["out"]), 72)
        self.assertEqual(sum(r["truncated"] for r in self.capture["out"]), 56)
        self.assertEqual(self.saved["pairs"], 72)

    def test_boundaries_and_identity(self):
        self.assertEqual(a.picks(a.board("same")), [95, 99, 100])
        self.assertEqual(a.picks(a.board("same"), 1), [99, 100])
        self.assertEqual(a.picks([a.row(96), a.row(97), a.row(98)]), [])
        self.assertEqual(a.picks([dict(a.row(99), sku="DL-990")]), [])
        self.assertEqual(a.picks([a.row(95), a.row(95)]), [95])
        self.assertEqual(
            a.picks([a.row(95), dict(a.row(95), in_stock=False), a.row(95)]), []
        )
        for patch in (
            {"id": True},
            {"until": "2027-02-30T20:01:00+09:00"},
            {"total_krw": 0},
            {"in_stock": 1},
            {"sku": ""},
            {"until": "2027-03-02T20:01:00"},
        ):
            self.assertFalse(a.valid({**a.row(95), **patch}))

    def test_all_five_fields_and_complete_records(self):
        for mode, limit, view in product(a.MODES, a.LIMITS, a.VIEWS):
            obs = self.index[view, mode, limit, "same", 100, 0]
            full = obs["saved"] or obs["text"]
            if view == "hidden_only":
                self.assertNotIn("total_krw", full)
                self.assertNotIn("배송비", full)
                self.assertIn("SKU DL-100.", full)
                self.assertEqual(a.parse(view, full), [])
            else:
                rows = a.parse(view, full)
                self.assertEqual([x["id"] for x in rows], list(range(1, 101)))
                self.assertEqual(
                    rows[-1],
                    {
                        "id": 100,
                        "sku": "DL-100",
                        "total_krw": 93000,
                        "in_stock": True,
                        "until": "2027-03-02T20:10:01+09:00",
                    },
                )
            if view == "embedded":
                plain = self.index["cards", mode, limit, "same", 100, 0]
                self.assertGreater(obs["bytes"], plain["bytes"])
                self.assertEqual(obs["text"], plain["text"])
                self.assertEqual(obs["saved"], plain["saved"])

    def test_no_guesses_for_incomplete_fields(self):
        raw = self.index["json", "text", 4096, "same", 100, 0]["text"]
        self.assertEqual(a.parse("json", raw), [])
        self.assertEqual(a.parse("json", raw, prefix=True), a.board("same")[:27])
        for view in ["tsv", "brief"]:
            line = a.describe(a.row(95), view)
            self.assertEqual(a.parse(view, line), [])
            self.assertEqual(a.parse(view, a.HEADER + "\n" + line[:-1]), [])
        description = a.describe(a.row(95), "cards")
        self.assertEqual(
            a.parse("cards", description.replace("95,000원", "94,000원")), []
        )
        self.assertEqual(
            a.parse("sentence", a.describe(a.row(95), "sentence")[:-5]), []
        )

    def test_cost_and_exact_counts(self):
        for mode in a.MODES:
            for view, short, normal, reads in [
                ("cards", 13, 73, 2),
                ("embedded", 13, 73, 2),
                ("hidden_only", 0, 0, 1),
                ("sentence", 46 if mode == "text" else 45, 100, 1),
                ("brief", 100, 100, 0),
                ("json", 27, 100, 1),
                ("tsv", 100, 100, 0),
            ]:
                trial = self.tables[f"{view}/{mode}/4096"]
                self.assertEqual(trial["single"]["exact"], short)
                self.assertEqual(
                    self.tables[f"{view}/{mode}/default"]["single"]["exact"], normal
                )
                self.assertEqual(
                    trial["single"]["tail_exact"], 6 if short == 100 else 0
                )
                self.assertEqual(trial["read"]["reads"], reads)
                self.assertEqual(trial["read"]["gets"], 1)
                self.assertEqual(
                    trial["read"]["exact"], 0 if view == "hidden_only" else 100
                )
                self.assertEqual(trial["quarter"]["gets"], 4)
                if view in ("cards", "embedded"):
                    self.assertEqual(trial["quarter"]["exact"], 52)
                    self.assertEqual(trial["quarter_read"]["reads"], 4)
                if view != "hidden_only":
                    self.assertEqual(trial["tens"]["exact"], 100)
                    self.assertEqual(trial["last_ten"]["tail_exact"], 6)
                    self.assertEqual(trial["reversed"]["selected"], [95, 99, 100])
                    self.assertEqual(trial["shifted"]["rows"], 100)
                    self.assertEqual(trial["shifted"]["unique"], 99)
                    self.assertEqual(trial["shifted"]["missed"], [100])
                for strategy in trial.values():
                    self.assertEqual(strategy["wrong"], [])

    def test_no_implicit_free_delivery_or_infinite_deadline(self):
        partial = self.saved["hidden"]
        self.assertEqual(partial["visible_id_sku_stock"], 100)
        self.assertEqual(partial["base_differs"], 75)
        self.assertEqual(partial["unsafe_wrong"], [98])
        self.assertEqual(partial["alternate_gets"], 1)
        self.assertEqual(partial["alternate_last_ten"]["tail_exact"], 6)
        self.assertEqual(partial["alternate_last_ten"]["selected"], [95, 99, 100])

    def test_updates_can_both_add_and_invalidate(self):
        shifts = self.saved["challenge"]
        self.assertEqual(shifts["old_against_new"]["wrong"], [99, 100])
        self.assertEqual(shifts["old_against_new"]["missed"], [96, 97])
        self.assertEqual(shifts["confirm_picks"]["selected"], [95])
        self.assertEqual(shifts["confirm_picks"]["missed"], [96, 97])
        self.assertEqual(shifts["id_only"]["wrong"], [100])
        self.assertEqual(shifts["confirm_page"]["selected"], [95, 96, 97])
        self.assertEqual(shifts["after_second"]["selected"], [96, 97])

    def test_evidence_and_summary_integrity(self):
        for field, value in [
            ("gets", 2),
            ("text", "zero"),
            ("bytes", 0),
            ("truncated", False),
            ("reads", []),
        ]:
            tampered = deepcopy(self.capture)
            tampered["out"][0][field] = value
            with self.assertRaises(ValueError):
                a.validate(tampered)
        tampered = deepcopy(self.saved)
        tampered["results"]["brief/text/4096"]["single"]["exact"] = 99
        with self.assertRaises(ValueError):
            a.verify(tampered)
