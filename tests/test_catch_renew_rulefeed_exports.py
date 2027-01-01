"""Independent observations of the three local native exports. No live shop."""

import csv
import io
import json
import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from optional import catch_renew_rulefeed_exports as exports


def decode(raw):
    return {int(item["id"]): item for item in csv.DictReader(io.StringIO(raw))}


class RuleFeedExportsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.object(exports.plug, "shop", side_effect=AssertionError("no lab")):
            cls.dataset = exports.frozen()
        cls.old = decode(cls.dataset["before"])
        cls.new = decode(cls.dataset["after"])
        cls.large = decode(cls.dataset["large"])

    def test_raw_preservation_and_defaults(self):
        for stage, size, n in (
            ("before", 5940, 13),
            ("after", 5942, 13),
            ("large", 49608, 123),
        ):
            raw = self.dataset[stage]
            with self.subTest(stage=stage):
                self.assertEqual(len(raw.encode("utf-8")), size)
                rows = list(csv.reader(io.StringIO(raw)))
                self.assertEqual(len(rows), n + 1)
                self.assertTrue(all(len(r) == 30 for r in rows))
                self.assertEqual([r[1] for r in rows[1:4]], ["0"] * 3)
                self.assertTrue(all(r[2] == "0" for r in rows[1:]))
                self.assertIn("Bulk/tiered discount - sample", rows[2])

    def test_actual_ajax_and_helper_types(self):
        self.assertIn('"두 개, ""오전"" 할인"', self.dataset["before"])
        self.assertEqual(self.old[4], self.new[4])
        self.assertEqual(self.old[4]["title"], '두 개, "오전" 할인')
        for index, value, qty, pct in [(4, "10", "2", "10"), (5, 10, 2, 10)]:
            item = self.old[index]
            self.assertEqual(json.loads(item["filters"])[0]["value"], [value])
            bulk = json.loads(item["bulk_adjustments"])
            self.assertEqual(
                bulk["ranges"],
                [
                    {
                        "type": "percentage",
                        "from": qty,
                        "to": qty,
                        "value": pct,
                        "label": "",
                    }
                ],
            )
            self.assertEqual("cart_label" in bulk, index == 4)

    def test_exact_delta_by_identity(self):
        self.assertEqual(set(self.old) - set(self.new), {8})
        self.assertEqual(set(self.new) - set(self.old), {14})
        self.assertEqual(self.old[7] | {"enabled": "0"}, self.new[7])
        diffs = {}
        for key in self.old.keys() & self.new.keys():
            diff = {
                col for col in self.old[key] if self.old[key][col] != self.new[key][col]
            }
            if diff:
                diffs[key] = diff - {"modified_on"}
        self.assertEqual(
            diffs,
            {
                5: {"bulk_adjustments"},
                6: {"bulk_adjustments"},
                7: {"enabled"},
                9: {"priority", "date_from", "date_to"},
                10: {"priority"},
                11: {"priority"},
                12: {"priority"},
                13: {"priority", "filters"},
            },
        )
        self.assertEqual(
            json.loads(self.new[5]["bulk_adjustments"])["ranges"][0]["value"], 15
        )
        self.assertEqual(
            json.loads(self.new[6]["bulk_adjustments"])["ranges"][0]["from"], 3
        )
        self.assertEqual(
            int(self.new[9]["date_from"]) - int(self.old[9]["date_from"]), 1800
        )
        self.assertEqual(
            json.loads(self.new[13]["filters"])[0]["value"], [self.dataset["other"]]
        )

    def test_schedule_scope(self):
        self.assertEqual(self.dataset["offset"], 32400)
        self.assertEqual(self.dataset["zone"], "Asia/Seoul")
        self.assertEqual(self.old[12]["date_from"], self.old[12]["date_to"])
        self.assertEqual(self.old[12]["date_to"], "")
        self.assertEqual(
            json.loads(self.old[11]["conditions"])[0]["type"], "cart_subtotal"
        )
        self.assertEqual(json.loads(self.old[10]["filters"])[0]["value"], [11])
        self.assertEqual(self.dataset["product"], 10)
        self.assertEqual(self.old[4]["date_from"], "1956560400")
        self.assertEqual(self.old[4]["date_to"], "1956561000")

    def test_separate_volume_is_not_a_continuation(self):
        self.assertEqual(len(self.large), 123)
        start = int(datetime(2032, 1, 1, tzinfo=timezone.utc).timestamp())
        for n in range(4, 124):
            item = self.large[n]
            self.assertEqual(item["enabled"], "1")
            self.assertEqual(json.loads(item["filters"])[0]["value"], [10])
            slot = json.loads(item["bulk_adjustments"])["ranges"][0]
            self.assertEqual((slot["from"], slot["to"]), (2, 2))
            self.assertEqual(int(item["date_from"]) - 32400, start)
            self.assertEqual(int(item["date_to"]) - 32400, start + 600)
            start += 3600
        self.assertNotEqual(self.large[4]["title"], self.old[4]["title"])

    def test_disallow_unexplained_differences(self):
        raw = self.dataset["before"]
        for changed in (
            raw + raw.splitlines(keepends=True)[-1],
            raw.replace("1956560400", "1956528000"),
            raw.replace('""from"":""2""', '""from"":2'),
            raw.replace("id,enabled,deleted", "id,enabled", 1),
        ):
            self.assertNotEqual(raw, changed)
            with self.assertRaises(ValueError):
                exports.verify(self.dataset | {"before": changed})
        with self.assertRaises(ValueError):
            exports.verify(self.dataset | {"offset": 0})
