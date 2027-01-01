"""Rebuild the published synthetic timing and order comparisons without a calendar."""

import hashlib
import json
import unittest
from copy import deepcopy
from itertools import permutations

from optional.calendar_changes import (
    REPORT,
    UID,
    fixtures,
    phases,
    pick,
    render,
    replay,
)


class CalendarChanges(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        result = json.loads(REPORT.read_bytes())
        cls.native = result["native"]
        cls.summary = result["results"]
        cls.rows = cls.native["rows"]

    def test_measurement_and_computed_totals(self):
        self.assertEqual(replay(self.native), self.summary)
        self.assertEqual(len(self.rows), 19)
        self.assertEqual(sum(len(r["events"]) for r in self.rows.values()), 20)
        for name, items in fixtures().items():
            body = render(items)
            row = self.rows[name]
            self.assertEqual(hashlib.sha256(body).hexdigest(), row["sha256"])
            self.assertTrue(body.endswith(b"END:VCALENDAR\r\n"))
            self.assertNotIn(b"VALARM", body)
            self.assertNotIn(b"ATTENDEE", body)
            self.assertTrue(all(len(line) <= 75 for line in body.split(b"\r\n")))
            self.assertEqual(row["errors"], 0)
            self.assertEqual(row["refresh"], "PT1H")
            self.assertEqual([e["fields"] for e in row["events"]], items)
        for field in ("original", "missing"):
            obs = self.rows[field]["events"][0]
            self.assertEqual(obs["get_sequence"], 0)
            self.assertEqual("SEQUENCE" in obs["fields"], field == "original")

    def test_version_survives_all_permutations_and_duplicates(self):
        for suffix in ("", "_same"):
            for action, expected in (
                ("advance", "20320108T060000Z"),
                ("defer", "20320108T120000Z"),
                ("cancel", "cancelled"),
            ):
                for r in permutations(["change", "original", action + suffix]):
                    for copy in r:
                        for pos in range(4):
                            order = r[:pos] + (copy,) + r[pos:]
                            self.assertEqual(
                                pick(self.rows, order, "version"), expected
                            )
        for name, correct, revived in (
            ("distinct_stamp", [24, 72, 72], [16, 0, 0]),
            ("same_second", [24, 36, 72], [16, 12, 0]),
        ):
            result = [self.summary[name][r] for r in ("arrival", "stamp", "version")]
            self.assertEqual([r["right"] for r in result], correct)
            self.assertEqual([r["revived"] for r in result], revived)
            for row in result:
                self.assertEqual(row["n"], 72)
                self.assertEqual(row["right_start"] + row["stale_start"], 48)
                self.assertEqual(row["cancelled"] + row["revived"], 24)

    def test_prebound_merchant_and_campaign(self):
        foreign = self.rows["foreign"]
        self.assertEqual(foreign["events"][0]["fields"]["UID"], UID)
        self.assertNotEqual(foreign["source"], "seller")
        self.assertEqual(pick(self.rows, ["foreign", "other"], "version"), "hold")
        checks = {k: v["version"] for k, v in self.summary["checks"].items()}
        self.assertEqual(checks["mixed_scope"], "20320108T090000Z")
        self.assertEqual(checks["lost"], "20320108T080000Z")
        self.assertEqual(checks["absent"], "20320108T080000Z")
        self.assertEqual(checks["cancel_then_stale"], "cancelled")
        self.assertEqual(checks["cancel_then_new"], "20320108T140000Z")
        self.assertEqual(checks["repaired"], "20320108T060000Z")
        for name in (
            "conflicting",
            "missing",
            "tentative",
            "recurring",
            "instance",
            "local",
            "day",
        ):
            self.assertEqual(checks[name], "hold")
        self.assertEqual(
            pick(self.rows, ["conflict", "change", "original", "change"], "version"),
            "hold",
        )

    def test_arrival_at_open_and_exclusive_close(self):
        self.assertEqual(
            phases(91, 60), {"before": 60, "during": 30, "miss": 1, "total": 91}
        )
        for p, leads in self.summary["earlier_by_120min"].items():
            for lead, row in leads.items():
                period, n = int(p), int(lead)
                self.assertEqual(row["before"], min(period, n))
                self.assertEqual(row["miss"], max(0, period - n - 30))
                self.assertEqual(row["during"], min(period, n + 30) - min(period, n))
                self.assertEqual(row["total"], period)

    def test_cannot_replace_cancellation_or_origin(self):
        for field in ("STATUS", "UID", "DTEND", "SEQUENCE"):
            modified = deepcopy(self.native)
            modified["rows"]["cancel"]["events"][0]["fields"][field] = "CONFIRMED"
            with self.assertRaises(ValueError):
                replay(modified)
        modified = deepcopy(self.native)
        modified["rows"]["foreign"]["source"] = "seller"
        with self.assertRaises(ValueError):
            replay(modified)
