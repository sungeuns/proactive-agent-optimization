"""Independent second-by-second checks for the intermittent-device replay."""

import random
import unittest
from copy import deepcopy
from unittest.mock import patch

from optional import lantern_persist_history as m


def by_second(arm, changes, start, stop, limit, period, origin):
    """Reference engine with no future lookups during delivery or refresh."""
    prices = {t: p for t, p, _ in changes}
    deliver = {}
    waiting = {}
    latest = saved = None
    sends = missed = stores = releases = visits = reads = 0
    price = 100
    for t in range(start + 1, stop):
        if t in prices:
            price = prices[t]
            if arm != "page":
                for offset in (0, 30, 60) if arm == "retry" else (0,):
                    waiting.setdefault(t + offset, []).append((t, price))
        for item in waiting.pop(t, []):
            sends += 1
            missed += (t + 5 - origin) % period < period // 10
            deliver.setdefault(t + 5, []).append(item)
        if (t - origin) % period < period // 10:
            if arm in m.STORED:
                for item in deliver.pop(t, []):
                    saved = item
                    stores += 1
            continue
        live = deliver.pop(t, [])
        probe = False
        if (t - origin) % period == period // 10:
            visits += 1
            probe = arm in ("all", "page")
            if saved and (arm != "ttl60" or t - saved[0] < 60):
                releases += 1
                if arm == "marked":
                    probe = True
                else:
                    live.append(saved)
            saved = None
        for stamp, candidate in sorted(live, reverse=True):
            if latest is None or stamp > latest:
                latest = stamp
                if 0 < candidate <= limit:
                    probe = True
        if probe:
            reads += 1
            if 0 < price <= limit:
                return m.Outcome(t, sends, missed, stores, releases, visits, reads)
    return m.Outcome(stop, sends, missed, stores, releases, visits, reads)


class Intermittent(unittest.TestCase):
    def test_clock_and_strict_end(self):
        self.assertEqual(m.resume(40, 300, 40), 70)
        self.assertEqual(m.resume(69, 300, 40), 70)
        self.assertEqual(m.resume(70, 300, 40), 70)
        self.assertEqual(list(m.reconnections(70, 670, 300, 40)), [370])
        self.assertEqual(m.resume(2, 300, 290), 20)
        self.assertEqual(m.phase(100, 3600, 300), 300)

    def test_all_policies_against_reference(self):
        rng = random.Random(97844)
        for _ in range(2000):
            period = rng.choice([30, 70, 300, 700, 3600])
            origin = rng.randrange(period)
            start = rng.randint(-500, 500)
            stop = start + rng.randint(1, 210)
            times = sorted(
                rng.sample(
                    range(start + 1, stop), rng.randint(0, min(18, stop - start - 1))
                )
            )
            changes = [(t, rng.choice([0, 30, 95, 96, 106]), False) for t in times]
            for arm in m.ARMS:
                args = (arm, changes, start, stop, 95, period, origin)
                self.assertEqual(m.evaluate(*args), by_second(*args), args)

    def test_joint_outage_removes_broker_evidence(self):
        # At first reconnect the sale is still live. Only an unconditional
        # original-source read can find it if no record reached the broker.
        args = ([(10, 90, False), (45, 105, False)], 0, 120, 95, 300, 0)
        self.assertEqual(m.evaluate("latest", *args).hit, 30)
        with patch.object(m, "STORED", ()):
            direct = m.evaluate("direct", *args)
            self.assertEqual(direct.hit, 120)
            for arm in ("ttl60", "latest", "marked"):
                self.assertEqual(m.evaluate(arm, *args), direct)
            self.assertEqual(m.evaluate("all", *args).hit, 30)

    def test_dirty_bit_and_live_update_share_read(self):
        # A missed change and a fresh low price meet on reconnect. The price
        # has already reverted when checked. The next signal arrives later.
        changes = [(2, 96, False), (25, 90, False), (29, 101, False)]
        out = m.evaluate("marked", changes, 0, 90, 95, 300, 0)
        self.assertEqual((out.reads, out.releases, out.hit), (1, 1, 90))

    def test_latest_collapses_and_uses_only_current_observation(self):
        changes = [(2, 89, False), (7, 90, False), (15, 0, False)]
        out = m.evaluate("latest", changes, 0, 90, 95, 300, 0)
        self.assertEqual((out.stores, out.releases, out.reads, out.hit), (3, 1, 0, 90))
        out = m.evaluate("marked", changes, 0, 90, 95, 300, 0)
        self.assertEqual((out.reads, out.hit), (1, 90))

    def test_page_beats_waiting_for_live_signal(self):
        # A two-second opportunity straddles a reconnect and ends before
        # the very first signal. A full read on reconnect sees it.
        changes = [(29, 90, False), (31, 109, False)]
        args = (changes, 0, 90, 95, 300, 0)
        self.assertEqual(m.evaluate("latest", *args).hit, 90)
        self.assertEqual(m.evaluate("all", *args).hit, 30)
        self.assertEqual(m.evaluate("page", *args).hit, 30)

    def test_expired_offer_never_revives(self):
        changes = [(5, 90, False), (30, 110, False)]
        for arm in m.ARMS:
            self.assertEqual(m.evaluate(arm, changes, 0, 80, 95, 300, 0).hit, 80)

    def test_ttl_from_original_timestamp(self):
        for t, expect in ((10, 100), (11, 70)):
            args = ([(t, 90, False)], 0, 100, 95, 700, 0)
            self.assertEqual(m.evaluate("ttl60", *args).hit, expect)
            self.assertEqual(m.evaluate("latest", *args).hit, 70)

    def test_later_window_not_credited(self):
        r = m.Replay()
        r.watch(
            0,
            [(10, 90, False), (20, 150, False), (90, 92, False)],
            0,
            400,
            100,
            [0, 10, 20, 90],
        )
        self.assertEqual(r.data["coverage"]["opportunity"], 1)
        self.assertEqual(r.data["30s"]["windows"]["closed"], 1)
        for arm in m.ARMS:
            self.assertEqual(r.data["30s"][arm]["first"], 0)
            self.assertEqual(r.data["30s"][arm]["later"], 1)

    def test_idle_work_and_tied_action(self):
        r = m.Replay()
        r.product([(0, 0, 0, 100), (1, 0, 1, 100), (1, 1, 1, 0)], 90000, {}, "")
        totals = r.finish(3)
        self.assertEqual(totals["coverage"]["tied"], 1)
        self.assertEqual(totals["coverage"]["watches"], 1)
        self.assertEqual(totals["30s"]["all"]["reads"], 288)
        self.assertEqual(totals["30s"]["page"]["reads"], 288)
        self.assertEqual(m.cost(totals, "30s", "page"), 289)
        self.assertEqual(totals["30s"]["latest"]["reads"], 0)
        self.assertEqual(m.cost(totals, "30s", "latest", True), 291)

    def test_pinned_aggregates(self):
        doc = m.load()
        all_data = m.combine(doc)
        c = all_data["coverage"]
        self.assertEqual(
            [c[k] for k in ("rows", "watches", "opportunity", "before_return")],
            [16590557, 5560118, 46183, 913],
        )
        for key, val in (
            ("stores", -1),
            ("sends", 1.5),
            ("first", 5000000),
            ("before_return", 99999),
        ):
            copy = deepcopy(doc)
            copy["parts"]["nov"]["6m"]["latest"][key] = val
            with self.assertRaises(ValueError):
                m.verify(copy)


if __name__ == "__main__":
    unittest.main()
