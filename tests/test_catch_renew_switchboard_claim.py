"""One local claim per attempted alert, monotonic timestamps across SSE and recovery."""

import io
import tempfile
import unittest
from pathlib import Path
from subprocess import TimeoutExpired
from unittest.mock import patch

from tools import offerwatch_renew_bulletin as api
from tools import offerwatch_renew_switchboard as client
from tools import offerwatch_renew_switchboard_server as hub
from tools import offerwatch_renew_watchlist_agent as ops
from tools.offerwatch_renew_watchlist import Item

ORIGIN = "https://shop.invalid"
T = 1800000000


def offer(ids, at=T, price=95000):
    rows = {
        pid: Item(pid, f"A-{pid}", 120000, price, 5000, True, price, T - 2, T + 300)
        for pid in ids
    }
    return api.Page(at, rows, None, False)


class Claims(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.db = self.enterContext(ops.state(self.home, ORIGIN))
        self.events = []
        self.now = T + 0.2

    def clock(self):
        return self.now

    def enroll(self, ids, db=None, now=T - 5, cap=100000):
        rows = {
            pid: Item(pid, f"A-{pid}", 120000, 120000, 5000, True, None, None, None)
            for pid in ids
        }
        api.enroll(
            db or self.db,
            [
                {"id": pid, "sku": row.sku, "budget": cap, "hours": 1}
                for pid, row in rows.items()
            ],
            api.Page(int(now), rows, None, False),
            now,
        )

    def test_slow_submission_preserves_unattempted_watches(self):
        ids = range(1, 5)
        self.enroll(ids)
        sent = []

        def slow(item, until):
            sent.append(item.id)
            self.now += 1.5
            return True

        client.match(self.db, offer(ids), self.events.append, slow, self.clock)
        self.assertEqual(sent, [1, 2])
        self.assertEqual(
            [(v["id"], v["status"]) for v in self.events],
            [(1, "submitted"), (2, "submitted"), (3, "late"), (4, "late")],
        )
        self.assertEqual([w["id"] for w in ops.pending(self.db, self.now)], [3, 4])
        client.match(
            self.db,
            offer(ids, at=int(self.now)),
            self.events.append,
            slow,
            self.clock,
        )
        self.assertEqual(sent, [1, 2, 3, 4])
        self.assertEqual(ops.pending(self.db, self.now), [])

    def test_revoke_and_replace_while_another_item_is_in_flight(self):
        ids = range(1, 5)
        self.enroll(ids)
        sent = []

        def notify(item, until):
            sent.append(item.id)
            if item.id == 1:
                # A second process must be able to commit while the OS call runs.
                with ops.state(self.home, ORIGIN) as other:
                    self.now += 0.2
                    self.assertEqual(ops.remove(other, 2), 1)
                    self.assertEqual(ops.remove(other, 3), 1)
                    self.enroll([3], other, self.now, cap=99000)
            return True

        client.match(self.db, offer(ids), self.events.append, notify, self.clock)
        self.assertEqual(sent, [1, 4])
        (row,) = ops.pending(self.db, self.now)
        self.assertEqual((row["id"], row["cap"], row["added"]), (3, 99000, self.now))

    def test_unconfirmed_attempts_never_repeat(self):
        ids = range(1, 4)
        self.enroll(ids)
        sent = []

        def uncertain(item, until):
            sent.append(item.id)
            if item.id == 1:
                raise OSError
            if item.id == 2:
                raise TimeoutExpired("test", 2)
            return False

        client.match(self.db, offer(ids), self.events.append, uncertain, self.clock)
        self.assertEqual([v["status"] for v in self.events], ["unconfirmed"] * 3)
        self.assertEqual(ops.pending(self.db, self.now), [])
        client.match(self.db, offer(ids), self.events.append, uncertain, self.clock)
        self.assertEqual(sent, [1, 2, 3])

    def run_streams(self, streams, fetch):
        self.enroll([1])
        it = iter(streams)
        client.listen(
            self.db,
            lambda: io.BytesIO(next(it)),
            fetch,
            self.events.append,
            clock=self.clock,
            sleep=lambda _: None,
        )
        self.assertEqual(
            [v for v in self.events if v["status"] == "older"], [{"status": "older"}]
        )
        sent = [v for v in self.events if v["status"] == "candidate"]
        self.assertEqual([(v["as_of"], v["total_krw"]) for v in sent], [(T, 99999)])

    def test_skip_older_frame_but_accept_same_second_price_change(self):
        high = hub.encode(offer([1], price=95001))
        stale = hub.encode(offer([1], at=T - 1))
        current = hub.encode(offer([1], price=94999))
        self.run_streams([high + stale + current], self.fail)

    def test_reconnect_retains_time_of_direct_read(self):
        stale = hub.encode(offer([1], at=T - 1))
        current = hub.encode(offer([1], price=94999))
        self.run_streams([b"", stale + current], lambda path: offer([1], price=95001))

    def test_direct_recovery_cannot_replace_a_newer_frame(self):
        high = hub.encode(offer([1], price=95001))
        current = hub.encode(offer([1], price=94999))
        # Isolate the listener's guard from snapshot's own request-time guard.
        with patch.object(
            api, "snapshot", return_value=(offer([1], at=T - 1), 1)
        ) as read:
            self.run_streams([high, current], self.fail)
        read.assert_called_once()
