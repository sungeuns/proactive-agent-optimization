"""Offline cross-format checks for the observed price and signal study."""

import copy
import json
import unittest

from optional import catch_renew_firstwake_price as lab


class Price(unittest.TestCase):
    def test_closed_templates(self):
        for kind in ["html", "ld"]:
            for price in (95000, 95001, 100000, 1, 999999999):
                doc = lab.client.render(price, kind)
                self.assertEqual(lab.client.read(doc, kind), price)
                for bad in [
                    doc.replace("INBOX-0", "INBOX-1"),
                    doc.replace("KRW", "EUR"),
                    doc + " ",
                ]:
                    with self.assertRaises(ValueError):
                        lab.client.read(bad, kind)
            with self.assertRaises(ValueError):
                lab.client.render(True, kind)
        doc = lab.client.render(95000, "ld")
        for old, new in [
            ("InStock", "OutOfStock"),
            ('"price":95000', '"price":42,"price":95000'),
        ]:
            with self.assertRaises(ValueError):
                lab.client.read(doc.replace(old, new), "ld")

    def test_replay_and_details(self):
        report = lab.check()
        self.assertEqual(report, json.loads(lab.OUT.read_bytes()))
        for pair in report["total"].values():
            self.assertEqual(pair["html"]["eligible"], 20)
            self.assertEqual(pair["ld"]["eligible"], 20)

    def test_tamper(self):
        raw = lab.frozen()

        def tamper(fn):
            r = copy.deepcopy(raw)
            fn(r["stores"][1])
            with self.assertRaises((ValueError, KeyError)):
                lab.summarize(r)

        tamper(lambda s: s["clients"]["fast"]["reads"][0].update(previous=1))
        tamper(lambda s: s["clients"]["mixed"]["frames"][0][1].update(seq=3))
        tamper(lambda s: s["clients"]["guard"]["reads"][0].update(page="{}"))
        tamper(lambda s: s["cases"][1]["open"]["item"].update(prices=[2]))
        tamper(lambda s: s["clients"]["guard"]["events"][0]["reply"].update(fee=2))
