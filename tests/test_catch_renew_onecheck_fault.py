"""Mutations of the frozen 9-worker SQLite lab, without launching workers."""

import json
import unittest
from copy import deepcopy
from unittest.mock import patch

from optional import catch_renew_onecheck_fault as fault


class FaultAudit(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = fault.OUT.read_bytes()
        cls.doc = json.loads(cls.raw)

    def test_offline_totals_and_timings(self):
        with patch.object(fault.subprocess, "check_output", side_effect=AssertionError):
            report = fault.compute()
        self.assertEqual(report["trials"], 20)
        self.assertEqual(report["processes"], 180)
        self.assertEqual(report["intentional_exits"], 12)
        self.assertEqual(report["approvals"], 14)
        self.assertEqual(report["emit_attempts"], 12)
        self.assertEqual(report["approved_without_emit"], 2)
        for mode, pair in report["by_mode"].items():
            with self.subTest(mode=mode):
                expected = int(mode not in ("giveup", "long", "revoke"))
                self.assertEqual([r["approvals"] for r in pair], [expected] * 2)
                self.assertEqual(
                    [r["emit_attempts"] for r in pair],
                    [expected if mode != "after" else 0] * 2,
                )
        for mode, times in {
            "insert": [3, 8],
            "owner": [604, 608],
            "resolve": [603, 605],
            "slow": [604, 605],
            "replace": [3, 3],
        }.items():
            pair = report["by_mode"][mode]
            self.assertEqual([r["handoff_ms"] for r in pair], times)

    def test_bytes_and_sources(self):
        with patch.object(fault, "OUT") as archive:
            archive.read_bytes.return_value = self.raw + b"\n"
            with self.assertRaisesRegex(ValueError, "fault evidence"):
                fault.compute()
        with (
            patch.object(fault, "sources", return_value={}),
            self.assertRaisesRegex(ValueError, "inputs"),
        ):
            fault.compute()

    def test_record_shape_and_fixed_scenarios(self):
        for path, value in [
            (("trials",), self.doc["trials"][:-1]),
            (("trials", 0, "mode"), "after"),
            (("trials", 0, "primary", 0, 0), True),
            (("trials", 1, "primary", 2), "won"),
            (("trials", 2, "codes", 0), 0),
            (("trials", 3, "codes", 2), False),
            (("trials", 4, "check"), ["bad"]),
            (("trials", 5, "primary", 1, 1), "won"),
            (("trials", 6, "phase"), [["open"]]),
            (("trials", 7, "primary"), self.doc["trials"][0]["primary"]),
            (("trials", 8, "followers", 2, 0, 1), "done"),
            (("trials", 9, "followers"), []),
            (("trials", 10, "start"), self.doc["trials"][9]["start"]),
            (("trials", 19, "unknown"), 0),
        ]:
            with self.subTest(path=path), self.assertRaises(ValueError):
                doc = deepcopy(self.doc)
                node = doc
                for key in path[:-1]:
                    node = node[key]
                node[path[-1]] = value
                fault.audit(doc)

    def test_lease_order_and_competition(self):
        for case in (
            "early retry",
            "bad expiry",
            "second owner",
            "early done",
            "missing emit",
            "extra emit",
            "late",
            "false emit",
        ):
            with self.subTest(case=case), self.assertRaises(ValueError):
                doc = deepcopy(self.doc)
                row = doc["trials"][2]
                winner = next(w for w in row["followers"] if w[1][1] == "owner")
                waiter = next(w for w in row["followers"] if w[1][1] == "wait")
                if case == "early retry":
                    waiter[1][0] = row["primary"][0][2] - 1
                elif case == "bad expiry":
                    waiter[1][2] += 1
                elif case == "second owner":
                    waiter[:] = winner
                elif case == "early done":
                    waiter[1][1:] = ["done", None]
                elif case == "missing emit":
                    winner.pop()
                elif case == "extra emit":
                    winner.append(winner[-1])
                elif case == "late":
                    winner[-1][0] = row["start"] + 1600
                else:
                    primary = doc["trials"][7]["primary"]
                    primary.append([primary[-1][0], "emit", None])
                fault.audit(doc)
