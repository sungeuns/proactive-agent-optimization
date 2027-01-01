import json
import unittest
from copy import deepcopy
from unittest.mock import Mock

from optional.woo.quote_reuse import ARMS, RESULT, Quote
from optional.woo.quote_reuse_audit import audit, audit_lifetime


class QuoteReuseTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = json.loads(RESULT.read_bytes())
        cls.compact = json.loads(
            RESULT.with_name("quote-reuse-compact.json").read_bytes()
        )
        cls.short = json.loads(
            RESULT.with_name("quote-reuse-lifetime.json").read_bytes()
        )

    def test_recheck_coverage(self):
        out = audit(self.base)
        self.assertEqual(out["read"]["missed"], 17)
        self.assertEqual(out["read"]["false"], 0)
        self.assertEqual(
            out["total_only"], {"false": 16, "hits": 34, "missed": 0, "wrong_total": 17}
        )
        self.assertEqual(out["repair"]["hits"], 34)
        self.assertEqual(out["repair"]["missed"] + out["repair"]["false"], 0)
        self.assertEqual(out["repair"]["components"], (70, 52592, 221, 69611, 191916))
        self.assertEqual(out["fresh"]["bytes"], 636751)
        rows = self.base["rows"][3:]
        ready = [
            r["arms"] for r in rows if r["arms"]["fresh"]["quote"]["status"] == "ready"
        ]
        self.assertEqual(len(ready), 41)
        for row in ready:
            self.assertEqual(row["repair"]["quote"], row["fresh"]["quote"])

    def test_same_outcomes_after_projection(self):
        out = audit(self.compact, True)
        self.assertEqual(out["repair"]["bytes"], 237470)
        self.assertEqual(out["fresh"]["bytes"], 529688)
        self.assertEqual(out["read"]["bytes"], 190889)
        for a, b in zip(self.base["rows"], self.compact["rows"], strict=True):
            for arm in ARMS:
                self.assertEqual(a["arms"][arm]["quote"], b["arms"][arm]["quote"])
        for trial in (self.compact, self.base):
            matches = [r for r in trial["rows"] if r["step"] == "restrict"]
            self.assertEqual(
                [r["arms"]["fresh"]["quote"]["status"] for r in matches],
                ["ready", "unavailable", "unavailable"],
            )

    def test_no_post_on_loss_or_error(self):
        self.assertEqual(audit_lifetime(self.short)["empty_200"], 3)
        for expected, code, cart in [
            ("empty", 200, {"items_count": 0, "items": [], "coupons": []}),
            ("refused", 401, {}),
            (
                "error",
                200,
                {
                    "items_count": 1,
                    "errors": [{}],
                    "coupons": [],
                    "totals": {"total_price": "100000"},
                },
            ),
        ]:
            client = Mock()
            client.call.return_value = (code, cart)
            self.assertEqual(Quote.again(client, repair=True)["status"], expected)
            client.call.assert_called_once_with("cart")

    def test_no_raw_payload_or_handle(self):
        for data in (self.base, self.compact, self.short):
            raw = json.dumps(data).lower()
            for banned in (
                "cookie",
                "nonce",
                "cart-token",
                "@",
                "postcode",
                "address",
                "authorization",
                "x-ow-lab",
                "save10",
            ):
                self.assertNotIn(banned, raw)

    def test_reject_measurement_changes(self):
        for field, value in [
            ("request_header", 0),
            ("request_body", 1),
            ("response_header", True),
            ("response_body", 4),
            ("user", "bad"),
            ("route", "batch"),
            ("status", 400),
        ]:
            data = deepcopy(self.base)
            data["rows"][3]["arms"]["read"]["calls"][0][field] = value
            with self.assertRaises(ValueError):
                audit(data)
        data = deepcopy(self.base)
        data["rows"][3]["arms"]["repair"]["quote"]["total"] -= 1
        with self.assertRaises(ValueError):
            audit(data)
        data = deepcopy(self.short)
        data["rows"][6]["quote"] = data["rows"][5]["quote"]
        with self.assertRaises(ValueError):
            audit_lifetime(data)
