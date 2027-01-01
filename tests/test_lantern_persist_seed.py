import json
import unittest

from optional import lantern_persist_burst as burst
from optional import lantern_persist_seed as seed


class PersistSeed(unittest.TestCase):
    def setUp(self):
        self.data = json.loads(seed.REPORT.read_bytes())
        self.runs = self.data["capture"]["runs"]

    def test_measurement_and_initial_retention_cost(self):
        seed.verify(self.data)
        self.assertEqual(seed.TOPIC, burst.TOPIC)
        for rev in range(seed.FINAL - 512, seed.FINAL + 1):
            self.assertEqual(seed.offer(rev), burst.offer(rev))
        for row in self.data["summary"]:
            n = row["updates"]
            self.assertEqual(row["publisher"], 193 + 109 * n)
            self.assertEqual(row["per_reader"], {"resume": 308 + 109 * n, "reset": 452})
            for mode, size in row["per_reader"].items():
                self.assertEqual(
                    row["publisher_plus_readers"][mode], row["publisher"] + 2 * size
                )

    def test_no_change_freshly_subscribed_has_a_duplicate(self):
        run = self.runs[0]
        self.assertEqual(run["acks"], [16])
        for item in run["readers"]["resume"]:
            self.assertEqual(item["return"]["received"], [])
        for item in run["readers"]["reset"]:
            self.assertEqual(item["enrol"]["received"], item["return"]["received"])

    def test_one_change_reverses_at_two(self):
        for row in self.data["summary"]:
            cost = row["per_reader"]
            self.assertEqual(cost["resume"] < cost["reset"], row["updates"] < 2)

    def test_reject_ignored_seed_publication_or_missed_initial_delivery(self):
        run = self.runs[1]
        run["acks"][0] = 0
        with self.assertRaises(ValueError):
            seed.grade(run, 1)
        run["acks"][0] = 16
        run["readers"]["resume"][1]["enrol"]["received"].clear()
        with self.assertRaises(ValueError):
            seed.grade(run, 1)

    def test_reject_old_retained_revision_and_missing_update(self):
        run = self.runs[2]
        run["readers"]["reset"][0]["return"]["received"][0][0] -= 1
        with self.assertRaises(ValueError):
            seed.grade(run, 2)
        self.runs[-1]["readers"]["resume"][0]["return"]["received"].pop()
        with self.assertRaises(ValueError):
            seed.grade(self.runs[-1], 512)


if __name__ == "__main__":
    unittest.main()
