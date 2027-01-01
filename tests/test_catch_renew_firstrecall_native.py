"""Draft reservations, missed promises and released or cancelled cart grants."""

import unittest
from copy import deepcopy

from optional import catch_renew_firstrecall_native as audit


class Claims(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.summary = audit.check()

    def test_unchecked(self):
        total = self.summary["total"]["fixed"]
        self.assertEqual(
            (total["free"], total["cartValid"], total["reserved"]), (40, 32, 16)
        )
        self.assertEqual((total["validMiss"], total["freeMiss"]), (16, 24))

    def test_recovery(self):
        for mode, expected in (("drop", 16), ("pause", 40)):
            group = self.summary["total"][mode]
            self.assertEqual(group["validMiss"], 0)
            self.assertEqual(group["validWithHold"], 16)
            self.assertEqual(group["restoredWithHold"], expected)

    def test_withdraw(self):
        self.assertEqual(
            self.summary["byCase"]["withdraw"]["pause"]["restoredValid"], 6
        )

    def test_expire(self):
        self.assertEqual(self.summary["byCase"]["expire"]["pause"]["restoredValid"], 0)

    def test_partial_release(self):
        for mode, val in (("drop", 2), ("pause", 4)):
            case = self.summary["byCase"]["partial"][mode]
            self.assertEqual(case["during"], 2)
            self.assertEqual(case["afterRollback"], val)

    def test_lost_last_hold(self):
        group = self.summary["byCase"]["later"]["pause"]
        self.assertEqual((group["lateMiss"], group["afterNext"]), (2, 0))

    def test_permutations(self):
        r = self.summary["permutations"]
        self.assertEqual((r["total"]["rounds"], r["total"]["attempts"]), (144, 576))
        for label, cap in (("a3", 1), ("b2", 2), ("both", 1)):
            # Each of the first k eligible carts arrives among the first k in k/4 of all orders.
            case = r["byCase"][label]
            self.assertEqual(case["matched"], 48 * cap * cap // 4)
            self.assertEqual(case["exact"], 12 if cap == 1 else 8)
            self.assertEqual(case["supported"], 48 * cap)
            self.assertEqual(case["reserved"], 48 * cap)
            self.assertEqual(case["confirmed"], 48 * cap)
            self.assertEqual(case["leftAfterRelease"], 0)

    def test_authorization_does_not_travel_in_results(self):
        for path in (audit.RAW, audit.ORDER):
            data = path.read_text().lower()
            for key in (
                '"token"',
                "cart-token",
                "session_id",
                '"nonce"',
                '"buyer"',
                '"email"',
                '"password"',
            ):
                self.assertNotIn(key, data)


class Changes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.first = audit.frozen()
        cls.second = audit.frozen(True)

    def check_row(self, case, mode, change):
        store = self.first["stores"][0]
        row = deepcopy(
            next(x for x in store["waves"] if x["case"] == case and x["mode"] == mode)
        )
        pos = row["cid"]
        plan = audit.live.schedule("UTC")[pos - 1]
        change(row)
        with self.assertRaises(ValueError):
            audit.Replay(row, pos, plan, 0).replay(row)

    def test_grant_mismatch(self):
        self.check_row(
            "a3", "pause", lambda row: row["requests"][0]["record"].update(n=2)
        )

    def test_bad_price(self):
        def mutate(row):
            row["first"]["views"][0]["cart"][6][3] += 1

        self.check_row("b2", "drop", mutate)

    def test_invalid_stock_status(self):
        self.check_row(
            "a4", "fixed", lambda row: row["first"]["views"][0]["cart"][6][-1].clear()
        )

    def test_saved_without_grant(self):
        self.check_row(
            "b2", "pause", lambda row: row["first"]["views"][3].update(saved=5000)
        )

    def test_draft_identity(self):
        def mutate(row):
            ledger = row["first"]["probe"]["state"]["rows"]
            ledger[0], ledger[1] = ledger[1], ledger[0]

        self.check_row("a3", "pause", mutate)

    def test_missing_hold(self):
        self.check_row(
            "a3", "fixed", lambda row: row["first"]["refresh"].update(held=[0, 0])
        )

    def test_partial_success(self):
        self.check_row(
            "partial", "drop", lambda row: row["stalled"].update(result="ok")
        )

    def test_resume_before_pause(self):
        self.check_row(
            "partial",
            "pause",
            lambda row: row["stalled"].update(resume=row["stalled"]["paused"]),
        )

    def test_remnant(self):
        self.check_row("none", "fixed", lambda row: row["close"].update(orders=[1, 1]))

    def test_new_hold_in_released_state(self):
        self.check_row(
            "later", "pause", lambda row: row["release"]["rows"].append([1, 0])
        )

    def test_withdrawn_reactivated(self):
        self.check_row(
            "withdraw", "pause", lambda row: row["after"]["views"][2].update(ok=True)
        )

    def test_early_expiry(self):
        self.check_row(
            "expire",
            "pause",
            lambda row: row["after"]["refresh"].update(
                start=row["requests"][0]["start"]
            ),
        )

    def test_order_unknown(self):
        fixture = deepcopy(self.second)
        fixture["stores"][0]["waves"][0]["runs"][0]["order"].reverse()
        with self.assertRaises(ValueError):
            audit.permutations(fixture)

    def test_misdirected_confirmation(self):
        fixture = deepcopy(self.second)
        result = fixture["stores"][0]["waves"][0]["runs"][0]
        result["checked"]["confirmed"] = [1]
        with self.assertRaises(ValueError):
            audit.permutations(fixture)

    def test_delayed_withdrawal(self):
        fixture = deepcopy(self.second)
        result = fixture["stores"][0]["waves"][0]["runs"][0]
        result["after"]["confirmed"] = result["checked"]["confirmed"]
        with self.assertRaises(ValueError):
            audit.permutations(fixture)

    def test_untracked_input(self):
        fixture = deepcopy(self.first)
        fixture["sources"].popitem()
        with self.assertRaises(ValueError):
            audit.summarize(fixture)

    def test_missing_run(self):
        fixture = deepcopy(self.second)
        fixture["stores"][0]["waves"][0]["runs"].pop()
        with self.assertRaises(ValueError):
            audit.permutations(fixture)
