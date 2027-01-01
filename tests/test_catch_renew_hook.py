import copy
import unittest

from optional import catch_renew_hook as study


class ProductWebhook(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = study.read()

    def test_delivery_and_coalescence(self):
        requests = 0
        for stores in [self.doc["stores"], *self.doc["followup"].values()]:
            for name, store in stores.items():
                batched = name == "batched"
                s = store["summary"]
                self.assertEqual(s["orders"], 0)
                self.assertEqual(s["field_bytes"], s["body_difference"])
                self.assertEqual(s["field_bytes"], 508 if batched else 868)
                for key in study.ARMS:
                    m = s[key]
                    requests += m["requests"]
                    self.assertEqual(
                        (m["requests"], m["normal"], m["coalesced"]),
                        (16, 0, 10) if batched else (26, 10, 0),
                    )
                    self.assertEqual(m["outside"], 0)
                    self.assertEqual(m["hit"], 0 if key == "native" and batched else 10)
        self.assertEqual(requests, 252)

    def test_metadata_counterexample(self):
        for k, stores in self.doc["followup"].items():
            for name, store in stores.items():
                s = store["summary"]
                self.assertEqual(s["native"]["bytes"], s["metadata"]["bytes"])
                self.assertEqual(
                    s["metadata"]["hit"],
                    0 if k == "options" and name == "batched" else 10,
                )
                self.assertEqual(
                    s["native"]["has_meta_key"],
                    0 if k == "options" else (12 if name == "batched" else 22),
                )

    def test_reject_modified_observation(self):
        for field, index, value in [
            ("packets", 12, [0, 0]),
            ("packets", 5, 91000),
            ("packets", 1, 0),
            ("responses", 2, 503),
            ("responses", 3, 1),
            ("jobs", 0, 0),
        ]:
            with self.subTest(field=field, index=index):
                s = copy.deepcopy(self.doc["stores"]["batched"])
                s["steps"][-1][field][0][index] = value
                with self.assertRaises(ValueError):
                    study.audit_store(s, "primary", "batched")

    def test_prior_selection_is_strict(self):
        step = self.doc["stores"]["batched"]["steps"][-1]
        p = step["packets"][0]
        self.assertEqual(p[0], "proof")
        when = p[12][0]
        for last, expected in [(when - 1, [p[4]]), (when, []), (when + 1, [])]:
            self.assertEqual(
                study.decide("proof", [p], step["end"], {}, {p[4]: last}), expected
            )
        self.assertEqual(study.decide("proof", [p], p[10], {}, {p[4]: 0}), [])

    def test_no_unsafe_strings(self):
        for part in (
            "http://",
            "https://",
            "127.0.0.1",
            "@",
            "webhook_id",
            "Signature",
            "Delivery-ID",
        ):
            self.assertNotIn(part, study.OUT.read_text())
