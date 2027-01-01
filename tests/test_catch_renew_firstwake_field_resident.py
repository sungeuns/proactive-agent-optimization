"""Regression checks for the separate warm-process control."""

import unittest

from optional import catch_renew_firstwake_field_resident as study


class Resident(unittest.TestCase):
    def test_shared_child(self):
        data = study.check()
        self.assertEqual(data["resident"]["calls"], 146)
        self.assertEqual(data["resident"]["items"], 384)
        self.assertEqual(data["functionOnly"]["validPerArm"], 48)
        self.assertEqual(
            [r["group"] for r in data["resident"]["rounds"]], [1, 8, 64, 64, 8, 1]
        )

    def test_process_swap_rejected(self):
        trace = study.study.signed(study.RAW, study.PIN)
        trace["run"]["calls"][-1]["child"] += 1
        with self.assertRaises(ValueError):
            study.verify(trace)

    def test_function_equivalence(self):
        data = study.lab.compare()
        self.assertEqual(data["actions"], (["candidate"] * 6 + ["hold"] * 2) * 8)
        self.assertEqual(
            {k: len(v) for k, v in data["ns"].items()}, {"single": 30, "group": 30}
        )


if __name__ == "__main__":
    unittest.main()
