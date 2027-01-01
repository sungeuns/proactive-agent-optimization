"""Recheck matched publications, private quotes, display traces and cart readbacks."""

import hashlib
import json
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from optional import lantern_pledge as replay
from optional import lantern_pledge_shop as shop


class PledgeEvidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = replay.load()
        cls.scores = replay.check(cls.doc)

    def reject(self, path, value):
        # Copy only ancestors. Every check reads the rest of the pinned log unchanged.
        obj = doc = self.doc.copy()
        for key in path[:-1]:
            obj[key] = obj[key].copy()
            obj = obj[key]
        self.assertNotEqual(obj[path[-1]], value)
        obj[path[-1]] = value
        with self.assertRaises(RuntimeError):
            replay.check(doc)

    def test_format_and_price_protection_are_separate(self):
        normal = ("timely", "wrong", "wrong", "wrong", "timely", None, None)
        held = ("timely", "timely", "timely", None, "miss", None, None)
        self.assertEqual(
            tuple(self.scores),
            ("stable", "cut1", "cut2", "expired", "denied", "changed", "withdrawn"),
        )
        for mode, outcomes, wire in (
            ("html", normal, 63993),
            ("json", normal, 63221),
            ("html_hold", held, 64775),
            ("json_hold", held, 63948),
        ):
            self.assertEqual(sum(s[mode]["wire"] for s in self.scores.values()), wire)
            for row, expected in zip(self.doc["rows"], outcomes, strict=True):
                with self.subTest(mode=mode, kind=row["kind"]):
                    score = self.scores[row["kind"]][mode]
                    self.assertEqual(score["http"], 5)
                    self.assertEqual(
                        score["eligible"], int(expected in ("timely", "miss"))
                    )
                    for name in ("timely", "wrong", "miss"):
                        self.assertEqual(score[name], int(name == expected))
                    panel = row["lanes"][mode]
                    if expected in ("timely", "wrong"):
                        self.assertGreaterEqual(panel["ms"], 500)
                        self.assertFalse(panel["different"])
                        self.assertLessEqual(
                            panel["send"] + 600, row["after"]["end"] * 1000
                        )
                    else:
                        self.assertIsNone(panel["send"])
                        self.assertEqual(panel["ms"], 0)

    def test_equal_coupons_and_matching_publication_in_each_format(self):
        for row in self.doc["rows"]:
            for stage, limit in (("baseline", 2), ("arms", 0)):
                for index in range(1 if stage == "baseline" else 2):

                    def body(key, stage=stage, index=index, row=row):
                        return row[stage][key]["reads"][index]["data"]["content"][
                            "rendered"
                        ]

                    html = body("html")
                    self.assertEqual(html, body("html_hold"))
                    self.assertEqual(body("json"), body("json_hold"))
                    self.assertIn(
                        "할인 적용은 최대 2개" if limit else "대상 전부 할인", html
                    )
                    data = json.loads(body("json").split("<pre>")[1].split("</pre>")[0])
                    self.assertEqual(data["limit"], limit)
                    self.assertEqual(data["code"], row["before"]["code"])
                    self.assertIn(data["code"], html)
                    self.assertEqual(
                        (data["discount"], data["minimum"], len(data["items"])),
                        (5000, 2, 20),
                    )
                    for pid, sku, unit, valid in data["items"]:
                        self.assertTrue(valid)
                        self.assertIn(f"{pid} {sku} {unit}원 대상", html)

    def test_only_private_approved_cart_keeps_price_until_expiry(self):
        requests = set()
        for i, row in enumerate(self.doc["rows"]):
            kind = row["kind"]
            self.assertEqual(row["earlier"]["after"]["totals"][-1], 302700)
            self.assertEqual(
                row["actual"]["after"]["totals"][-1],
                302700 if row["restore"] else 297700,
            )
            for idx, mode in enumerate(("html", "json", "html_hold", "json_hold")):
                entry = row["arms"][mode]
                self.assertEqual(
                    entry["cart"]["after"]["totals"], [312700, 15000, 0, 297700]
                )
                self.assertEqual(entry["repeat"], "spent")
                receipt = entry["receipt"]
                if idx < 2 or kind == "denied":
                    self.assertIsNone(receipt)
                else:
                    key = receipt["request"]
                    self.assertEqual(key, f"P{i * 10 + idx:05}")
                    self.assertNotIn(key, requests)
                    requests.add(key)
                    self.assertEqual(receipt["basket"], [["TEA-51", 2], ["TEA-52", 1]])
                    self.assertEqual(receipt["code"], entry["cart"]["code"])
                    self.assertLessEqual(entry["cart"]["start"], receipt["issued"])
                    self.assertLessEqual(receipt["issued"], entry["cart"]["finish"])
                    self.assertEqual(receipt["until"] - receipt["issued"], 5000)
                    self.assertLessEqual(receipt["until"], row["after"]["end"] * 1000)
                if kind not in ("cut1", "cut2"):
                    continue
                self.assertLessEqual(entry["finish"], row["restore"]["start"])
                for stage in ("pre", "post"):
                    check = row[stage][mode]
                    self.assertEqual(
                        check["result"]["totals"][-1], 297700 if receipt else 302700
                    )
                    if receipt:
                        self.assertLess(check["finish"], receipt["until"])
                self.assertLessEqual(row["pre"][mode]["finish"], entry["now"])
                self.assertLessEqual(row["closed"], row["post"][mode]["start"])
                later = row["later"][mode]
                if receipt:
                    self.assertGreaterEqual(later["start"], receipt["until"])
                self.assertEqual(later["result"]["totals"][-1], 302700)
                self.assertEqual(later["return"], "over")
        self.assertEqual(len(requests), 12)

    def test_denial_expiry_change_and_withdrawal(self):
        expired, denied, changed, withdrawn = self.doc["rows"][3:]
        self.assertFalse(denied["permit"]["allow"])
        for mode in ("json_hold", "html_hold"):
            arm = expired["arms"][mode]
            self.assertEqual(arm["decision"], "expired")
            self.assertGreaterEqual(
                expired["pre"][mode]["start"], arm["receipt"]["until"]
            )
            self.assertEqual(denied["arms"][mode]["decision"], "unverified")
            self.assertEqual(denied["post"][mode]["result"]["totals"][-1], 297700)
        for mode in changed["arms"]:
            self.assertEqual(changed["arms"][mode]["decision"], "recheck")
            self.assertFalse(changed["arms"][mode]["same"])
            for stage in ("additions", "pre", "post"):
                result = changed[stage][mode]["result"]
                self.assertEqual(result["lines"][0][2], 3)
                self.assertEqual(result["totals"], [416900, 10000, 0, 406900])
            self.assertFalse(withdrawn["arms"][mode]["approved"])
            self.assertEqual(withdrawn["arms"][mode]["decision"], "withdrawn")
        for key in ("additions", "pre", "post", "later"):
            self.assertEqual(withdrawn[key], {})

    def test_request_ledger_and_no_orders(self):
        counts = self.doc
        self.assertEqual(
            (counts["requests"], counts["guests"], counts["orders"]), (231, 42, 0)
        )
        extra = sum(
            len(r[k])
            for r in counts["rows"]
            for k in ("additions", "pre", "post", "later")
        )
        self.assertEqual(extra, 60)
        self.assertEqual(3 + 7 * (4 * 5 + 2 * 2) + extra, counts["requests"])
        for key in ("requests", "guests", "orders"):
            self.reject((key,), counts[key] + 1)
        self.reject(("rows",), counts["rows"][:-1])
        self.reject(("sources", "optional/lantern_pledge.php"), "other")

    def test_cross_cart_and_amount_tampering(self):
        r = self.doc["rows"][1]
        for path, value in (
            (("arms", "json_hold", "receipt"), r["arms"]["html_hold"]["receipt"]),
            (("arms", "json_hold", "receipt", "price"), 297699),
            (("arms", "json_hold", "receipt", "basket", 0, 1), 1),
            (("arms", "json_hold", "receipt", "country"), "US"),
            (("arms", "json_hold", "receipt", "code"), "other"),
            (("arms", "json", "receipt"), r["arms"]["json_hold"]["receipt"]),
            (("arms", "html", "cart", "after", "lines", 0, -1), 208400),
            (("arms", "json", "cart", "http", 2), 500),
            (("arms", "json_hold", "candidate", "krw"), 302700),
            (("arms", "html_hold", "repeat"), "ready"),
            (("pre", "json_hold", "result"), r["pre"]["json"]["result"]),
            (("post", "html", "result", "totals", -1), 297700),
            (("actual", "after", "totals", -1), 297700),
            (("later", "html_hold", "return"), "within"),
            (("later", "json_hold", "result", "totals", -1), 297700),
            (("baseline", "html", "reads", 0, "data", "content", "rendered"), ""),
        ):
            with self.subTest(path=path):
                self.reject(("rows", 1, *path), value)

    def test_permission_clock_and_pixel_tampering(self):
        r = self.doc["rows"][1]
        arm = r["arms"]["html_hold"]
        until = arm["receipt"]["until"]
        for path, value in (
            ((1, "arms", "html_hold", "checks", 0), arm["finish"] + 1),
            ((1, "arms", "html_hold", "elapsed"), arm["elapsed"] + 100),
            ((1, "arms", "html_hold", "now"), arm["cart"]["start"]),
            ((1, "arms", "html_hold", "receipt", "issued"), arm["cart"]["start"] - 1),
            ((1, "arms", "html_hold", "receipt", "until"), until + 1),
            ((1, "event"), r["restore"]["start"] - 1),
            ((1, "lanes", "html_hold", "send"), arm["now"] - 1),
            ((1, "lanes", "json", "samples", 0, 0), 0),
            ((1, "lanes", "json_hold", "ms"), 499),
            ((1, "post", "html_hold", "finish"), until),
            ((1, "later", "html_hold", "start"), until - 1),
            ((1, "revoke", "allow"), True),
            ((3, "arms", "json_hold", "decision"), "show"),
            ((4, "permit", "allow"), True),
            ((5, "arms", "json_hold", "same"), True),
            ((6, "arms", "json_hold", "approved"), True),
            ((6, "pre"), r["pre"]),
        ):
            with self.subTest(path=path):
                self.reject(("rows", *path), value)

    def test_pin_and_canonical_encoding_are_independent(self):
        with TemporaryDirectory() as tmp:
            altered = Path(tmp) / "copy.json"
            raw = (ROOT / replay.NAME).read_bytes() + b" "
            altered.write_bytes(raw)
            with patch.object(replay, "NAME", str(altered)):
                with self.assertRaises(RuntimeError):
                    replay.load()
                with (
                    patch.object(replay, "PIN", hashlib.sha256(raw).hexdigest()),
                    self.assertRaises(RuntimeError),
                ):
                    replay.load()


