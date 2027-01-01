import json
import re
import unittest

from optional import counter_agent as a


class CounterAgent(unittest.TestCase):
    def test_freshness(self):
        v = {"at": 1798292360, "fee": 2200, "total": 102200}
        lines = [re.sub("<[^>]+>", "", s) for s in a.card(v, "cart")]
        for offset in (0, a.TTL - 1):
            self.assertEqual(a.read(lines, v["at"] + offset), [102200, 2200])
        for offset in (-1, a.TTL):
            self.assertIsNone(a.read(lines, v["at"] + offset))
        for bad in [
            lines[:1],
            lines[1:],
            lines + [lines[0].replace("102,200", "100,000")],
            [s.replace("04524", "12345") for s in lines],
        ]:
            self.assertIsNone(a.read(bad, v["at"]))

    def test_report(self):
        old = json.loads(a.REPORT.read_bytes())
        self.assertEqual(old, a.report(old["capture"]))
        rows = old["openclaw"]
        for mode in ("markdown", "text"):
            self.assertEqual(rows[f"80/tail/{mode}/1536"]["recovered"], 2)
            self.assertEqual(rows[f"80/conflict/{mode}/default"]["wrong"], 2)
            for limit in ("default", "4096", "1536"):
                self.assertEqual(rows[f"80/front/{mode}/{limit}"]["ok"], 2)
                for name in ("cart", "attribute", "no_time", "other", "missing"):
                    self.assertEqual(rows[f"80/{name}/{mode}/{limit}"]["none"], 2)
        self.assertEqual(old["hermes"]["80/conflict"]["with_time"], 0)
        self.assertEqual(old["hermes"]["80/attribute"], {"text": 0, "with_time": 2})
