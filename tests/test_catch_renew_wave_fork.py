"""No store, session, network, or external dependencies needed."""

import unittest

from optional import catch_renew_wave_fork as study


def fork(doc):
    arms = doc["runs"][0]["scenes"][0]["arms"]
    return next(x for x in arms if x["arm"] == "fork")


class CartWorkers(unittest.TestCase):
    def test_consistency(self):
        for table in study.verify().values():
            for method in ("fork", "two"):
                row = table[method]
                self.assertEqual(
                    (row["samples"], row["exact"], row["valid"], row["stockErrors"]),
                    (128, 128, 74, 4),
                )
            shared = table["split"]
            self.assertEqual(
                (shared["exact"], shared["wrong"], shared["miss"]), (104, 12, 12)
            )

    def test_preinitialized_independence_evidence(self):
        for key, change in (
            ("newGuests", 3),
            ("newConnections", 1),
            ("newGuests", 4.0),
            ("token", "unexpected"),
        ):
            doc = study.read()
            fork(doc)["parts"][0][2][key] = change
            with self.assertRaises(ValueError):
                study.audit(doc)

    def test_fee_and_reservation_must_match(self):
        for idx, key in ((1, "OW-A"), (5, "OW-C")):
            doc = study.read()
            arms = doc["runs"][0]["scenes"][idx]["arms"]
            worker = next(x for x in arms if x["arm"] == "fork")
            worker["parts"][0][2]["rows"][study.SKU.index(key)] = study.expected(
                key, "first-1"
            )
            with self.assertRaises(ValueError):
                study.audit(doc)

    def test_timing(self):
        doc = study.read(True)
        segment = fork(doc)["parts"][0]
        segment[2]["receiptNs"][-1] = segment[1] + 1
        with self.assertRaises(ValueError):
            study.audit(doc, True)

    def test_only_emission_changes(self):
        trial = study.verify()["pipe"]
        early = trial["stream"]
        group = trial["fork"]
        for k in ("allMs", "cpuMs", "samples", "exact", "wrong", "miss"):
            self.assertEqual(group[k], early[k])
        self.assertLess(early["firstMs"], group["firstMs"])
        for k, stats in early["beforeMs"].items():
            for measure, value in stats.items():
                self.assertGreaterEqual(value, group["beforeMs"][k][measure])
