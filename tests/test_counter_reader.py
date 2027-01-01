import json
import unittest

from optional import counter_reader as r


class CounterReader(unittest.TestCase):
    def test_only_wrapper_and_placement_change(self):
        for tag in r.TAG:
            panel = f'<{tag} class="offerwatch-counter" data-checked="123"><p>100,000원</p></{tag}>'
            page = f'<body><main><h1>LEAD-B</h1>{panel}<form class="cart"></form> </main></body>'
            cases = dict(r.make_variants(page))
            self.assertEqual(len(cases), 10)
            self.assertEqual(cases[f"0/summary/{tag}"], page)
            for key, html in cases.items():
                n, position, wrapper = key.split("/")
                (block,) = r.BLOCK.finditer(html)
                self.assertEqual(block[1], wrapper)
                self.assertEqual(block.group().replace(wrapper, tag), panel)
                self.assertEqual(html.count("<p>"), int(n) + 1)
                self.assertEqual(
                    block.start() < html.index("<form"), position == "summary"
                )
                if position == "front":
                    self.assertLess(block.end(), html.index("1. "))
            with self.assertRaises(ValueError):
                list(r.make_variants(page.replace(panel, panel * 2)))

    def test_observations(self):
        data = json.loads(r.REPORT.read_bytes())
        r.verify(data)
        self.assertEqual(data["results"], data["previous"]["results"])
        for key, counts in data["results"].items():
            self.assertEqual(counts["requests"], 12)
            good = key.endswith("/div") and not key.startswith("80/summary/")
            self.assertEqual(counts["complete"], 12 if good else 0)
            self.assertEqual(counts["empty"], 0 if good else 12)
            self.assertEqual(counts.get("recovered", 0), 0)

    def test_incomplete_and_mislabelled(self):
        c = json.loads(r.REPORT.read_bytes())["capture"]
        c["openclaw"]["out"].pop()
        with self.assertRaises(ValueError):
            r.report(c)
        c = json.loads(r.REPORT.read_bytes())["capture"]
        c["specs"]["fee"]["quote"]["values"][-1] = 100000
        with self.assertRaises(ValueError):
            r.report(c)
