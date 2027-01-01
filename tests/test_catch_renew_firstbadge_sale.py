"""Shared observations must still represent each independent price path and cart."""

import copy
import unittest

from optional import catch_renew_firstbadge_sale as study


class Sales(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = study.app.decode(study.MEASURED.read_bytes())

    def test_paired(self):
        result = study.check()
        self.assertEqual(result["opportunities"], 12)
        self.assertEqual(result["negativeControls"], 20)
        for arm, ref in zip(
            study.lab.ARMS,
            [(4, 0), (8, 4), (8, 0), (12, 0), (12, 0), (12, 0), (12, 8)],
            strict=True,
        ):
            r = result["counts"][arm]
            self.assertEqual((r["timely"], r["unwanted"]), ref)
        self.assertEqual(result["cards"], 80)

    def test_perturbation(self):
        for index, path, value in [
            (1, ("on", "saved"), False),
            (2, ("cards", 0, "shown"), 0),
            (3, ("after", "offer", "validThrough"), "2030-01-01T00:00:00Z"),
            (4, ("after", "sentence"), ""),
            (5, ("cart", "result", "total"), 110000),
            (6, ("cart", "status"), 201),
            (7, ("baseline", "api", "last"), 1),
            (8, ("at",), 0),
            (9, ("close", "orders"), 1),
            (10, ("after", "markup", 0), ""),
            (11, ("candidates",), ["Offer"]),
            (12, ("regular", "result", "items"), 105000),
        ]:
            with self.subTest(path=path):
                trial = copy.deepcopy(self.doc)
                node = trial["events"][index]
                for k in path[:-1]:
                    node = node[k]
                node[path[-1]] = value
                with self.assertRaises(ValueError):
                    study.verify(trial)

    def test_reject_duplicate(self):
        d = copy.deepcopy(self.doc)
        cards = d["events"][2]["cards"]
        cards.append(cards[0])
        with self.assertRaises(ValueError):
            study.verify(d)

    def test_compare_period(self):
        x = self.doc["events"]
        self.assertEqual(x[3]["after"]["offer"], x[4]["after"]["offer"])
        self.assertEqual(x[10]["after"]["api"], x[11]["after"]["api"])
        self.assertNotEqual(
            x[10]["after"]["offer"]["validFrom"], x[11]["after"]["offer"]["validFrom"]
        )
