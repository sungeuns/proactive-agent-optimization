"""Replay real anonymous guest carts and re-score fixed clock policies."""

import unittest
from copy import deepcopy

from optional import catch_renew_unhold as u


class Unhold(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.d = u.read()
        cls.raw = cls.d["raw"]
        cls.t = cls.raw["ticks"]
        cls.base = cls.raw["base"]

    def test_rebuild(self):
        report, scores = u.audit(self.d)
        self.assertEqual(
            report["intervals"],
            dict(
                zip(
                    "ABCDEFGH",
                    [
                        [7, 84],
                        [13, 84],
                        [29, 84],
                        [80, 84],
                        [60, 84],
                        [74, 84],
                        None,
                        [32, 33],
                    ],
                    strict=True,
                )
            ),
        )
        self.assertEqual(report["cart_ok"], 249)
        self.assertEqual(scores["product"]["timely"], 0)
        self.assertEqual(scores["integrated"]["timely"], 7)
        self.assertEqual(scores["integrated"]["checks"], 10)
        self.assertEqual(scores["integrated"]["tries"], 7)
        self.assertEqual(scores["poll1"]["checks"], 379)
        self.assertEqual(scores["timer"]["timely"], 4)
        self.assertEqual(scores["timer"]["late"], 1)
        self.assertEqual(scores["assume"]["blocked"], 4)

    def test_live_row_vs_physical_row(self):
        old, new = self.t[59], self.t[60]
        self.assertEqual(old["receipt"][4][3], 1)
        self.assertEqual(new["receipt"][4][3], 0)
        self.assertEqual(new["receipt"][4][4], [["E", self.base, self.base + 60, 0]])
        self.assertEqual((old["cart"][5][2], new["cart"][5][2]), (400, 201))
        self.assertEqual([e[1] for e in new["events"]], ["F2"])
        self.assertEqual(new["pre"][5][3], 0)
        self.assertEqual(new["receipt"][5][3], 1)
        self.assertEqual(new["cart"][6][2], 400)
        self.assertEqual(u.expiry(new["receipt"][5], self.base), 120)
        self.assertEqual(len(self.t[74]["receipt"][5][4]), 1)
        self.assertIsNone(u.expiry(self.t[74]["receipt"][5], self.base))

    def test_replan(self):
        before = self.t[19]["receipt"][3]
        after = self.t[20]["receipt"][3]
        self.assertEqual(u.expiry(before, self.base), 60)
        self.assertEqual(u.expiry(after, self.base), 80)
        self.assertEqual(before[4][0][1], after[4][0][1])
        late = u.decide(self.raw, "timer")
        self.assertEqual([r[0] for r in late["reads"] if r[1] == "D"], [60, 80])
        self.assertEqual(late["picks"]["D"], [80, "due"])
        self.assertEqual(self.t[80]["events"], [])

    def test_early_callback_and_same_tick_race(self):
        early, late, *_ = self.t[18]["events"]
        self.assertEqual(early[3][3], 0)
        self.assertEqual(early[3][4][0][-1], 1)
        self.assertEqual(late[3][4], [])
        self.assertEqual(u.decide(self.raw, "cancel")["picks"]["C"], [18, "callback"])
        self.assertEqual(
            u.decide(self.raw, "cancel_checked")["picks"]["C"], [29, "cancel"]
        )
        self.assertEqual(self.t[18]["cart"][3][2], 400)
        self.assertEqual(self.t[29]["cart"][3][2], 201)
        self.assertFalse(set(self.d["observed"]["hooks"]) & set(u.PRODUCT))
        self.assertEqual(sum(self.d["observed"]["control"].values()), 6)
        for i in (13, 32, 74):
            self.assertEqual(self.t[i]["events"], [])

    def test_policies_only_consume_permitted_evidence(self):
        modified = deepcopy(self.raw)
        for r in modified["ticks"]:
            r["cart"] = []
            r["pre"] = []
            r["counts"] = []
        for name in u.METHODS:
            self.assertEqual(u.decide(self.raw, name), u.decide(modified, name))
        for i in (13, 32, 74):
            modified["ticks"][i]["acts"] = []
        self.assertEqual(u.decide(modified, "integrated"), u.decide(self.raw, "timer"))

    def test_phase_screen(self):
        stats = self.d["posthoc"]
        self.assertEqual(
            [x[:2] for x in stats["poll"]], [[1, 0], [2, 0], [2, 1], [3, 0], [3, 2]]
        )
        self.assertEqual(min(x[2] for x in stats["poll"]), 129)
        self.assertEqual(min(x[2] for x in stats["hybrid"]), 71)
        for period in range(1, 85):
            good = [r[1] for r in stats["poll"] if r[0] == period]
            # Independent arithmetic enumeration of every periodic phase, including phases that miss H.
            expected = []
            for offset in range(period):
                times = range(offset or period, 85, period)
                opportunities = [
                    v for v in self.d["observed"]["intervals"].values() if v
                ]
                if all(
                    any(start <= i <= min(end, start + 2) for i in times)
                    for start, end in opportunities
                ):
                    expected.append(offset)
            self.assertEqual(good, expected)
        with self.assertRaises(ValueError):
            u.decide(self.raw, "poll5", 5)
        with self.assertRaises(ValueError):
            u.decide(self.raw, "poll0")

    def test_all_phase_denominators(self):
        for runs in self.d["policies"].values():
            for r in runs:
                c = r["counts"]
                self.assertEqual(c["timely"] + c["late"] + c["blocked"] + c["miss"], 7)
                self.assertEqual(c["closed"], 1)
                self.assertEqual(len(r["picks"]), c["tries"])
                self.assertEqual(len({(t, k) for t, k, _ in r["reads"]}), c["checks"])
                self.assertEqual(c["tries"], 7 - c["miss"])
                for t, k, _ in r["reads"]:
                    self.assertLessEqual(t, r["picks"].get(k, [84])[0])

    def test_reject_inconsistent_time_and_state(self):
        for mode in ("tick", "cart", "ledger", "counts", "expiry", "hook", "control"):
            changed = deepcopy(self.raw)
            t = changed["ticks"]
            if mode == "tick":
                t[10]["end"] = (self.base + 11) * 1000
            if mode == "cart":
                t[60]["cart"][5][3][-1] = 1
            if mode == "ledger":
                t[60]["receipt"][5][3] = 0
            if mode == "counts":
                t[60]["counts"][3] = 0
            if mode == "expiry":
                t[20]["receipt"][3][4][0][2] -= 1
            if mode == "hook":
                t[7]["events"][0][3][3] = 1
            if mode == "control":
                changed["closed"]["control"] = []
            with self.subTest(mode=mode), self.assertRaises(ValueError):
                u.observe(changed)

    def test_no_private_headers(self):
        blob = u.OUT.read_bytes().lower()
        for fragment in (
            b"cookie",
            b"cart-token",
            b"order_id",
            b"nonce",
            b"billing_address",
            b"customer_id",
            b"shipping_address",
        ):
            self.assertNotIn(fragment, blob)
        fake = deepcopy(self.d)
        fake["policies"]["timer"][0]["counts"]["timely"] = 7
        with self.assertRaises(ValueError):
            u.audit(fake)


if __name__ == "__main__":
    unittest.main()
