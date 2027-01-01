"""Independent clock, process and pixel checks on the recorded desktop trial."""

import unittest

from optional import lantern_latch_receipt_trial as trial


def samples(*amounts):
    def label(t):
        for start, end, value in amounts:
            if start <= t < end:
                return value
        return "blank"

    return [[t, label(t), t + 1] for t in range(0, 1951, 50)]


def grade(samples, calls=(1, 1), eligible=True):
    spans, _, unknown = trial.periods(samples, 50, 800, 1800, 99000)
    return trial.score(spans, calls, 1800, eligible, unknown)


class Screens(unittest.TestCase):
    def test_two_ids_one_visible_period_and_two_periods(self):
        one = grade(samples((100, 1400, "99000")))
        two = grade(samples((100, 650, "99000"), (850, 1400, "99000")))
        missed = grade(samples())
        for outcome in one, two, missed:
            self.assertEqual(outcome["notifications"], 2)
        self.assertEqual(one["appearances"], 1)
        self.assertEqual(two["appearances"], 2)
        self.assertEqual(two["duplicates"], 1)
        self.assertEqual(missed["missed"], 1)
        self.assertEqual(grade(samples(), (0, 0), False)["silent"], 1)

    def test_unknown_breaks_duration_without_fabricating_a_second_appearance(self):
        outcome = grade(samples((350, 400, "unknown"), (100, 650, "99000")))
        self.assertEqual(outcome["unknown_frames"], 1)
        self.assertEqual(outcome["appearances"], 1)
        self.assertEqual(outcome["short"], 1)
        self.assertEqual(outcome["timely"], 0)
        self.assertEqual(grade(samples((100, 650, "98000")))["wrong"], 1)
        self.assertEqual(grade(samples((1200, 1800, "99000")))["late"], 1)

    def test_use_time_bounds_not_sample_count(self):
        table = [
            [0, "blank", 0],
            *[[t + 50, "99000", t + 50] for t in range(0, 421, 70)],
            *samples()[10:],
        ]
        self.assertEqual(grade(table)["timely"], 1)
        table[1][2] += 1
        self.assertEqual(grade(table)["timely"], 0)

    def test_unobserved_intervals_or_missing_control_frames(self):
        data = samples()
        for trace in (
            [],
            data[1:],
            data[:-3],
            data[:8] + data[9:],
            data[:9] + [[399, "blank", 399]] + data[9:],
            data[:9] + [[410, "new_price", 411]] + data[9:],
        ):
            with self.assertRaises(ValueError):
                grade(trace)


class Replay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = trial.read()

    def test_denominators_and_protocol(self):
        report = trial.grade(self.doc)
        self.assertEqual(
            (report["cases"], report["states"], report["controls"]), (16, 32, 256)
        )
        self.assertEqual(report["children"], 192)
        self.assertEqual(report["checks"]["exits"], 40)
        self.assertLessEqual(report["gap_ms"], 100)
        self.assertEqual(
            report["notifications"],
            sum(v["notifications"] for v in report["arms"].values()),
        )
        for key, score in report["arms"].items():
            self.assertEqual(score["eligible"], 12)
            self.assertEqual(score["controls"], 4)
            self.assertEqual(report["by_scope"]["caller"][key]["eligible"], 6)
            self.assertEqual(report["by_scope"]["owner"][key]["eligible"], 4)
            self.assertEqual(
                sum(report["returned"][key].values()),
                32 - (4 if key.startswith("owner_") else 10),
            )
            for metric, value in score.items():
                self.assertEqual(
                    value,
                    sum(counts[key][metric] for counts in report["by_case"].values()),
                )

    def test_reject_changed_evidence(self):
        def corrupt(path, value):
            copy = self.doc.copy()
            field = copy
            for k in path[:-1]:
                field[k] = field[k].copy()
                field = field[k]
            field[path[-1]] = value
            with self.subTest(path=path), self.assertRaises(ValueError):
                trial.grade(copy)

        for source in trial.SOURCES:
            corrupt(("sources", source), "0" * 64)
        corrupt(("after", "orders"), 1)
        corrupt(("reference", 0, "truth", 0, 1, "sample"), "xxxxx")
        corrupt(("rows", 0, "cart", 1, "cart", "id"), 11)
        corrupt(("rows", 0, "sync", "once", 1, "pending", "total"), 99001)
        corrupt(("rows", 0, "rounds", 1, "issued", 1, "expires"), 1)
        corrupt(("rows", 0, "rounds", 0, "final", 1, "agrees"), False)
        first = ("rows", 0, "rounds", 0, "arms", "once")
        original = self.doc["rows"][0]["rounds"][0]["arms"]["once"]
        corrupt(first + ("screen",), 1)
        corrupt(first + ("ready", "requester"), True)
        corrupt(first + ("exit",), 71)
        corrupt(
            ("rows", 0, "rounds", 1, "arms", "once", "start"), original["start"] + 1
        )
        corrupt(("rows", 0, "rounds", 1, "arms", "once", "ready"), original["ready"])
        corrupt(("rows", 0, "samples", "once"), [])
        i = trial.CASES.index("caller_after")
        path = ("rows", i, "rounds", 0, "arms", "owner_once")
        worker = self.doc["rows"][i]["rounds"][0]["arms"]["owner_once"]
        corrupt(path + ("trace", 2, "pid"), worker["ready"]["renderer"])
        corrupt(path + ("trace", 2, "code"), 71)
        corrupt(path + ("trace", 2, "at"), worker["trace"][1]["at"])
        corrupt(path + ("trace", 1, "id"), 0)
        corrupt(path + ("trace", 3, "result", "origin"), None)


if __name__ == "__main__":
    unittest.main()
