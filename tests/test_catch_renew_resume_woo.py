"""Portable WP-CLI price tables and interruption checks in two fresh lab shops."""

import subprocess
import sys
import unittest
from copy import deepcopy

from optional import catch_renew_resume_woo as trial


class WooResume(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.records = trial.load()
        cls.summary = trial.compute(cls.records)

    def test_controls(self):
        self.assertEqual(list(self.summary), ["04524", "63122"])
        for result in self.summary.values():
            self.assertEqual(result["changes"], [8, 1, 8])
            self.assertEqual(
                [result[k] for k in ("carts", "overlaps", "denied")], [38, 3, 12]
            )
            self.assertEqual([r["size"] for r in result["bench"]], [8, 8, 32])

    def test_portable_output(self):
        for store in self.records:
            for i, frame in enumerate(store["frames"], 1):
                out = subprocess.check_output(
                    [
                        sys.executable,
                        "-B",
                        "-S",
                        "-m",
                        "optional.catch_renew_resume_woo",
                        "--csv",
                        str(i),
                        "--zone",
                        store["zone"],
                    ],
                    cwd=trial.capture.ROOT,
                    timeout=15,
                )
                self.assertEqual(out, frame["batch"]["csv"].encode())
                shop, zone, rev, prices = trial.updates.catalog(out)
                self.assertEqual((shop, zone, rev), ("demo", store["zone"], i))
                self.assertEqual(len(prices), 8)
                self.assertEqual(prices["OW-C"][-1], int(i == 2))
                self.assertEqual(prices["OW-H"][-2], int(i != 4))

    def reject(self, f):
        data = deepcopy(self.records[0])
        f(data)
        with self.assertRaises(ValueError):
            trial.assess(data, data["zone"])

    def test_unsupported_leak(self):
        self.reject(lambda s: s["bad"]["fee"].update(csv=trial.updates.HEADER))
        self.reject(lambda s: s["bad"]["virtual"].update(held=False))

    def test_guest_truth(self):
        self.reject(lambda s: s["frames"][1]["cart"]["OW-C"].update(error=trial.wc.OUT))
        self.reject(lambda s: s["frames"][3]["cart"]["OW-A"].update(total=100000))
        self.reject(lambda s: s["races"][2]["cart"]["OW-C"].update(fee=1))

    def test_wrong_order(self):
        self.reject(lambda s: s["expanded"]["single"].reverse())
        self.reject(lambda s: s["frames"][1]["single"][0].update(end=2**62))

    def test_race(self):
        self.reject(lambda s: s["races"][1]["writer"].update(start=0))
        self.reject(lambda s: s["races"][0]["response"].update(csv="error"))
        self.reject(
            lambda s: s["races"][1]["retry"].update(csv=s["races"][0]["retry"]["csv"])
        )

    def test_no_subset(self):
        self.reject(
            lambda s: s["frames"][1]["batch"].update(
                csv=s["frames"][1]["single"][0]["csv"]
            )
        )
        self.reject(lambda s: s["frames"].pop())

    def test_location(self):
        with self.assertRaises(ValueError):
            trial.compute(self.records[::-1])
        self.reject(lambda s: s.update(zone="63122"))
