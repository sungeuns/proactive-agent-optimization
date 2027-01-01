import hashlib
import json
import unittest

from optional import revisit_scale as model


class RevisitScale(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        result = json.loads(model.REPORT.read_bytes())
        cls.source = model.woo.REPORT.read_bytes()
        cls.sha = result["source_sha256"]
        cls.results = {
            (c["mode"], c["visits_per_minute"], c["cap"]): c for c in result["cases"]
        }

    def test_real_watcher_and_capture(self):
        self.assertEqual(self.sha, hashlib.sha256(self.source).hexdigest())
        self.assertEqual(len(self.results), 36)
        data = json.loads(self.source)
        model.woo.grade(data)
        for mode in model.MODES:
            self.assertEqual(model.case(data, mode, 1), self.results[mode, 1, 2])

    def test_hits_and_cost(self):
        for n in model.RATES:
            direct = self.results["direct", n, 2]
            page = self.results["page", n, 2]
            cached = self.results["cache60", n, 2]
            for trial in (direct, page, cached, self.results["minute_direct", n, 2]):
                self.assertEqual(trial["alerts"], page["alerts"])
                self.assertEqual(len(trial["alerts"]), 7)
                self.assertFalse(trial["missed"])
            self.assertEqual(direct["total_carts"], 31 * n + 3)
            self.assertEqual(page["carts"], [5, 2, 2, 0, 4, 2, 2])
            self.assertEqual(page["total_pages"], 7 * n)
            self.assertEqual(cached["total_pages"], 7)
            self.assertEqual(cached["cache_hits"], 7 * (n - 1))
            self.assertEqual(cached["store_requests"], 58)
            self.assertEqual(page["bulk_provider_requests"], 7 * n + 6)
            self.assertEqual(direct["bulk_provider_requests"], 7 * n)

    def test_controls(self):
        for n in model.RATES:
            lost = self.results["lost_shipping", n, 2]
            self.assertEqual(lost["failed_page_attempts"], n)
            self.assertEqual(lost["carts"][3], 2 * n)
            self.assertEqual(len(lost["missed"]), 2)
            bad = self.results["bad_receipt", n, 2]
            self.assertEqual(sum(bad["rejected"]), 1)
            self.assertEqual(len(bad["alerts"]), 5 if n == 1 else 7)
            self.assertEqual(self.results["frozen", n, 2]["alerts"], [])
            self.assertEqual(sum(self.results["expired", n, 2]["rejected"]), 6 * n)

    def test_single_alert(self):
        for mode, count in zip(model.MODES[:4], (964, 20, 10, 10), strict=True):
            trial = self.results[mode, 60, 1]
            self.assertEqual(trial["total_carts"], count)
            self.assertEqual(trial["opportunities"], 4)
            self.assertEqual(len({row[1] for row in trial["alerts"]}), 4)

    def test_all_requests(self):
        for c in self.results.values():
            self.assertEqual(c["initial_carts"], 5)
            self.assertEqual(c["total_carts"], sum(c["carts"]))
            self.assertEqual(c["store_requests"], sum(c["pages"]) + 3 * sum(c["carts"]))
            self.assertEqual(c["provider_requests"], sum(c["pages"]) + sum(c["carts"]))
            self.assertEqual(len(c["alerts"]) + len(c["missed"]), c["opportunities"])
