"""Local checks for disjoint samples, episode definitions and causal query decisions."""

import hashlib
import json
import unittest
from collections import Counter

from optional import catch_renew_panel as lab


class SourceChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads(lab.FILE.read_bytes())
        cls.results = cls.data["score"]

    def test_plan_and_saved_evidence(self):
        before = lab.PLAN.read_bytes().split("## 첫 집계".encode())[0].rstrip() + b"\n"
        self.assertEqual(
            hashlib.sha256(before).hexdigest(),
            "55d0df0b39838f80699ea73e360fd32ef92616db1f5f52a146d8f1e41a48b12c",
        )
        self.assertEqual(lab.verify(self.data), self.results["primary"])
        bad = json.loads(lab.FILE.read_bytes())
        bad["evidence"]["city_oct"]["paths"][0][-1] += 1
        with self.assertRaises(ValueError):
            lab.verify(bad)

    def test_disjoint_fingerprints_and_last_file_on_duplicate_dates(self):
        earlier = [
            m["sha256"] for rows in lab.earlier.sources().values() for _, m in rows
        ]
        manifest = json.loads(lab.panel.OUT.read_bytes())["source"]
        sources = lab.sources()
        self.assertEqual(len(earlier), 59)
        self.assertEqual(sum(len(rows) for rows in sources.values()), 55)
        candidates = [m for entry in manifest.values() for m in entry["files"]]
        self.assertEqual(len(candidates), 61)
        self.assertTrue(set(earlier).isdisjoint({m["sha256"] for m in candidates}))
        for k, rows in sources.items():
            files = manifest[lab.batches.BLOCKS[k][0]]["files"]
            for _, meta in rows:
                self.assertEqual(
                    meta["version"],
                    max(r["version"] for r in files if r["day"] == meta["day"]),
                )

    def test_target_counts_without_using_the_replay_labels(self):
        count = Counter()
        for label in lab.CITY + lab.NETIV:
            for path, n in self.data["evidence"][label]["paths"]:
                base = path[0][0]
                count["enrolled"] += n
                valid = [r for r in path if type(r) is list and r[0] <= base]
                count["active"] += (len(valid) - 1) * n
                episodes = {(r[1], r[2]) for r in valid}
                count["new"] += sum(start > 0 for _, start in episodes) * n
                for pair in episodes:
                    prices = [r[0] for r in valid if (r[1], r[2]) == pair]
                    count["cut"] += n * sum(
                        price < min(prices[:i]) for i, price in enumerate(prices) if i
                    )
                    count["same_price_new"] += n * int(
                        pair[1] > 0 and prices[0] == base
                    )
        self.assertEqual(
            count,
            Counter(
                enrolled=93824, active=372918, new=15442, cut=67, same_price_new=3509
            ),
        )
        for key, value in count.items():
            self.assertEqual(self.results["primary"]["audit"][key], value)

    def test_every_projected_key_is_checked_once_after_registration(self):
        for name, block in self.data["evidence"].items():
            for policy, indices in lab.FIELDS.items():
                expected = 0
                for path, n in block["paths"]:
                    keys = {
                        tuple(row[i] for i in indices)
                        for row in path
                        if type(row) is list and row[0] <= path[0][0]
                    }
                    expected += n * (len(keys) - 1)
                self.assertEqual(
                    expected, self.results[name]["methods"][policy]["checks"]
                )

    def test_all_costs_and_primary_membership(self):
        for result in self.results.values():
            audit = result["audit"]
            self.assertEqual(
                audit["slots"], sum(audit[k] for k in lab.HOLD + lab.KINDS)
            )
            for r in result["methods"].values():
                self.assertEqual(r["checks"], r["extra"] + r["useful"])
                self.assertEqual(r["operations"], audit["reads"] + r["checks"])
                self.assertEqual(
                    r["new"] + r["cut"] + r["missed"], audit["new"] + audit["cut"]
                )
        ca = self.results["city"]["audit"]
        na = self.results["netiv"]["audit"]
        for k, x in self.results["primary"]["audit"].items():
            self.assertEqual(x, ca[k] + na[k])
        self.assertEqual((ca["overlap"], ca["adjacent"], ca["separated"]), (0, 8, 7))
        self.assertEqual((na["overlap"], na["reused_number"]), (354, 354))
        self.assertEqual(self.results[lab.SENSITIVITY]["audit"]["shorter"], 223)
        self.assertEqual(self.results["primary"]["audit"]["shorter"], 0)


