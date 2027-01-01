import hashlib
import json
import unittest

from optional.basket_evidence import LANES, REPEAT, REPORT, audit


def series(repeat=False):
    return json.loads((REPEAT if repeat else REPORT).read_bytes())


class Evidence(unittest.TestCase):
    def test_original_and_replication(self):
        self.assertEqual(
            hashlib.sha256(REPORT.read_bytes()).hexdigest(),
            "a67d10c765380abd626d8213f19fb1378877d92a12628f4291f9c804b884751a",
        )
        self.assertEqual(
            hashlib.sha256(REPEAT.read_bytes()).hexdigest(),
            "c9e7566de05eac70721fed831c05c45cb5bf10d069be99e6fddd05b8bc5d909e",
        )
        for repeat in (False, True):
            g = audit(series(repeat), repeat=repeat)
            for k, expected in [
                ("eligible", [21] * 8),
                ("saved", [19, 19, 8, 21, 20, 20, 21, 21]),
                ("least", [19, 19, 5, 18, 19, 19, 21, 21]),
                ("wrong", [0] * 8),
                ("api", [148, 148, 122, 142, 142, 142, 154, 252]),
                (
                    "confirmed",
                    [19, 19, 8, 21, 20, 20, 21, 21]
                    if repeat
                    else [19, 19, 5, 16, 19, 15, 18, 20],
                ),
                (
                    "best",
                    [19, 19, 5, 18, 19, 19, 21, 21]
                    if repeat
                    else [19, 19, 3, 13, 18, 15, 18, 20],
                ),
            ]:
                self.assertEqual([g["all"][lane][k] for lane in LANES], expected)
            self.assertTrue(all(g["revoke"][lane]["api"] == 0 for lane in LANES))

    def test_intermediate_or_reverted_quote(self):
        d = series()
        r = d["rows"][10]["lanes"]["undo"]["checks"][0]
        self.assertEqual(r["steps"][-1][0], "cart/remove-coupon")
        r["steps"].pop()
        with self.assertRaises(RuntimeError):
            audit(d)
        d = series()
        d["rows"][0]["lanes"]["first"]["checks"][0]["steps"][3][-1] = 0
        with self.assertRaises(RuntimeError):
            audit(d)

    def test_authorization_and_merchant_terms(self):
        for i, field, value in [
            (30, "revoked", None),
            (10, "disclosed", {}),
            (3, "actual", {}),
            (1, "scheduled", {}),
        ]:
            d = series()
            d["rows"][i][field] = value
            with self.assertRaises(RuntimeError):
                audit(d)
        d = series()
        d["rows"][26]["lanes"]["undo"]["checks"][0]["method"] = "undo"
        with self.assertRaises(RuntimeError):
            audit(d)

    def test_invalid_quantity_or_cart(self):
        d = series()
        d["rows"][0]["controls"]["plain"][2]["count"] = 2
        with self.assertRaises(RuntimeError):
            audit(d)
        d = series()
        d["rows"][0]["lanes"]["pair"]["checks"].pop()
        with self.assertRaises(RuntimeError):
            audit(d)

    def test_trace_and_controls(self):
        d = series()
        d["rows"][1]["screens"]["first"]["score"]["confirmed"] = True
        with self.assertRaises(RuntimeError):
            audit(d)
        d = series(True)
        d["rows"][0]["unknown"].append(["html", 0, 5, "blank"])
        with self.assertRaises(RuntimeError):
            audit(d, repeat=True)
        d = series()
        d["orders"] = 1
        with self.assertRaises(RuntimeError):
            audit(d)
