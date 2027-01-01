"""Validate measured parser behavior against both merchant and host fixtures."""

import unittest

from optional import lantern_chime_reader as study
from tools import lantern_chime as host


class Reader(unittest.TestCase):
    def test_observed(self):
        doc = study.load()
        scores = study.verify(doc)
        self.assertEqual([scores[k]["sets"] for k in "34"], [42, 264])
        for k, capacity, last in (("3", 42, 14), ("4", 264, 66)):
            self.assertEqual(scores[k]["latest_seq"], capacity)
            self.assertEqual(scores[k]["bundled_index"], capacity)
            self.assertEqual(scores[k]["strict_newer_stamp"], last)
            self.assertEqual(scores[k]["last_arrival"], last)
        self.assertEqual(scores["4"]["drop_cancel"], 66)
        self.assertEqual(set(doc["zones"]), set(study.ZONES))
        self.assertEqual(len(set(doc["zones"].values())), 1)

    def test_coverage(self):
        keys = study.cases()
        self.assertEqual(len(set(keys)), len(keys))
        for letters, n in (("123", 6), ("1234", 24)):
            subset = study.orders(letters)
            self.assertEqual(len([k for k in subset if len(k) == len(letters)]), n)
            for symbol in letters:
                self.assertEqual(
                    sum(k.count(symbol) == 2 for k in subset),
                    n * (len(letters) + 1) // 2,
                )

    def test_producer(self):
        for key in study.WHEN:
            wire = study.calendar(key).encode("ascii")
            item = host.parse(wire, study.UID)
            self.assertEqual(item.render("ical", approved=True), wire)
            self.assertNotIn(b"VALARM", wire)
            self.assertNotIn(b"ATTENDEE", wire)

    def test_host_replace(self):
        revisions = {
            k: host.parse(study.calendar(k).encode("ascii"), study.UID)
            for k in study.WHEN
        }
        for keys in study.cases():
            prior = None
            for k in keys:
                value = revisions[k]
                if "X" in keys and prior:
                    with self.assertRaises(ValueError):
                        host.replace(prior, value, now=value.stamp, allowed=True)
                    break
                prior = host.replace(prior, value, now=value.stamp, allowed=True)
            else:
                self.assertEqual(prior, revisions[study.control(keys)])
                if "4" in keys:
                    self.assertIsNone(
                        host.due(prior, prior.stamp, prior.check + 5000, allowed=True)
                    )

    def test_conflict_and_lost_cancel(self):
        rows = study.load()["rows"]
        self.assertEqual(rows["3X"][0], "X")
        self.assertEqual(rows["X3"][0], "3")
        self.assertEqual(study.control("3X"), "hold")
        self.assertEqual(study.control("X3"), "hold")
        # The host cannot infer an unobserved fourth revision.
        self.assertEqual(study.control("123"), "3")
        self.assertEqual(study.control("1234"), "4")

    def test_reject_edited_row_even_with_recomputed_zone_signatures(self):
        doc = study.load()
        doc["rows"]["4321"][0] = "1"
        doc["zones"] = dict.fromkeys(study.ZONES, study.sha(study.dump(doc["rows"])))
        with self.assertRaises(ValueError):
            study.verify(doc)

    def test_reject_edited_tally(self):
        doc = study.load()
        doc["counts"]["4"]["drop_cancel"] += 1
        with self.assertRaises(ValueError):
            study.verify(doc)

    def test_adjacent_windows_are_not_permission(self):
        doc = study.load()
        for confirm, cancel in doc["adjacent"].values():
            for pair, status in [(confirm, "CONFIRMED"), (cancel, "CANCELLED")]:
                self.assertEqual(pair[0], pair[1])
                self.assertEqual(pair[0][0][0], status)
                self.assertEqual(pair[2:], [[], []])
        doc["adjacent"]["UTC"][1][0] = []
        with self.assertRaises(ValueError):
            study.verify(doc)
