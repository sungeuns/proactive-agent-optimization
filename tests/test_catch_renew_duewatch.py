"""Check timer bounds, re-arming, stale signals and interruption of displays."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools import offerwatch_renew_duewatch as wake
from tools import offerwatch_renew_duewatch_lease as lease


def watch(sku, at, until=60000):
    return {
        "sku": sku,
        "state": "active",
        "receivedAt": 1000,
        "until": until,
        "cost": 500,
        "hint": {"reviewAt": at},
    }


def doc(*rows):
    return {"format": wake.agent.FORMAT, "watches": list(rows)}


class Timers(unittest.TestCase):
    def test_deferred_cancel(self):
        a, b = watch("A", 11000), watch("B", 14000)
        data = doc(a, b)
        self.assertEqual(wake.schedule(data, 11000, {}, 4000), ([], 14000, {}))
        b["state"] = "revoked"
        items, next_at, seen = wake.schedule(data, 13000, {}, 4000)
        self.assertEqual(items, [{"sku": "A"}])
        self.assertIsNone(next_at)
        self.assertEqual(wake.schedule(data, 14000, seen, 4000), ([], None, seen))

    def test_guard_never_shortens_a_live_window(self):
        rows = doc(watch("A", 1400, 2000), watch("B", 1430))
        self.assertEqual(wake.schedule(rows, 1200, {}, 400)[1], 1400)
        self.assertEqual(wake.schedule(rows, 1500, {}, 400)[0], [{"sku": "B"}])
        rows["watches"][0]["until"] = 8000
        self.assertEqual(wake.schedule(rows, 1200, {}, 400, stop_at=1410)[1], 1400)
        self.assertEqual(wake.schedule(rows, 1200, {}, 400)[1], 1430)

    def test_superseded_task(self):
        row = watch("A", 1001)
        x = doc(row)
        closed = wake.schedule(x, 1400, {})[2]
        self.assertEqual(wake.schedule(x, 1401, closed)[0], [])
        row["hint"]["reviewAt"] = 2700
        self.assertEqual(wake.schedule(x, 1500, closed), ([], 2700, {}))
        self.assertEqual(wake.schedule(x, 2700, closed)[0], [{"sku": "A"}])
        row["state"] = "checked"
        self.assertEqual(wake.schedule(x, 2701, closed), ([], None, {}))

    def test_scheduled_windows(self):
        n = 0
        for b in range(1100, 1800, 10):
            for end in range(1610, 2520, 50):
                for wait in (0, 40, 350, 4000):
                    x = doc(watch("A", 1100, end), watch("B", b))
                    now = 1000
                    seen = {}
                    got = {}
                    for _ in range(3):
                        due, at, seen = wake.schedule(x, now, seen, wait)
                        for entry in due:
                            k = entry["sku"]
                            self.assertNotIn(k, got)
                            got[k] = now
                        if at is None:
                            break
                        self.assertGreater(at, now)
                        now = at
                    self.assertEqual(sorted(got), ["A", "B"])
                    self.assertTrue(1100 <= got["A"] < end - 500)
                    self.assertTrue(got["A"] <= 1100 + wait)
                    self.assertEqual(got["B"], b)
                    n += 1
        self.assertEqual(n, 5320)

    def test_watch_descriptor(self):
        def entry(name):
            return wake.EVENT.pack(3, 128, 0, 4) + name + b"\0"

        name = b"one"
        self.assertFalse(wake.changed(entry(b"two"), name))
        self.assertTrue(wake.changed(entry(b"two") + entry(name), name))
        self.assertTrue(wake.changed(wake.EVENT.pack(-1, wake.OVERFLOW, 0, 0), name))
        with self.assertRaises(OSError):
            wake.changed(wake.EVENT.pack(3, 0x800, 0, 0), name)

    def test_reject_before_sleep(self):
        for opts in [
            {"guard": 49},
            {"merge": -1},
            {"limit": 86400001},
            {"policy": "any"},
        ]:
            with self.assertRaises(ValueError):
                wake.run("missing", emit=self.fail, **opts)

    def test_file_replaced_during_read(self):
        raw = json.dumps(doc(watch("A", 1100))).encode()
        with (
            patch.object(wake.agent, "snapshot", side_effect=[raw, b"{}"]),
            patch.object(wake.agent, "clock", return_value=1200),
            self.assertRaises(ValueError),
        ):
            wake.checked(Path("missing"), {}, 0, {"reads": 0}, wake.ticks() + 5000)

    def test_hold(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "queue"
            path.write_bytes(b"{")
            seen = []
            stats = wake.run(path, limit=130, guard=50, emit=seen.append)
            self.assertEqual(seen, [{"state": "hold", "items": []}])
            self.assertEqual(stats["holds"], 1)

    def test_change_immediately_after_show(self):
        with tempfile.TemporaryDirectory() as folder:
            p = Path(folder) / "w.json"
            x = wake.agent.example(wake.agent.clock())
            p.write_text(json.dumps(x))
            a = lease.ticket(p, "OW-A")

            def show(ms):
                self.assertEqual(ms, 760)
                x["watches"][0]["state"] = "revoked"
                temp = p.with_suffix(".updated")
                temp.write_text(json.dumps(x))
                os.replace(temp, p)
                return "handle"

            closed = []
            self.assertEqual(lease.display(p, a, show, closed.append), "changed")
            self.assertEqual(closed, ["handle"])
            self.assertEqual(lease.display(p, a, self.fail, self.fail), "skip")
            self.assertIsNone(lease.ticket(p, "OW-A"))

    def test_timer_revision_ordering(self):
        x = doc(watch("A", 1004), watch("C", 1004), watch("B", 1100))
        due, at, seen = wake.schedule(x, 1004, {})
        self.assertEqual([i["sku"] for i in due], ["A", "C"])
        self.assertEqual(at, 1100)
        self.assertEqual(wake.schedule(x, 1101, seen)[0], [{"sku": "B"}])