class Counterexamples(unittest.TestCase):
    def test_change_of_deadline_and_same_amount_relaunch(self):
        path = [
            [0, 0, -2, 5, 0],
            [0, 0, -2, 7, 0],
            [0, 0, -2, 6, 1],
            [0, 0, 3, 9, 1],
            [0, 0, 3, 9, 1],
        ]
        labels = list(lab.classify(path))
        self.assertEqual(
            [e[0] for e in labels],
            ["registration", "longer", "shorter", "new", "repeat"],
        )
        self.assertIn("correction_only", labels[1])
        self.assertNotIn("correction_only", labels[2])
        self.assertIn("overlap", labels[3])
        self.assertEqual(list(lab.checks(path, range(5), "id")), [])
        self.assertEqual(list(lab.checks(path, range(5), "dates")), [1, 2, 3])
        self.assertEqual(list(lab.checks(path, range(5), "record_low")), [3])

    def test_two_ids_can_share_identical_prices_and_dates(self):
        path = [[0, 0, 0, 4, 0], [0, 1, 1, 10, 1], [0, 2, 1, 10, 2]]
        self.assertIn("same_price_start", list(lab.classify(path))[-1])
        self.assertEqual(list(lab.checks(path, range(3), "dates")), [1])
        self.assertEqual(list(lab.checks(path, range(3), "both")), [1, 2])

    def test_return_to_prior_low_is_not_an_additional_discount(self):
        path = [
            [2, 0, -1, 12, 0],
            [1, 0, -1, 12, 1],
            "branch",
            [2, 0, -1, 12, 0],
            [1, 0, -1, 12, 1],
            [0, 0, -1, 12, 2],
        ]
        self.assertEqual(
            [x[0] for x in lab.classify(path)],
            ["registration", "cut", "branch", "repeat", "repeat", "cut"],
        )
        self.assertEqual(list(lab.checks(path, range(6), "record_low")), [1, 5])
        self.assertEqual(list(lab.checks(path, range(6), "state")), [1, 3, 4, 5])

    def test_current_end_is_hidden_from_the_prior_expiry_control(self):
        path = [[0, 0, -3, 5, 0], [0, 1, 1, 7, 1], [0, 1, 1, 7, 1]]
        self.assertEqual(list(lab.checks(path, [0, 1, 5], "state")), [2])
        self.assertEqual(list(lab.checks(path, [0, 1, 5], "both")), [1])
        self.assertEqual(list(lab.checks(path, [0, 1, 5], "price")), [])

    def test_held_rows_do_not_erase_keys_or_authorize_a_relaunch(self):
        path = [
            [1, 0, 0, 30, 0],
            "branch",
            "absent",
            "many",
            [2, 1, 3, 10, 1],
            [1, 0, 0, 30, 0],
        ]
        self.assertEqual(
            [e[0] for e in lab.classify(path)],
            ["registration", "branch", "absent", "many", "high", "repeat"],
        )
        self.assertEqual(list(lab.checks(path, range(6), "both")), [])
        self.assertEqual(list(lab.checks(path, range(6), "patrol")), [5])

    def test_future_values_change_ranks_but_not_decisions(self):
        before = [
            (100, "old", 0, 4, b"a"),
            (85, "new", 1, 8, b"b"),
            (85, "new", 1, 8, b"b"),
        ]
        old = lab.anonymize(before)
        now = lab.anonymize(before + [(80, "future", 3, 9, b"c")])[:3]
        self.assertNotEqual(old, now)
        self.assertEqual(list(lab.classify(old)), list(lab.classify(now)))
        for m in lab.METHODS:
            self.assertEqual(
                list(lab.checks(old, range(3), m)), list(lab.checks(now, range(3), m))
            )

    def test_invalid_endpoint_or_unknown_state(self):
        for row in ([0, 0, 0, 1, 0], [0, 0, 2, 4, 0], "invalid"):
            with self.assertRaises(ValueError):
                lab.validate_path([[0, 0, 0, 3, 0], row], [0, 1])
