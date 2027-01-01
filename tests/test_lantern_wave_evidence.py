"""Check both measurements and the isolation of each reuse counterexample."""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from optional import lantern_wave as study
from optional import lantern_wave_race as races


class WaveEvidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = study.load()
        cls.rows = study.check(cls.doc)
        cls.race = races.load()
        cls.conflicts = races.check(cls.race)

    def reject(self, path, value, *, race=False):
        node = copy = (self.race if race else self.doc).copy()
        for key in path[:-1]:
            node[key] = node[key].copy()
            node = node[key]
        self.assertNotEqual(value, node[path[-1]])
        node[path[-1]] = value
        with self.assertRaises(RuntimeError):
            (races if race else study).check(copy)

    def test_independent_request_totals_and_wire(self):
        self.assertEqual((self.doc["requests"], self.doc["guests"]), (1045, 50))
        self.assertEqual(self.doc["orders"], 0)
        for g, costs, wire in [
            (1, [200, 203, 218, 221], [266400, 272978, 305866, 312137]),
            (10, [20, 23, 38, 41], [26640, 33124, 65565, 72020]),
            (100, [2, 5, 20, 23], [2664, 9140, 41525, 48008]),
        ]:
            self.assertEqual([v[g]["http"] for v in self.rows], costs)
            self.assertEqual([v[g]["wire"] for v in self.rows], wire)
            self.assertEqual([v[g]["timely"] for v in self.rows], [0, 1, 6, 7])
            self.assertEqual(sum(v[g]["wrong"] for v in self.rows), 0)

    def test_pairing_and_closed_replay(self):
        for row in self.doc["rows"]:
            expected = row["arms"]["1"]["winners"]
            self.assertEqual(len(expected), row["k"])
            for arm in row["arms"].values():
                self.assertEqual(arm["winners"], expected)
                self.assertEqual(sorted(i for i, _ in arm["carts"]), expected)
                self.assertEqual([p["state"][-1] for p in arm["people"]], arm["repeat"])
                self.assertEqual(arm["repeat"].count("spent"), row["k"])
                self.assertEqual(arm["repeat"].count("closed"), 100 - row["k"])

    def test_private_page_withdrawal_and_approval(self):
        for path, value in [
            (("grant", "allowed"), False),
            (("primary", "headers", 1, 1), "public, max-age=5, must-revalidate"),
            (("revoke", "allowed"), True),
            (("closed", "cache"), "public, max-age=5, must-revalidate"),
            (("arms", "100", "reads", 0, "headers", 2, 1), "forged"),
        ]:
            with self.subTest(path=path):
                self.reject(("rows", 0, *path), value)

    def test_per_user_and_group_changes_rejected(self):
        arm = self.doc["rows"][1]["arms"]["100"]
        target = arm["winners"][0]
        for path, value in [
            (("people", target, "observations", 1, 0), arm["start"]),
            (("people", target, "candidate", "krw"), 297699),
            (("people", target, "checks"), 4),
            (("people", target, "state", 3), "active"),
            (("lanes", "0", "ms"), 1),
            (("groups", 0, 1), 1),
            (("repeat", target), "closed"),
            (("carts", 0, 0), (target + 1) % 100),
        ]:
            with self.subTest(path=path):
                self.reject(("rows", 1, "arms", "100", *path), value)

    def test_one_old_observation_per_trial(self):
        self.assertEqual(
            (self.race["requests"], self.race["guests"], self.race["orders"]),
            (44, 13, 0),
        )
        for row, age in zip(self.race["rows"], [369, 236, 339], strict=True):
            self.assertEqual(
                sum(
                    len(x["uses"])
                    for name in ("baseline", "cases")
                    for x in row[name].values()
                ),
                1,
            )
            scores = self.conflicts[row["kind"]]
            missed = row["kind"] == "miss"
            self.assertEqual(scores["age_ms"], age)
            self.assertEqual(scores["reuse"]["wrong"], not missed)
            self.assertEqual(scores["reuse"]["missed"], missed)
            self.assertFalse(scores["group"]["missed"] or scores["group"]["wrong"])
            self.assertEqual(scores["group"]["timely"], missed)

    def test_no_extra_reuse_wrong_restore_or_untracked_cart(self):
        for path, value in [
            ((0, "cases", "reuse", "uses"), [1]),
            ((0, "baseline", "reuse", "uses"), []),
            (
                (1, "cases", "reuse", "uses", 0),
                self.race["rows"][1]["prime"]["start"] + 1000,
            ),
            ((1, "cases", "group", "candidate", "krw"), 302700),
            ((2, "cases", "reuse", "restore", "limit"), 0),
            ((2, "cases", "group", "status"), "ready"),
        ]:
            with self.subTest(path=path):
                self.reject(("rows", *path), value, race=True)
        self.reject(("guests",), 12, race=True)
        self.reject(("requests",), 43, race=True)


if __name__ == "__main__":
    unittest.main()
