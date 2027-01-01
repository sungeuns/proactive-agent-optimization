"""Archive-only checks of coupon eligibility, final totals and stale displays."""

import unittest
from copy import deepcopy
from unittest.mock import patch

from optional import lantern_tide as replay


class TideEvidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = replay.load()
        cls.runs = replay.check(cls.doc)

    def reject(self, *changes):
        for path, value in changes:
            with self.subTest(path=path):
                doc = deepcopy(self.doc)
                obj = doc
                for key in path[:-1]:
                    obj = obj[key]
                obj[path[-1]] = value
                with self.assertRaises(RuntimeError):
                    replay.check(doc)

    def test_pinned_canonical_document_and_dependencies(self):
        with patch.object(replay, "PIN", "0" * 64), self.assertRaises(RuntimeError):
            replay.load()
        with (
            patch.object(replay.lab.h.lab, "canonical", return_value=b"{}"),
            self.assertRaises(RuntimeError),
        ):
            replay.load()
        self.reject(
            (("writer",), "flock-price"),
            (("sources", replay.exp.PLAN), "other"),
            (("sources", replay.exp.PHP), "other"),
            (("sources", "tools/lantern_tide_pair.py"), "other"),
            (("versions", "timezone"), "UTC"),
            (("guests",), 139),
            (("requests",), 458),
            (("orders",), False),
        )

    def test_sixteen_matched_opportunities_by_user_order(self):
        paid = [r["expected"] for r in self.runs[:16]]
        winners = (51, 52, 52, 51, 53, 54, 54, 51, 51, 52, 52, 53, 51, 51, 54, 54)
        self.assertEqual(paid, [f"TEA-{i}" for i in winners])
        for i, row in enumerate(self.runs[:16]):
            self.assertEqual(row["expected"], row["final"])
            for key, lane in row["modes"].items():
                missed = key == "price" and i in (1, 2, 5, 6, 9, 10)
                self.assertEqual(lane["status"], "rejected" if missed else "ready")
                self.assertIs(lane["success"], not missed)
                self.assertFalse(lane["stale"])
                self.assertEqual(lane["sku"], None if missed else paid[i])

    def test_http_guests_and_inclusive_verification_costs(self):
        self.assertEqual(3 + sum(r["requests"] for r in self.runs), 457)
        self.assertEqual(sum(r["guests"] for r in self.runs), 140)
        self.assertEqual(self.doc["orders"], 0)
        for mode, expected in (
            ("price", (58, 107478)),
            ("html", (64, 114673)),
            ("json", (64, 113338)),
        ):
            lanes = [r["modes"][mode] for r in self.runs[:16]]
            self.assertTrue(all(m["carts"] == 1 for m in lanes))
            self.assertEqual(
                tuple(sum(m[k] for m in lanes) for k in ("requests", "wire")), expected
            )

    def test_shipping_can_reverse_savings_even_under_the_ceiling(self):
        sale = self.runs[13]
        self.assertEqual(sale["intent"], "coupon")
        for lane in sale["modes"].values():
            self.assertEqual((lane["without"], lane["krw"]), (104200, 109200))
            self.assertTrue(lane["increased"])
        self.assertEqual(
            [
                i
                for i, result in enumerate(self.runs)
                if any(lane["increased"] for lane in result["modes"].values())
            ],
            [13],
        )
        net = self.runs[2]
        self.assertEqual(net["intent"], "save")
        self.assertEqual(net["limit"], sale["limit"])
        self.assertIsNone(net["modes"]["price"]["sku"])
        self.assertEqual(net["modes"]["html"]["sku"], "TEA-52")
        self.assertEqual(net["modes"]["json"]["krw"], 100000)

    def test_controls_revoke_or_abstain_without_a_display(self):
        self.assertEqual(
            [r["kind"] for r in self.runs[16:]],
            ["none", "same", "cap", "withdraw", "during", "race"],
        )
        for i, row in enumerate(self.runs[16:21]):
            self.assertIsNone(row["expected"])
            for lane in row["modes"].values():
                self.assertFalse(lane["ready"] or lane["stale"] or lane["success"])
                self.assertEqual(lane["ms"], 0)
                self.assertEqual(lane["requests"], (1, 1, 1, 0, 3)[i])
                self.assertEqual(lane["carts"], int(i == 4))
                self.assertEqual(lane["status"], "no_candidate" if i < 3 else "revoked")

    def test_rule_change_distinguishes_expired_quote_from_correct_pixels(self):
        row = self.runs[-1]
        self.assertEqual((row["expected"], row["final"]), ("TEA-51", "TEA-52"))
        price = row["modes"]["price"]
        self.assertEqual((price["ms"], price["krw"]), (681, 94200))
        self.assertTrue(price["stale"])
        self.assertFalse(price["success"])
        self.assertEqual(self.doc["rows"][-1]["final"][0]["amounts"][-1], 109200)
        for mode in ("html", "json"):
            lane = row["modes"][mode]
            self.assertEqual((lane["status"], lane["ms"]), ("changed", 0))
            self.assertFalse(lane["stale"] or lane["success"])

    def test_other_samples_and_continuity_are_separate_metrics(self):
        for k, n in (("price", 1), ("html", 2), ("json", 1)):
            self.assertEqual(sum(r["modes"][k]["different"] for r in self.runs), n)
        for ms in (499, 500):
            doc = deepcopy(self.doc)
            doc["rows"][0]["lanes"]["html"].update(ms=ms, different=True)
            lane = replay.check(doc)[0]["modes"]["html"]
            self.assertTrue(lane["different"])
            self.assertIs(lane["success"], ms == 500)

    def test_catalog_assignment_and_paired_sequence(self):
        self.reject(
            (("page", "slug"), "elsewhere"),
            (("catalog", "pairs", 3, 1), "TEA-53"),
            (("prices", "items", 3, 2), 110000),
            (("rows",), self.doc["rows"][:-1]),
            (("rows", 0, "country"), "JP"),
            (("rows", 0, "order"), self.doc["rows"][1]["order"]),
            (("rows", 0, "prefs"), [52, 51]),
            (("rows", 0, "basis"), 1),
            (("rows", 2, "intent"), "coupon"),
            (("rows", 10, "limit"), 100001),
        )

    def test_coupon_membership_and_country_rules(self):
        self.reject(
            (("rows", 0, "before", "zones", "KR", "before_coupon"), True),
            (("rows", 0, "after", "zones", "JP", "before_coupon"), True),
            (("rows", 0, "after", "zones", "KR", "fee"), 0),
            (("rows", 0, "after", "zones", "KR", "minimum"), 100001),
            (
                ("rows", 0, "current", "rows", 0, "code"),
                self.doc["rows"][1]["before"]["code"],
            ),
            (("rows", 0, "after", "end"), self.doc["rows"][0]["before"]["end"] + 1),
            (("rows", 0, "after", "discount"), 10000.0),
            (("rows", 8, "before", "members"), [self.doc["setup"]["ids"][0]]),
            (("rows", 10, "after", "items", 1, 2), 104200),
            (("rows", 10, "before", "items", 1, 2), 110001),
        )

    def test_full_wordpress_body_for_every_format(self):
        for phase in ("baseline", "arms"):
            for mode in replay.MODES:
                for i, log in enumerate(self.doc["rows"][0][phase][mode]["reads"]):
                    where = ("rows", 0, phase, mode, "reads", i)
                    body = log["data"]["content"]["rendered"]
                    self.assertIn("104200", body)
                    self.reject(
                        (
                            where + ("data", "content", "rendered"),
                            body.replace("104200", "104201", 1),
                        ),
                        (where + ("data", "content", "rendered"), body[:-1]),
                        (where + ("path",), "/other"),
                    )
        self.reject(
            (
                ("rows", 0, "baseline", "html", "saves", 0, "page"),
                self.doc["page"]["page"] + 1,
            ),
            (
                ("rows", 0, "arms", "json", "reads", 1, "data", "content", "protected"),
                True,
            ),
            (("rows", 0, "arms", "html", "reads", 0, "cache"), "public"),
            (("rows", 0, "baseline", "price", "reads"), []),
        )

    def test_guest_controls_cannot_be_replaced_or_reordered(self):
        self.reject(
            (("rows", 0, "reference", "http", 2), 200),
            (("rows", 0, "truth", 0, "before", 1), 1),
            (("rows", 0, "truth", 0, "amounts", 3), 94200.0),
            (("rows", 1, "truth", 0, "amounts", 2), 0),
            (("rows", 1, "truth", 1, "amounts", 2), 15000),
            (("rows", 2, "truth", 0, "Cart-Token"), "unexpected"),
            (("rows", 4, "truth", 1, "before", 2), 0),
            (("rows", 8, "truth", 0, "sku"), "TEA-51"),
            (("rows", 10, "truth"), self.doc["rows"][10]["truth"][:-1]),
            (("rows", 16, "truth", 0, "amounts"), [104200, 10000, 0, 94200]),
        )

    def test_grant_repeat_candidate_and_capped_cart(self):
        row = self.doc["rows"][0]
        arm = row["arms"]["price"]
        path = ("rows", 0, "arms", "price")
        self.reject(
            (path + ("carts",), arm["carts"] * 2),
            (path + ("carts", 0, "code"), "OTHER"),
            (path + ("carts", 0, "before", 3), 94200),
            (path + ("candidate", "without"), 109200),
            (path + ("candidate", "krw"), 94201),
            (path + ("candidate", "until"), arm["candidate"]["until"] - 1),
            (path + ("candidate", "sku"), "TEA-52"),
            (path + ("repeat",), ["ready", arm["candidate"]]),
            (("rows", 1, "arms", "price", "candidate"), arm["candidate"]),
            (("rows", 19, "arms", "json", "reads"), arm["reads"]),
            (("rows", 20, "arms", "html", "carts"), []),
            (("rows", 20, "arms", "price", "repeat"), ["spent", None]),
        )

    def test_dispatch_order_and_expiry(self):
        row = self.doc["rows"][0]
        end = row["after"]["end"] * 1000
        self.reject(
            (("rows", 0, "lanes", "price", "send"), row["arms"]["json"]["finish"] - 1),
            (("rows", 0, "lanes", "json", "send"), end - 599),
            (("rows", 0, "lanes", "json", "first"), end - 400),
            (("rows", 0, "lanes", "html", "ms"), 691),
            (("rows", 0, "lanes", "html", "different"), 0),
            (
                ("rows", 0, "arms", "price", "reads", 1, "start"),
                row["arms"]["price"]["carts"][0]["start"],
            ),
            (("rows", 20, "lanes", "html", "ms"), 500),
        )

    def test_control_must_verify_again_after_a_real_change(self):
        arm = self.doc["rows"][-1]["arms"]["html"]
        path = ("rows", 21, "arms", "html")
        self.reject(
            (path + ("change", "zones", "KR", "before_coupon"), True),
            (path + ("reads",), arm["reads"][:1]),
            (path + ("reads", 1, "data"), arm["reads"][0]["data"]),
            (path + ("saves",), arm["saves"][:1]),
            (path + ("status",), "no_candidate"),
            (("rows", 21, "final"), []),
            (("rows", 21, "final", 0, "amounts", 3), 94200),
            (("rows", 21, "arms", "price", "candidate", "krw"), 109200),
        )


if __name__ == "__main__":
    unittest.main()
