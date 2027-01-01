"""Require active cleanup without accidentally consuming another subject's receipt."""

from tests import test_lantern_latch_pulse_relay as base
from tests.test_lantern_latch_pulse_local import CAPS, HIGH, LOW, SHOP, A, B
from tools import lantern_latch_pulse as p
from tools.lantern_latch_pulse_fresh import FreshRelay
from tools.lantern_latch_pulse_relay import collect


class FreshChecks(base.Relay):
    def new(self, **kwargs):
        return FreshRelay(self.source, SHOP, self.devices, **kwargs)

    def device(self):
        with p.locked(self.devices[0], "agent") as data:
            return data

    def test_silent_rise_is_cleaned_at_next_timer(self):
        host = self.begin([CAPS])
        self.edit(LOW)
        self.assertEqual(host.scan("signal", 1)["slots"], [1])
        self.assertEqual(len(self.receive(1)["pending"]), 2)
        self.edit(HIGH)
        self.assertEqual(len(self.device()["pending"]), 2)
        self.assertEqual(host.scan("timer", 12)["slots"], [])
        self.assertFalse(self.device()["pending"])

    def test_reentry_stays_unread_after_old_candidate_is_pruned(self):
        host = self.begin([CAPS])
        self.edit(LOW)
        self.receive(1)
        self.edit(HIGH)
        self.edit(LOW)
        self.assertEqual(host.scan("signal", 1)["slots"], [1])
        self.assertFalse(self.device()["pending"])
        self.assertEqual(self.device()["head"][0], 2)
        restarted = self.new()
        self.assertEqual(restarted.scan("startup", 2)["slots"], [1])
        self.assertEqual(restarted.retry_due(7)["slots"], [1])
        self.assertEqual(
            {v["origin"] for v in self.receive(1)["pending"].values()}, {4}
        )

    def test_mixed_old_item_and_new_item_without_implicit_receipt(self):
        host = self.begin([CAPS])
        self.edit((99000, 102000))
        self.receive(1)
        self.edit((102000, 98000))
        self.assertEqual(host.scan("signal", 1)["slots"], [1])
        self.assertFalse(self.device()["pending"])
        self.assertEqual(host.retry_due(6)["slots"], [1])
        self.assertEqual(
            self.receive(1)["pending"], {B: {"origin": 3, "total": 98000, "through": 3}}
        )

    def test_in_budget_total_is_refreshed_on_same_origin(self):
        self.begin([CAPS])
        self.edit(LOW)
        self.receive(1)
        self.edit((100000, 102000))
        self.assertEqual(collect(self.source, SHOP, self.devices)["updated"], 0)
        self.assertEqual(
            self.device()["pending"], {A: {"origin": 2, "total": 100000, "through": 3}}
        )
        self.assertEqual(self.receive(1)["status"], "unchanged")

    def test_expiry_without_a_new_catalog_snapshot(self):
        self.begin([CAPS])
        self.edit(LOW, ends=(3, 7))
        self.receive(1)
        self.now += 2000
        self.assertEqual(collect(self.source, SHOP, self.devices)["updated"], 0)
        self.assertEqual(set(self.device()["pending"]), {B})
        self.now += 4000
        self.assertEqual(collect(self.source, SHOP, self.devices)["updated"], 0)
        self.assertFalse(self.device()["pending"])
