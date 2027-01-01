"""Compare the original isolated ZIP replay with the release and one later race."""

import hashlib
import io
import json
import unittest
import zipfile

from optional import shift_resume as sim
from tools import shift_kit


class Resume(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.original = sim.original()
        cls.data = json.loads(sim.REPORT.read_bytes())
        cls.old = cls.original["cases"]
        cls.rows = cls.data["cases"]

    def test_releases(self):
        body = shift_kit.package()
        self.assertEqual(hashlib.sha256(body).hexdigest(), self.data["kit"])
        self.assertEqual(self.original["kit"], sim.ORIGINAL_SHA)
        self.assertNotEqual(self.original["kit"], self.data["kit"])
        with (
            zipfile.ZipFile(io.BytesIO(body)) as z,
            zipfile.ZipFile(sim.ORIGINAL) as before,
        ):
            self.assertEqual(
                z.read("tools/shift.py"), (sim.ROOT / "tools/shift.py").read_bytes()
            )
            self.assertNotEqual(z.read("tools/shift.py"), before.read("tools/shift.py"))
        self.assertEqual(set(self.rows), set(sim.CASES))
        self.assertEqual(set(self.old), set(sim.BASE_CASES))
        self.assertEqual(len(self.old), 11)
        self.assertEqual(set(self.rows) - set(self.old), {"postcheck"})

    def test_each_budget_and_stop(self):
        for gen, table in (("first", self.old), ("release", self.rows)):
            for key, v in table.items():
                with self.subTest(generation=gen, key=key):
                    self.assertEqual(set(v), {"first", "second", "again"})
                    self.assertEqual(v["first"]["state"], "regular")
                    self.assertEqual(v["first"]["reads"], [0])
                    self.assertEqual(len(v["second"]["reads"]), 1)
                    self.assertEqual(v["again"]["reads"], [])
                    self.assertEqual(v["again"]["quotes"], [])
                    self.assertEqual(v["again"]["alerts"], 0)
                    self.assertEqual(v["again"]["stop"], [])
                    self.assertEqual(
                        v["again"]["state"], "revoked" if key == "stop" else "done"
                    )
                    self.assertEqual(v["first"]["alerts"], 0)
                    self.assertEqual(v["first"]["quotes"], [])
                    self.assertLessEqual(len(v["second"]["quotes"]), 1)
                    self.assertEqual(
                        v["second"]["alerts"], int(v["second"]["state"] == "checked")
                    )
                    self.assertEqual(
                        v["second"]["stop"], [21000] if key == "stop" else []
                    )
                    if v["second"]["alerts"]:
                        self.assertEqual(v["second"]["reads"], v["second"]["quotes"])
                    elif key != "stop":
                        self.assertEqual(v["second"]["quotes"], [])

    def test_same_edits_and_unchanged_outcomes(self):
        for key, base in self.old.items():
            now = self.rows[key]
            for part in ("first", "second", "again"):
                with self.subTest(case=key, part=part):
                    self.assertEqual(base[part]["edits"], now[part]["edits"])
                    if key not in ("early_lost", "after") or part != "second":
                        for metric in (
                            "reads",
                            "quotes",
                            "alerts",
                            "stop",
                            "state",
                            "revisions",
                        ):
                            self.assertEqual(now[part][metric], base[part][metric])

    def test_new_offer_and_resume(self):
        for table in (self.old, self.rows):
            for key in ("new", "restart"):
                r = table[key]["second"]
                self.assertEqual(r["reads"], [21000])
                self.assertEqual(r["alerts"], 1)
                self.assertEqual(r["revisions"], [1 if key == "new" else 3])
            r = table["no_moves"]["second"]
            self.assertEqual(
                [r["reads"], r["alerts"], r["revisions"]], [[40000], 0, []]
            )

    def test_hints_vs_outage(self):
        for name, total in (("early_event", 3), ("early_sweep", 3), ("early_poll", 30)):
            r = self.old[name]["second"]
            self.assertEqual(
                (r["alerts"], r["reads"], len(r["file_reads"])), (1, [7000], total)
            )
        r = self.old["early_lost"]["second"]
        self.assertEqual((r["alerts"], r["reads"], r["revisions"]), (0, [30000], [2]))
        for key in ("early_lost", "early_event", "early_sweep", "early_poll"):
            row = self.rows[key]["second"]
            self.assertEqual(
                (row["alerts"], row["reads"], row["revisions"]), (1, [7000], [2])
            )
        self.assertEqual(
            self.rows["early_lost"]["second"]["file_reads"], [0, 2000, 7000]
        )
        self.assertEqual(len(self.rows["early_poll"]["second"]["file_reads"]), 30)

    def test_read_boundary(self):
        for table, name, saved, read, alerts in (
            (self.old, "before", 10999, 21000, 1),
            (self.old, "after", 11000, 11000, 0),
            (self.rows, "before", 10999, 21000, 1),
            (self.rows, "after", 11000, 21000, 1),
            (self.rows, "postcheck", 11000, 11000, 0),
        ):
            r = table[name]["second"]
            self.assertEqual(r["edits"], [[2, saved, 20]])
            self.assertEqual(r["reads"], [read])
            self.assertEqual(r["alerts"], alerts)
            if alerts:
                self.assertEqual(r["revisions"], [2])
            else:
                self.assertEqual(r["state"], "regular")
                self.assertEqual(r["revisions"], [])
        self.assertEqual(self.rows["postcheck"]["first"], self.rows["after"]["first"])
        self.assertGreaterEqual(
            self.rows["after"]["second"]["file_reads"].count(11000), 2
        )
        self.assertEqual(self.rows["postcheck"]["second"]["file_reads"], [0, 11000])

    def test_withdraw_and_failed_request_do_not_rearm(self):
        for table in (self.old, self.rows):
            stopped = table["stop"]
            self.assertEqual(stopped["second"]["stop"], [21000])
            self.assertEqual(stopped["second"]["quotes"], [21000])
            self.assertEqual(stopped["second"]["alerts"], 0)
            self.assertEqual(stopped["again"]["state"], "revoked")
            dropped = table["drop"]
            self.assertEqual(dropped["second"]["alerts"], 0)
            self.assertEqual(dropped["second"]["state"], "interrupted")
            self.assertEqual(dropped["again"]["state"], "done")
