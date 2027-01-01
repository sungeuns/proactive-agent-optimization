"""Offline checks for the independent Woo HTTP lab."""

import unittest

from optional import catch_renew_crossing_woo as wire
from optional import catch_renew_crossing_woo_ready as ready


class CrossingTest(unittest.TestCase):
    def test_rebuild(self):
        data = wire.verify()
        for lag in ("0", "100"):
            metrics = [data[lag][a] for a in wire.ARMS]
            self.assertEqual([m["requests"] for m in metrics], [0, 96, 64, 32])
            self.assertEqual(
                [m["rest_callbacks"] for m in metrics], [None, 96, 128, 96]
            )
            self.assertTrue(
                all((m["items"], m["positive"]) == (32, 14) for m in metrics)
            )
        self.assertEqual(
            [data["100"][k]["before"]["300"] for k in wire.ARMS], [14, 0, 4, 14]
        )
        self.assertEqual(
            [data["100"][k]["before"]["500"] for k in wire.ARMS], [14, 12, 14, 14]
        )
        self.assertEqual(
            data["100"]["one"]["received"] + data["100"]["one"]["sent"], 19732
        )

    def test_shipping_stock_fee(self):
        self.assertEqual(wire.bill("63122", "OW-A")["total"], 100001)
        self.assertEqual(wire.bill("04524", "OW-A")["total"], 100000)
        for i, name, new in [
            (2, "error", wire.OUT),
            (5, "fee", 0),
            (5, "fee", True),
            (7, "error", wire.HELD),
            (0, "shipping", 4001),
        ]:
            with self.subTest(i=i, name=name, new=new):
                data = wire.read()
                data["runs"][0]["cases"][i]["rows"][0]["bill"][name] = new
                with self.assertRaisesRegex(ValueError, "cart mismatch"):
                    wire.audit(data)

    def test_evidence_mutations(self):
        for mutate in (
            lambda r: r["metrics"][0].__setitem__(0, 2),
            lambda r: r["metrics"].append(None),
            lambda r: r["cases"].pop(),
            lambda r: r["cases"][0]["rows"][1]["trace"][1].__setitem__(0, "GET"),
            lambda r: r["cases"][0]["rows"][1]["trace"][1].__setitem__(2, 400),
            lambda r: r["cases"][8]["rows"][1]["trace"][1].__setitem__(6, 100),
            lambda r: r["cases"][8]["rows"][1]["trace"][1].__setitem__(3, 1),
            lambda r: r["cases"][0]["rows"][0].__setitem__("session", "unexpected"),
            lambda r: r["cases"][8]["rows"][1].__setitem__("ns", 1),
            lambda r: r["end"].__setitem__(0, 1),
            lambda r: r["public"]["held"].__setitem__("OW-C", True),
        ):
            data = wire.read()
            mutate(data["runs"][0])
            with self.assertRaises(ValueError):
                wire.audit(data)

    def test_opening_cost(self):
        data = ready.verify()
        self.assertEqual(
            [data["signal"][k]["before"]["200"] for k in ready.ARMS], [7, 6, 3]
        )
        self.assertEqual(
            [data["signal"][k]["before"]["300"] for k in ready.ARMS], [7, 7, 7]
        )
        for arm, requests in zip(ready.ARMS, (32, 48, 16), strict=True):
            signal = data["signal"][arm]
            self.assertEqual((signal["requests"], signal["positive"]), (16, 7))
            full = data["total"][arm]
            self.assertEqual(full["requests"], requests)
            for cost in ("requests", "sent", "received", "rest_callbacks"):
                self.assertEqual(
                    full[cost], signal[cost] + data["prepare"].get(arm, {}).get(cost, 0)
                )

    def test_opening_mutations(self):
        for mutate in (
            lambda d: d["openings"].pop(),
            lambda d: d.__setitem__("distinct", 31),
            lambda d: d["initial"]["items"]["OW-B"].__setitem__(1, 95000),
            lambda d: d["openings"][1].__setitem__("sku", "OW-B"),
            lambda d: d["openings"][1].__setitem__("token", "unexpected"),
            lambda d: d["cases"][0]["rows"][0]["trace"].clear(),
            lambda d: d["initial"].__setitem__("at", d["change"]["at"] - 1),
        ):
            data = ready.read()
            mutate(data)
            with self.assertRaises(ValueError):
                ready.audit(data)


if __name__ == "__main__":
    unittest.main()