class Reopening(unittest.TestCase):
    def basket(self):
        owner = Mock()
        owner.plan.watches = (Mock(item=68), Mock(item=69))
        return shop.Basket(
            Mock(),
            owner,
            ((68, "TEA-51", 2), (69, "TEA-52", 1)),
            {"code": "TEST1111", "end": 3000},
        )

    def test_batched_pledge_must_use_the_freshly_opened_guest_session(self):
        def switched_guest(client, *_):
            _, headers, _ = client.send("GET", shop.api.PREFIX + "cart", {})
            headers["Cart-Token"] = "different"
            client.send(
                "POST", shop.api.PREFIX + "batch", headers, {"requests": [{"body": {}}]}
            )
            self.fail("foreign session was not rejected")

        cart = self.basket()
        cart.client.send.return_value = ({}, {"Cart-Token": "synthetic"}, {})
        with (
            patch.object(shop.d, "guest", switched_guest),
            self.assertRaises(RuntimeError),
        ):
            cart.initial(set(), "P00002")
        self.assertEqual(cart.headers, {"Cart-Token": "synthetic"})
        cart.client.send.assert_called_once_with(
            "GET", shop.api.PREFIX + "cart", {}, None
        )
        with self.assertRaises(RuntimeError):
            cart.initial(set(), "P00002")
        self.assertEqual(cart.client.send.call_count, 1)

    def test_fresh_session_on_reopen_never_counts_as_same_cart(self):
        cart = self.basket()
        cart.headers = {"Cart-Token": "synthetic"}
        cart.client.send.return_value = ({}, {}, {"sessions": 1, "http": 200})
        with self.assertRaises(RuntimeError):
            cart.check()
        cart.client.send.assert_called_once_with(
            "GET", shop.api.PREFIX + "cart", cart.headers
        )

    def test_missing_credentials_block_reopen_before_io(self):
        cart = self.basket()
        with self.assertRaises(RuntimeError):
            cart.check()
        cart.client.send.assert_not_called()


if __name__ == "__main__":
    unittest.main()
