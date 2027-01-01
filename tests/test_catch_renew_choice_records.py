"""Check each hand-scored first opportunity against its entire retained history."""

import json
import unittest
from unittest.mock import patch

from optional import catch_renew_choice_records as records


def first_matches(session, goal):
    result = [[] for _ in session["snapshots"]]
    for index, sku in enumerate(records.SKU):
        history = [s["items"][index] for s in session["snapshots"]]
        if sku == "OW-H":
            history = history[:2]
        for i in range(1, len(history)):
            item = history[i]
            if not item["available"] or item["price"] > 100000:
                continue
            if goal == "save":
                if history[0]["price"] - item["price"] < 1000:
                    continue
            else:
                # Look backward to the start of this continuous affordable interval.
                j = i - 1
                while (
                    j >= 0 and history[j]["available"] and history[j]["price"] <= 100000
                ):
                    j -= 1
                if j < 0 or not history[j]["available"]:
                    continue
            bill = session["bills"][i][sku]
            if bill.get("total") == item["price"] and bill["status"] == 201:
                result[i].append(sku)
                break
    return result


class ChoiceRecords(unittest.TestCase):
    def test_two_stores_both_zones_all_rows_and_confirmed_events(self):
        data = records.sessions()
        self.assertEqual(
            [(s["shop"], s["zone"]) for s in data],
            [
                ("demo1", "04524"),
                ("demo1", "63122"),
                ("demo2", "04524"),
                ("demo2", "63122"),
            ],
        )
        for sample in data:
            self.assertEqual(
                set(sample), {"shop", "zone", "snapshots", "bills", "oracle"}
            )
            self.assertEqual(len(sample["snapshots"]), 9)
            self.assertEqual(len(sample["bills"]), 9)
            for row in sample["bills"]:
                self.assertEqual(tuple(row), records.SKU)
            self.assertEqual(
                sample["oracle"],
                {goal: first_matches(sample, goal) for goal in ("save", "return")},
            )
            for events in sample["oracle"].values():
                self.assertEqual(sum(map(len, events)), 6)
                self.assertEqual(events[3], ["OW-C", "OW-F"])
            self.assertEqual(sample["bills"][2]["OW-F"]["fee"], 1)
            self.assertEqual(sample["bills"][2]["OW-C"]["error"], records.HELD)
            self.assertEqual(sample["bills"][1]["OW-D"]["error"], records.OUT)
        for left, right in zip(data[:2], data[2:], strict=True):
            self.assertEqual(left["bills"], right["bills"])
            self.assertEqual(left["oracle"], right["oracle"])
            self.assertLess(left["snapshots"][-1]["at"], right["snapshots"][0]["at"])

    def test_archive_and_plan_pins(self):
        with (
            patch.object(records, "PIN", "0" * 64),
            self.assertRaisesRegex(ValueError, "archive"),
        ):
            records.sessions()
        with (
            patch.object(records, "sources", return_value={}),
            self.assertRaisesRegex(ValueError, "source"),
        ):
            records.sessions()

    def test_corrupt_evidence_rejected_even_without_outer_hash(self):
        raw = records.ARCHIVE.read_bytes()
        for path, value in [
            (("versions", "woocommerce"), "0"),
            (("end", 0), 1),
            (("metrics", 0, 0), 2),
            (("stages", 1, "state", "counts", 2), True),
            (("stages", 1, "state", "at"), 1),
            (("stages", 1, "export", "at"), 1),
            (("stages", 1, "export", "bytes"), 1),
            (("stages", 2, "public", "held", "OW-C"), 0),
            (("stages", 2, "public", "items", "OW-D", 2), 1),
            (("stages", 2, "public", "rates", "63122"), 4000),
            (("stages", 2, "quotes", "63122", "OW-C", "bill", "error"), records.OUT),
            (("stages", 2, "quotes", "63122", "OW-F", "bill", "fee"), 0),
            (("stages", 2, "quotes", "04524", "OW-A", "trace", 0, 2), 201),
            (("stages", 2, "quotes", "04524", "OW-A", "ns"), 1),
            (("stages", 2, "quotes", "04524", "OW-A", "ns"), 50_000_000_000),
        ]:
            doc = json.loads(raw)
            node = doc["runs"][0]
            for key in path[:-1]:
                node = node[key]
            node[path[-1]] = value
            with self.subTest(path=path), self.assertRaises(ValueError):
                records.audit(doc)

    def test_rehashed_csv_drift_and_conversion_error(self):
        doc = json.loads(records.ARCHIVE.read_bytes())
        export = doc["runs"][1]["stages"][6]["export"]
        export["csv"] = export["csv"].replace("96000", "96001", 1)
        export["sha256"] = records.digest(export["csv"].encode())
        with self.assertRaisesRegex(ValueError, "CSV product"):
            records.audit(doc)
        snapshots = records.sessions()[0]["snapshots"]
        snapshots[3]["items"][2]["available"] = False
        with (
            patch.object(records, "convert", return_value=snapshots),
            self.assertRaisesRegex(ValueError, "normalized CSV"),
        ):
            records.sessions()

    def test_order_and_completeness(self):
        for change in ("reverse", "missing", "surplus", "metrics"):
            doc = json.loads(records.ARCHIVE.read_bytes())
            run = doc["runs"][1]
            stage = run["stages"][-1]
            if change == "reverse":
                stage["quotes"] = dict(reversed(stage["quotes"].items()))
            elif change == "missing":
                run["stages"].pop()
            elif change == "surplus":
                run["metrics"].append(run["metrics"][-1])
            else:
                run["metrics"].pop()
            with self.subTest(change=change), self.assertRaises(ValueError):
                records.audit(doc)
