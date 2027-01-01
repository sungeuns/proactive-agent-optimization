import json
import unittest

from optional import catch_renew_firstreturn_crash as trial


class Crash(unittest.TestCase):
    def setUp(self):
        self.data = json.loads(trial.RAW.read_bytes())

    def test_cut_counts(self):
        r = trial.frozen()
        self.assertEqual(
            [
                r[k]
                for k in (
                    "trials",
                    "sigkill",
                    "sql_abort",
                    "parallel_processes",
                    "last_retries",
                    "missing",
                    "duplicate",
                )
            ],
            [16, 14, 2, 128, 16, 6, 0],
        )
        for stage in ("begin", "insert", "update", "abort"):
            self.assertEqual(r["stages"][stage]["retry_cards"], 2)
        for stage in ("commit", "buffer", "received"):
            self.assertEqual(r["stages"][stage]["visible_after"], 0)

    def test_trace_is_not_a_commit(self):
        row = self.data["rows"][2]
        self.assertEqual(row["marker"][-1], [True, 4, 1])
        self.assertEqual(row["before"], trial.BEFORE)
        row["before"] = trial.AFTER
        with self.assertRaises(ValueError):
            trial.verify(self.data)

    def test_pipe_is_not_a_screen(self):
        received = self.data["rows"][5]
        visible = self.data["rows"][6]
        self.assertEqual(received["pipe"], visible["pipe"])
        received["final"] = visible["final"]
        with self.assertRaises(ValueError):
            trial.verify(self.data)

    def test_retry_race(self):
        first = self.data["rows"][0]
        self.assertEqual(first["race"].count(trial.CARD), 1)
        first["race"][first["race"].index(trial.SEEN)] = trial.CARD
        with self.assertRaises(ValueError):
            trial.verify(self.data)

    def test_source_and_exit(self):
        first = self.data["rows"][0]
        first["exit"] = 0
        with self.assertRaises(ValueError):
            trial.verify(self.data)
        first["exit"] = -9
        self.data["sources"].clear()
        with self.assertRaises(ValueError):
            trial.verify(self.data)
