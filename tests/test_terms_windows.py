"""Check synthetic offsets against closed-form coverage bounds."""

import json
import unittest

from optional import terms_windows as lab


class Windows(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.records = json.loads(lab.REPORT.read_bytes())

    def test_fixed_cart_budget_and_phase_averages(self):
        self.assertEqual(self.records, lab.run())
        self.assertEqual(len(self.records), 48)
        for r in self.records:
            paths = r["paths"]
            n = r["starts"]
            d = r["duration"]
            self.assertEqual(n, 26 - d - int(r["unrelated"]))
            for method, item in paths.items():
                phases = {"periodic": 4, "fixed": 25}.get(method, 1)
                limit = {"periodic": 8, "always": 26}.get(method, 2)
                self.assertEqual(item["opportunities"], n * phases)
                self.assertEqual(item["false_positives"], 0)
                for key in ("positive_carts", "negative_carts"):
                    self.assertLessEqual(item[key], n * phases * limit)
                    self.assertGreaterEqual(item[key], n * phases)
            self.assertEqual(paths["fixed"]["hits"], n * d)
            self.assertEqual(paths["fixed"]["max_hits"], d)
            self.assertEqual(paths["periodic"]["hits"], n * min(4, d))
            self.assertEqual(paths["always"]["hits"], n)
            self.assertEqual(paths["always"]["negative_carts"], 26 * n)

    def test_delay_and_unrelated_zones(self):
        for r in self.records:
            paths = r["paths"]
            lag, n = r["missing"], r["starts"]
            observed = n if r["duration"] > lag else 0
            self.assertEqual(paths["scoped"]["hits"], observed)
            self.assertEqual(paths["scoped"]["delay_steps"], lag * observed)
            self.assertEqual(
                paths["revision"]["hits"], 0 if r["unrelated"] else observed
            )
            self.assertEqual(
                paths["pulse"]["hits"], n if not r["unrelated"] and not lag else 0
            )

    def test_no_onset_leak_and_carts_required(self):
        stream = list(lab.observations(22, 5, 1, False))
        self.assertEqual(stream[21][1:], stream[20][1:])
        self.assertEqual(stream[22][1:], (False, 1, True))
        for total, expected in ((90000, 23), (104999, None)):
            calls = []

            def checkout(step, total=total, calls=calls):
                calls.append(step)
                return total if step >= 22 else 105000

            self.assertEqual(lab.confirm(stream, "scoped", 0, checkout), (2, expected))
            self.assertEqual(calls, [1, 23])
