"""Bounded change evidence and a one-shot, locally supervised resource read."""

import os
import tempfile
import time
import unittest
from copy import deepcopy
from pathlib import Path

from optional import catch_renew_lotwake as score
from optional import catch_renew_lotwake_capture as capture
from tools import offerwatch_renew_lotwake as w
from tools import offerwatch_renew_lotwake_mcp as pipe

k = w.keep
scope = capture.MARKET
profile = capture.kit.CONFIG


def event(packet, now=None, cancel=()):
    return {
        "packet": packet,
        "now": now if now is not None else packet["head"]["current"]["observed"],
        "cancel": list(cancel),
    }


class Local(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        doc = score.load("first")
        cls.samples = {}
        for row in doc["rows"]:
            name, delay, _ = row["step"]
            if not delay:
                cls.samples.setdefault(name, []).append(capture.input_row(row["store"]))

    def setUp(self):
        self.m = k.create(scope)
        self.r = k.create(scope, profile)
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.path = Path(self.folder.name).resolve()
        self.opened, self.over, self.back, self.end = deepcopy(self.samples["priceGap"])
        self.opaque = deepcopy(self.samples["foreign"][1])

    def at(self, row, stamp):
        item = deepcopy(row)
        item["observed"] = stamp
        if item["probes"]:
            item["probes"]["observed"] = stamp
        return w.publish(self.m, item)

    def ingest(self, p, now=None):
        return w.accept(self.r, event(p, now))

    def test_above_then_back(self):
        a = self.at(self.opened, 10)
        self.assertFalse(self.ingest(a)["inbox"])
        self.at(self.over, 20)
        c = self.at(self.back, 30)
        result = self.ingest(c)
        self.assertEqual(result["changed"], ["one"])
        self.assertEqual(
            result["inbox"]["one"], {"entry": 3, "total": 292000, "until": 3030}
        )
        self.assertEqual(self.ingest(c)["changed"], [])
        self.assertEqual(self.ingest(a, 31)["result"], "older")
        self.assertEqual(self.ingest(c, 3029)["inbox"], result["inbox"])
        self.assertEqual(self.ingest(c, 3030)["withdrawn"], ["one"])

    def test_registration_after_gap(self):
        self.at(self.opened, 10)
        self.at(self.over, 20)
        self.assertEqual(self.ingest(self.at(self.back, 30))["changed"], [])

    def test_boundary_exactly_at_cap(self):
        cfg = deepcopy(profile)
        cfg["watches"][0]["cap"] = 295000
        self.r = k.create(scope, cfg)
        self.ingest(self.at(self.opened, 1))
        self.at(self.over, 2)
        self.assertFalse(self.ingest(self.at(self.back, 3))["inbox"])

    def test_cancel_survives_a_new_revision(self):
        self.ingest(self.at(self.opened, 1))
        w.accept(self.r, event(None, 2, ["one"]))
        self.at(self.over, 3)
        self.assertFalse(self.ingest(self.at(self.back, 4))["inbox"])

    def test_same_revision_forged_price(self):
        a = self.at(self.opened, 10)
        self.ingest(a)
        preserved = deepcopy(self.r)
        p = self.at(self.opened, 30)
        p["recent"].extend(
            [[20, 1, [194000, 291000, 291000, 388000]], [30, 1, p["recent"][0][2]]]
        )
        with self.assertRaises(ValueError):
            self.ingest(p)
        self.assertEqual(self.r, preserved)

    def test_mixed_error(self):
        self.ingest(self.at(self.opened, 1))
        self.opaque["probes"]["carts"]["21"][0]["steps"][0]["error"] = "ship_error"
        self.at(self.opaque, 2)
        self.assertFalse(self.ingest(self.at(self.back, 3))["inbox"])

    def test_opaque_confirmed_both_orders(self):
        self.ingest(self.at(self.opened, 1))
        self.assertEqual(self.at(self.opaque, 2)["recent"][-1][2], [None, None, 0, 0])
        self.assertEqual(self.ingest(self.at(self.back, 3))["changed"], ["one"])

    def test_missing_cart(self):
        self.opaque["probes"]["carts"]["21"][1] = None
        self.assertIsNone(self.at(self.opaque, 2)["recent"][-1][2][2])

    def test_same_add_order_is_insufficient(self):
        carts = self.opaque["probes"]["carts"]["21"]
        carts[1] = deepcopy(carts[0])
        self.assertIsNone(self.at(self.opaque, 2)["recent"][-1][2][2])

    def test_wrong_total_is_insufficient(self):
        self.opaque["probes"]["carts"]["21"][0]["total"] += 1
        self.assertIsNone(self.at(self.opaque, 2)["recent"][-1][2][2])

    def test_moment_of_confirmation(self):
        unknown = {**self.opaque, "probes": None}
        self.ingest(self.at(self.opened, 1))
        self.ingest(self.at(unknown, 2))
        self.at(self.opaque, 3)
        self.at(unknown, 4)
        self.assertEqual(self.ingest(self.at(self.back, 5))["changed"], ["one"])

    def test_rollback(self):
        self.at(self.opened, 1)
        before = deepcopy(self.m)
        invalid = deepcopy(self.opaque)
        invalid["probes"]["scope"]["series"] = "different"
        with self.assertRaises(ValueError):
            self.at(invalid, 2)
        self.assertEqual(before, self.m)

    def test_lookback(self):
        for n in (1, 15, 16, 30):
            self.m = k.create(scope)
            self.r = k.create(scope, profile)
            self.ingest(self.at(self.opened, 1))
            self.at(self.over, 2)
            for i in range(n):
                low = deepcopy(self.back)
                low["local"]["stock"]["items"][0]["unit"] -= i
                pkt = self.at(low, i + 3)
            self.assertEqual(len(pkt["recent"]), min(n + 2, 16))
            self.assertEqual(bool(self.ingest(pkt)["changed"]), n < 16)

    def test_longer_outage_after_rule(self):
        self.ingest(self.at(self.opened, 1))
        self.at(self.samples["rule"][1], 2)
        for i in range(30):
            low = deepcopy(self.back)
            low["local"]["stock"]["items"][0]["unit"] -= i
            pkt = self.at(low, i + 3)
        self.assertEqual(self.ingest(pkt)["changed"], ["one"])

    def test_alert_precondition(self):
        self.assertEqual(w.due(420, 1000), {"show": True, "close": 960})
        self.assertFalse(w.due(421, 1000)["show"])
        self.assertFalse(w.due(1000, 1000)["show"])
        for now in (1.5, True, -1):
            with self.assertRaises(ValueError):
                w.due(now, 1000)

    def test_signal_or_timer(self):
        for msg, expected in [(b"R", "ready"), (b"", "timer"), (b"E", "timer")]:
            r, s = os.pipe()
            try:
                os.write(s, msg)
                os.close(s)
                due = time.monotonic_ns() // 1000 + (1000000 if msg == b"R" else 5000)
                self.assertEqual(pipe.wait_until(due, r), expected)
            finally:
                os.close(r)

    def test_isolated_reader(self):
        app = self.path / "비서.pyz"
        app.write_bytes(capture.kit.app())
        s = self.path / "shop.db"
        r = self.path / "개인.db"
        k.init(s, scope)
        k.init(r, scope, profile)
        for i, item in enumerate((self.opened, self.over, self.back)):
            w.apply(s, "seller", item)
            if i == 1:
                continue
            data = pipe.read_once(app, s, r, scope, 0, at=item["observed"])
            self.assertEqual(data["result"]["changed"], ["one"] if i else [])
        self.assertFalse(
            pipe.read_once(app, s, r, scope, 0, at=item["observed"])["result"][
                "changed"
            ]
        )
        bad = deepcopy(self.opaque)
        bad["observed"] = item["observed"] + 1
        saved = w.latest(s)
        with self.assertRaises(ValueError):
            w.apply(s, "seller", bad)
        self.assertEqual(saved, w.latest(s))

    def test_profiles(self):
        cfg = deepcopy(profile)
        cfg["watches"] = [
            dict(cfg["watches"][0], id=f"p{i}", cap=291999 + i % 2) for i in range(256)
        ]
        self.r = k.create(scope, cfg)
        self.ingest(self.at(self.opened, 1))
        self.at(self.over, 2)
        out = self.ingest(self.at(self.back, 3))
        self.assertEqual(set(out["changed"]), {f"p{i}" for i in range(1, 256, 2)})

    def test_public_projection(self):
        pkt = self.at(self.opened, 1)
        self.assertEqual(set(pkt), {"head", "format", "recent"})
        self.assertFalse(
            set(pkt["head"]["current"]["menu"]) - {"allowed", "units", "format", "skus"}
        )
        self.assertNotIn(b'"cap"', k.encode(pkt))
        self.assertNotIn(b'"fee"', k.encode(pkt))
        self.assertNotIn(b'"one"', k.encode(pkt))

    def test_outgoing_changes_do_not_mutate_snapshot(self):
        p = self.at(self.opened, 1)
        p["recent"][0][2][0] = 0
        self.assertEqual(w.current(self.m)["recent"][0][2][0], 192000)
