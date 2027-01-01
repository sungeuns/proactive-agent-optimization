"""Mutate the stored host traces, independently of the archive hash."""

import unittest

from optional import catch_renew_bank_host as lab


class BankHost(unittest.TestCase):
    def setUp(self):
        self.doc = lab.read()
        self.bank = self.pick("bank")

    def pick(self, kind):
        return next(r for r in self.doc["runs"] if r["kind"] == kind and r["html"])

    def reject(self):
        with self.assertRaises(ValueError):
            lab.audit(self.doc)

    def test_displayed(self):
        report = lab.audit(self.doc)
        self.assertEqual((report["frames"], report["events"]), (4890, 100))
        self.assertEqual(report["unknown"], 0)
        self.assertEqual(report["first_ms"][0], 14)
        self.assertEqual(report["cart_ms"][0], 18)
        self.assertEqual(report["loaded_ms"][0], 86)
        for arm, days in (
            ("expire", [8]),
            ("bank", [8, 10]),
            ("now", [8]),
            ("dense", [8, 10]),
            ("mismatch", [10]),
            ("off", []),
            ("idle", []),
        ):
            for encoding in ("html", "json"):
                self.assertEqual(report["totals"][arm][encoding]["shown"], days)

    def test_public_prices(self):
        s = self.bank["snapshots"][4]
        s["raw"] = s["raw"].replace("102000", "99000")
        self.reject()

    def test_changed_cart(self):
        self.pick("mismatch")["snapshots"][3]["quote"]["total"] -= 1
        self.reject()

    def test_signal_required(self):
        self.bank["seller"].pop(5)
        self.reject()

    def test_separate_processes(self):
        self.bank["cashier"][0][-1] = self.bank["seller"][0][-1]
        self.reject()

    def test_inspection_timestamp(self):
        self.bank["cashier"][3][0] = self.bank["host"][4]["debited"] - 1
        self.reject()

    def test_no_credit(self):
        self.pick("expire")["host"][4]["before"] += 1
        self.reject()

    def test_rejection_costs_credit(self):
        self.pick("mismatch")["host"][3]["left"] += 1
        self.reject()

    def test_idle_not_monitoring(self):
        self.pick("idle")["seller"].append(self.bank["seller"][-1])
        self.reject()

    def test_silent(self):
        self.pick("off")["snapshots"][3]["frames"][5][1] = "100000"
        self.reject()

    def test_no_expired_price(self):
        self.bank["snapshots"][4]["frames"][90] = [1800, "99000"]
        self.reject()

    def test_notified_but_too_short(self):
        for frame in self.bank["snapshots"][4]["frames"]:
            if frame[0] >= 1000:
                frame[1] = "blank"
        self.reject()

    def test_single_won(self):
        self.bank["snapshots"][3]["frames"][5][1] = "100001"
        self.reject()


class BankHostExit(unittest.TestCase):
    def setUp(self):
        self.data = lab.read_exit()
        self.queued = self.data["runs"][3]

    def reject(self):
        with self.assertRaises(ValueError):
            lab.audit_exit(self.data, lab.read())

    def test_stalled_display(self):
        r = lab.audit_exit(self.data, lab.read())
        self.assertEqual((r["events"], r["frames"]), (32, 1944))
        self.assertEqual([s["expired"] for s in r["exit"]], [0, 0, 23, 0, 0, 0, 0, 23])

    def test_host_never_terminated(self):
        self.queued["ended"] += 5000
        self.reject()

    def test_wrong_alarm(self):
        self.queued["helper"]["id"] += 1
        self.reject()

    def test_handoff_too_late(self):
        self.queued["helper"]["accepted"] = self.queued["ended"]
        self.reject()

    def test_queued_price_escaped(self):
        self.queued["snapshots"][-1]["frames"][-1][1] = "99000"
        self.reject()

    def test_correct_price_still_must_be_visible(self):
        self.data["runs"][0]["snapshots"][-1]["frames"][24][1] = "blank"
        self.reject()
