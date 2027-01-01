"""Check cart delivery groups separately from the public price comparison."""

import unittest
from copy import deepcopy

from optional import markup_flight_kit as kit


class RushTests(unittest.TestCase):
    def test_all_24_carts_and_display_order(self):
        for run in kit.RUNS:
            data = kit.parse(kit.measured(run).read_bytes())
            trials = kit.check_rush(run, data)
            ids = list(range(24))
            if run == "repeat":
                ids.reverse()
            for row, trial in zip(data["rows"], trials, strict=True):
                self.assertEqual(trial["shown"], ids[: trial["hits"]])
                self.assertEqual(trial["hits"] % row["size"], 0)
                self.assertEqual(
                    trial["hits"],
                    sum(
                        len(g["screens"])
                        for g in row["groups"]
                        if g["ack"] is not None and g["ack"] < 3000000
                    ),
                )
                self.assertEqual(len(row["batches"]), 6)
                self.assertEqual(len(row["groups"]) * row["size"], 24)
                self.assertEqual(len(row["quotes"]), 1)

    def test_reject_malformed_delivery_evidence(self):
        record = kit.parse(kit.measured("first").read_bytes())
        trial = next(
            i
            for i, r in enumerate(record["rows"])
            if r["size"] == 4 and r["groups"][0]["screens"]
        )
        for path, value in (
            (["quoteCount"], 0),
            (["plan_sha256"], ""),
            (["rows", trial, "batches", 1], 1),
            (["rows", trial, "release"], -10),
            (["rows", trial, "checks", 0], 7),
            (["rows", trial, "groups", 0, "screens", 0, "id"], 7),
            (["rows", trial, "groups", 0, "screens", 0, "visible"], False),
            (["rows", trial, "groups", 0, "receipt"], 0),
            (["rows", trial, "groups", 0, "ack"], None),
            (["rows", trial, "groups", 1, "checks", 0], 0),
            (["rows", trial, "carts", 23, "fee"], 1),
            (["rows", trial, "groups", 0, "done"], 0),
            (["rows", trial, "done"], 1),
        ):
            data = deepcopy(record)
            obj = data
            for key in path[:-1]:
                obj = obj[key]
            obj[path[-1]] = value
            with self.subTest(path=path), self.assertRaises(ValueError):
                kit.check_rush("first", data)

    def test_wait_does_not_include_boundary(self):
        self.assertEqual(kit.window([1099, 100, 1100, 1101], 1, 1), (3, 3000))
        self.assertEqual(kit.window([0, 0, 0], 10, 0), (4, 0))
        self.assertEqual(kit.window([10, 10, 110], 10, 1), (3, 3000))
