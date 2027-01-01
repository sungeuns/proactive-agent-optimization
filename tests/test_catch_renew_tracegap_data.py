"""Short, synthetic traces for validating the recorded-price replay."""

import unittest
from collections import Counter
from itertools import product
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree as ET

from optional import catch_renew_tracegap_data as d


class Replay(unittest.TestCase):
    def test_bounded_reads_with_every_small_gap(self):
        for tail in product("=+!", repeat=5):
            values = "=" + "".join(tail)
            truth = values.endswith("=") and "+" in values.split("!")[-1]
            for first in range(1, len(values) - 1):
                for end in range(first + 1, len(values)):
                    votes = d.as_dict(d.score(values, first, end - first))
                    d.verify_table(votes, end - first)
                    self.assertEqual(votes["target"], truth)
                    self.assertEqual(votes["adaptive"]["tp"], truth)
                    for mode, k in (("fresh", 0), ("one", 1), ("two", 2)):
                        visible = values[max(first, end - k) :]
                        if k < end - first:
                            self.assertEqual(
                                votes[mode]["unknown"], set(visible) == {"="}
                            )
                        else:
                            self.assertEqual(votes[mode]["unknown"], 0)
                        self.assertLessEqual(votes[mode]["rows"], k)

    def test_strictly_above_and_closed_final(self):
        self.assertFalse(d.target(d.encode([100] * d.N)))
        self.assertTrue(d.target(d.encode([100] * 10 + [101, 100])))
        self.assertFalse(d.target(d.encode([100] * 10 + [101, 0])))
        self.assertFalse(d.target(d.encode([100] * 10 + [101, 102])))
        with self.assertRaises(ValueError):
            d.encode([0] + [100] * 11)

    def test_claim_review_eliminates_old_witness_but_misses_hidden_peak(self):
        for text, false, missed, cost in (("=+!==", 1, 0, 2), ("==+==", 0, 1, 0)):
            row = d.as_dict(d.score(text, 2, 2))
            self.assertEqual(row["ignore"]["fp"], false)
            self.assertEqual(row["confirm"]["fp"], 0)
            self.assertEqual(row["confirm"]["miss"], missed)
            self.assertEqual(row["confirm"]["rows"], cost)
            self.assertEqual(row["adaptive"]["miss"], 0)

    def test_after_gap_evidence_is_free(self):
        row = d.as_dict(d.score("=+!!+=", 2, 2))
        self.assertEqual(row["fresh"]["tp"], 1)
        self.assertEqual(row["hold"]["miss"], 1)
        self.assertEqual(row["confirm"]["rows"], 0)
        self.assertEqual(row["adaptive"]["rows"], 0)
        self.assertEqual(row["all"]["rows"], 2)

    def test_interruption_prevails_until_fresh_quote(self):
        station = ET.fromstring("""<pdv>
        <prix id="1" nom="Gazole" valeur="1.021" maj="2025-01-01T00:00:00"/>
        <prix id="1" nom="Gazole" valeur="1.050" maj="2025-01-01T00:01:00"/>
        <rupture id="1" debut="2025-01-01T00:01:00" fin="2025-01-01T00:03:00"/>
        <fermeture debut="2025-01-01T00:02:00" fin="2025-01-01T00:05:00"/>
        <prix id="1" nom="Gazole" valeur="1.060" maj="2025-01-01T00:04:00"/>
        <prix id="1" nom="Gazole" valeur="1.020" maj="2025-01-01T00:06:00"/>
        </pdv>""")
        stats = Counter()
        self.assertEqual(
            [p for _, p in d.episodes(station, "2025", stats)], [1021, 0, 0, 1020]
        )
        self.assertEqual(stats["duringStop"], 1)
        ET.SubElement(
            station,
            "prix",
            id="1",
            nom="Gazole",
            valeur="1.000",
            maj="2025-01-01T00:00:00",
        )
        self.assertEqual(d.episodes(station, "2025", stats), [])
        self.assertEqual(stats["ambiguous"], 1)

    def test_missing_digital_price_is_excluded(self):
        readings = [{1: -100, 2: 70} for _ in range(60)]
        del readings[2][1]
        readings[36 + 11][2] = 0
        with (
            patch.object(d.digital, "metadata", return_value=list(range(60))),
            patch.object(d.digital.earlier, "read", side_effect=readings),
        ):
            data = d.digital_file(Path("."))
        d.verify_panel(data, False)
        self.assertEqual(
            data["records"], {"starts": 10, "complete": 8, "incomplete": 2}
        )
        self.assertEqual(data["trials"]["2"]["all"]["hiddenStop"], 0)

    def test_pinned_report_and_counter_mutation(self):
        doc = d.read()
        doc["digital"]["trials"]["2"]["all"]["adaptive"]["unknown"] += 1
        with self.assertRaises(ValueError):
            d.verify(doc)


if __name__ == "__main__":
    unittest.main()
