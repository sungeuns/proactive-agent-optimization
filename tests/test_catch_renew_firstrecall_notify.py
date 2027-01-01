"""Validate the interrupted worker evidence and the real authorization fixture."""

import unittest

from optional import catch_renew_firstrecall_notify as notify
from optional import catch_renew_firstrecall_notify_cache as cache


class RecallNotifications(unittest.TestCase):
    def test_control(self):
        result = notify.check()["total"]
        for mode in ("plain", "versioned"):
            self.assertEqual(result[mode]["removedWithPeer"], 4)
            self.assertEqual(result[mode]["laterSale"], 4)
            self.assertEqual(result[mode]["replays"], 12)
        self.assertEqual(result["plain"]["wrongReplays"], 12)
        self.assertEqual(result["versioned"]["wrongReplays"], 0)
        self.assertEqual(result["versioned"]["recovered"], 4)

    def test_current(self):
        rows = cache.sample()
        self.assertIn('data-state="revoked"', rows["html"][2]["after"])
        self.assertEqual(rows["json"][1]["after"], '["R1",1000,6000,1150,"taken"]')
        self.assertEqual(rows["json"][2]["after"], '["R2",1000,6000,1150,"revoked"]')

    def altered(self, op):
        data = notify.frozen()
        op(data["trials"][1])
        with self.assertRaises(ValueError):
            notify.summarize(data)

    def test_peer(self):
        self.altered(lambda t: t["rows"][2]["after"].clear())

    def test_old_replay(self):
        self.altered(lambda t: t["rows"][3]["result"].update(requested=True))

    def test_early(self):
        self.altered(lambda t: t.update(withdrawnAt=t["rows"][2]["sent"]))

    def test_ambiguous_window(self):
        self.altered(lambda t: t["rows"][0].update(windows=False))

    def test_running(self):
        self.altered(lambda t: t["rows"][2].update(prior="running"))

    def test_not_closed(self):
        self.altered(lambda t: t["rows"][5].update(windows=1))

    def test_missing_state(self):
        self.altered(lambda t: t["rows"][13]["saved"].update(seq=5))

    def test_missing_before(self):
        self.altered(lambda t: t["rows"][14]["before"].clear())

    def test_restart(self):
        self.altered(lambda t: t["reopened"].update(existing=False))

    def test_replacement(self):
        self.altered(lambda t: t["rows"][5]["immediate"][0][3].update(krw=110000))

    def test_expiry(self):
        self.altered(
            lambda t: t["rows"][10].update(sent=t["rows"][9]["event"]["until"])
        )

    def test_unsupported_duplicate(self):
        self.altered(lambda t: t["rows"].append(t["rows"][0]))

    def test_mixed_workers(self):
        self.altered(lambda t: t["rows"][6].update(instance=6))
