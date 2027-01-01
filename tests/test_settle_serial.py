import json
import unittest

from optional.settle_serial import REPORT
from optional.settle_serial_check import verify


class SerialEvidence(unittest.TestCase):
    def test_recorded(self):
        result = verify(json.loads(REPORT.read_bytes()))
        self.assertEqual(result["stale_clear"], ["fixed", "cache", "late"])
        self.assertEqual(result["cases"], 8)

    def test_altered_snapshot_order_cache_provider_fee_and_guard(self):
        for case, path, value in [
            ("tick", ("trace", "reads", 1, 3), 111),
            ("tick", ("trace", "body", "clear"), True),
            ("cache", ("trace", "reads", 1, 2), [114, 2200]),
            ("fixed", ("edit", "db"), [110, 2200]),
            ("same", ("edit", "saved"), 0),
            ("same_tick", ("trace", "gate", "body", "clear"), False),
            ("missing", ("trace", "reads", 0, 3), 107),
            ("late", ("trace", "reads", 1, 0), 1),
            ("tick", ("trace", "panel", 0, 1), 2200),
            ("idle", ("release",), 0),
            ("tick", ("fresh", "body", "cart", 3), 100000),
        ]:
            with self.subTest(case=case, path=path):
                data = json.loads(REPORT.read_bytes())
                row = next(r for r in data["rows"] if r["case"] == case)
                for index in path[:-1]:
                    row = row[index]
                row[path[-1]] = value
                with self.assertRaises(ValueError):
                    verify(data)
