"""Mutations on both real-store traces to check time, payable totals and isolation."""

from unittest import TestCase

from optional import catch_renew_firstcover_native as native


class Native(TestCase):
    def setUp(self):
        self.data = native.frozen()
        self.events = {r[0]: r for r in self.data["stores"][0]["entries"]}

    def row(self, label):
        return self.events[label][-1]

    def reject(self):
        with self.assertRaises(ValueError):
            native.summarize(self.data)

    def test_two_zones(self):
        result = native.check()
        self.assertEqual(
            result["total"],
            {
                "windows": 26,
                "accepted": 16,
                "independentWithinLimit": 6,
                "protectedWithinLimit": 18,
                "extraWithinLimit": 12,
                "creditEvents": 12,
                "potentialCredit": 45002,
            },
        )
        self.assertEqual(result["controls"]["orders"], 0)
        self.assertEqual(result["controls"]["cartRequests"], 274)

    def test_equal_money_different_terms(self):
        self.assertTrue(self.row("steady/0")["ok"])
        self.assertFalse(self.row("zeroRate/0")["ok"])
        self.assertEqual(
            self.row("steady/0")["cart"][6], self.row("zeroRate/0")["cart"][6]
        )
        self.row("zeroRate/0")["ok"] = True
        self.reject()

    def test_dropped_price(self):
        r = self.row("oneLess/0")
        self.assertEqual(r["cart"][6][3], 109999)
        r["cart"][6][3] = 110000
        self.reject()

    def test_over_rate(self):
        self.row("overRate/0")["saved"] = 5000
        self.reject()

    def test_increase_hidden_by_other_discount(self):
        r = self.row("offset/0")
        self.assertEqual(r["cart"][6][0], 110000)
        r["ok"] = True
        self.reject()

    def test_duplicate_renewal(self):
        self.row("repeat")["until_ms"] += 1
        self.reject()

    def test_unprotected_session(self):
        self.row("raised/1")["issued_ms"] = self.row("raised/0")["issued_ms"]
        self.reject()

    def test_wrong_item(self):
        r = self.row("denied2")
        self.assertEqual(r["cart"][6][3], 110000)
        r["ok"] = True
        self.reject()

    def test_amount_with_coupon(self):
        self.row("after10")["cart"][5][0][3] += 1
        self.reject()

    def test_restored_address(self):
        self.row("resume")["saved"] = 0
        self.reject()

    def test_more_items(self):
        self.row("after9")["cart"][5].pop()
        self.reject()

    def test_number_rejected_as_flag(self):
        self.row("after8")["ok"] = 0
        self.reject()

    def test_hidden_error(self):
        self.row("out/0")["cart"][6][4] = []
        self.reject()

    def test_validity_is_exclusive(self):
        r = self.row("again11")
        r["at_ms"] = r["until_ms"]
        with self.assertRaises(ValueError):
            native.offered(
                r, 11, ok=True, period=[r["issued_ms"], r["until_ms"]], saved=5000
            )

    def test_shorter_deadline(self):
        r = self.row("deadline")
        self.assertLess(r["until_ms"] - r["issued_ms"], 3001)
        r["until_ms"] = r["issued_ms"] + 60000
        self.reject()

    def test_old_cart_cannot_renew(self):
        self.row("noRenew12")["ok"] = True
        self.reject()

    def test_cache_loss_is_observable(self):
        r = self.row("expired12")
        self.assertFalse(r["ok"])
        self.assertEqual(r["cart"][6][2], 0)
        r["cart"][6][2] = 5000
        self.reject()

    def test_other_zone(self):
        self.data["stores"][1]["version"]["timezone"] = "UTC"
        self.reject()

    def test_old_source(self):
        self.data["sources"][str(native.lab.live.HOOK.relative_to(native.lab.ROOT))] = (
            "old"
        )
        self.reject()

    def test_no_checkout(self):
        self.row("orders")[0] = 1
        self.reject()


class Matched(TestCase):
    def setUp(self):
        self.data = native.cache.frozen()
        self.shop = self.data["stores"][0]
        self.events = dict(self.shop["events"])

    def reject(self):
        with self.assertRaises(ValueError):
            native.cache.summarize(self.data, native)

    def test_actual_counts(self):
        counts = native.cache.summarize(self.data, native)
        a, b, c = (counts[name] for name in native.cache.lab.MODES)
        self.assertEqual([x["reads"] for x in (a, b, c)], [48] * 3)
        self.assertEqual([x["calculations"] for x in (a, b, c)], [48, 12, 14])
        self.assertEqual([x["expiredWrong"] for x in (a, b, c)], [0, 4, 0])
        self.assertEqual([x["unchangedCalculations"] for x in (a, b, c)], [32, 0, 0])
        self.assertEqual(a["responseBody"], c["responseBody"])

    def test_unmatched_window(self):
        self.shop["grants"][1]["until_ms"] -= 1
        self.reject()

    def test_naive_cache_not_valid(self):
        self.events["expired"]["default"][-1]["ok"] = True
        self.reject()

    def test_verified_calculation(self):
        self.events["fixed2"]["refresh"][-1]["calculations"] = 0
        self.reject()

    def test_negative_count(self):
        self.events["fixed2"]["terms"][-1]["calculations"] = -1
        self.reject()

    def test_short_read(self):
        self.events["fixed10"]["terms"][-1]["cart"][3] = []
        self.reject()

    def test_missing_event(self):
        self.shop["events"].pop()
        self.reject()

    def test_premature_sample(self):
        self.events["expired"]["refresh"][0] = self.shop["deadline"] - 1
        self.reject()

    def test_wrong_source(self):
        self.data["sources"].clear()
        self.reject()

    def test_wrong_session(self):
        self.events["out"]["default"][-1]["cart"][0] = 2
        self.reject()
