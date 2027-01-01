"""Offline checks of actual time, schedule controls and timed-out response vetoes."""

import json
import subprocess
import sys
import unittest
from copy import deepcopy

from optional import catch_renew_warmquote_schedule as schedule


class Boundaries(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = schedule.frozen()
        cls.rows = {r["name"]: r for r in cls.data["rows"]}

    def test_actual_edges(self):
        rows = [
            self.rows[name] for name in ("prior", "first", "middle", "last", "expired")
        ]
        start = rows[1]["target"]
        for r, shift, active in zip(
            rows, (-1, 0, 2, 4, 5), (False, True, True, True, False), strict=True
        ):
            tick = start + shift
            self.assertEqual(r["events"], {"product": 0, "rule": 0, "dirty": 0})
            self.assertEqual(r["sql"][0][1:], [tick + 32400] * 2)
            self.assertEqual(r["finish"] // 1000000, tick)
            self.assertEqual(r["quote"]["cart"]["total"], 269800 if active else 289000)
            self.assertEqual(bool(r["quote"]["surface"]), active)
            self.assertEqual(r["quote"]["units"], [96000, 97000])
        self.assertEqual(sum(r["events"]["dirty"] for r in self.rows.values()), 6)

    def test_edited_schedule_and_withdrawal(self):
        proposed = self.rows["propose"]["stored"]
        revised = self.rows["revise"]["stored"]
        self.assertEqual(proposed[0], revised[0])
        self.assertEqual(proposed[2] + 3, revised[2])
        self.assertEqual(proposed[3], revised[3])
        self.assertEqual(
            [
                self.rows[k]["quote"]["cart"]["total"]
                for k in ("old", "new", "withdrawn")
            ],
            [289000, 273640, 289000],
        )
        self.assertEqual(self.rows["cancel"]["stored"], [revised[0], 0, *revised[2:]])
        during = self.rows["new"]
        now = self.rows["withdrawn"]["finish"]
        self.assertTrue(schedule.usable(during, now, same_revision=True))
        self.assertFalse(schedule.usable(during, now, same_revision=False))
        self.assertFalse(schedule.usable(during, now, same_revision=None))

    def test_upper_edge_is_strict(self):
        last = self.rows["last"]
        limit = self.rows["expired"]["target"] * 1000000
        self.assertTrue(schedule.usable(last, limit - 1, same_revision=True))
        self.assertFalse(schedule.usable(last, limit, same_revision=True))
        previous = self.rows["prior"]
        start = self.rows["first"]["target"] * 1000000
        self.assertFalse(schedule.usable(previous, start, same_revision=True))
        self.assertTrue(schedule.usable(previous, start - 1, same_revision=True))

    def test_expired_late_reply(self):
        late = self.rows["overrun"]
        limit = (late["target"] + 1) * 1000000
        self.assertEqual(limit - late["sql"][0][0], 564380)
        self.assertEqual(late["render"] - limit, 50160)
        self.assertEqual(late["finish"] - limit, 123873)
        self.assertIn("86,400", late["quote"]["surface"])
        self.assertEqual(late["quote"]["cart"]["total"], 269800)
        self.assertFalse(schedule.usable(late, late["finish"], same_revision=True))
        self.assertEqual(self.rows["fresh"]["quote"]["cart"]["total"], 289000)

    def test_utc_control(self):
        row = self.rows["utc"]
        self.assertLess(row["stored"][2], row["target"])
        self.assertGreater(row["stored"][3], row["target"])
        self.assertGreater(row["sql"][0][1], row["stored"][3])
        self.assertEqual(row["quote"]["cart"]["total"], 289000)
        self.assertEqual(row["quote"]["surface"], "")

    def test_counterfactual_replay(self):
        summary = schedule.replay(self.data)
        self.assertEqual((summary["reads"], summary["saves"]), (11, 6))
        self.assertEqual(summary["rejectedAtFinish"], ["overrun"])
        for key, n, hits, errors in [
            ("saveOnly", 1, 0, 3),
            ("startOnly", 2, 1, 1),
            ("bothEdges", 3, 1, 0),
            ("eachSample", 5, 1, 0),
        ]:
            actual = summary["firstWindowReplay"][key]
            self.assertEqual(
                (len(actual["reads"]), actual["exact"], actual["outdated"]),
                (n, hits, errors),
            )

    def test_bad_evidence(self):
        for name, path, value in [
            ("first", ["events", "dirty"], 1),
            ("first", ["target"], 0),
            ("first", ["quote", "surface"], ""),
            ("middle", ["quote", "cart", "total"], 289000),
            ("cancel", ["stored", 1], 1),
            ("withdrawn", ["sql", 0, 1], 0),
            ("overrun", ["render"], self.rows["overrun"]["entry"]),
            ("fresh", ["versions", 2], "other"),
            ("utc", ["offset"], 0),
        ]:
            with self.subTest(key=name, path=path):
                obj = deepcopy(self.data)
                row = next(r for r in obj["rows"] if r["name"] == name)
                for key in path[:-1]:
                    row = row[key]
                row[path[-1]] = value
                with self.assertRaises(ValueError):
                    schedule.replay(obj)

    def test_default_is_offline(self):
        raw = subprocess.check_output(
            [sys.executable, "-B", "-S", "-m", schedule.__name__], cwd=schedule.ROOT
        )
        self.assertEqual(json.loads(raw), schedule.replay(self.data))
