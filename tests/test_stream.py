"""Shared public storage must never merge personal authorization or confirmations."""

import functools
import json
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

from optional import stream_check, stream_live, stream_scale
from tools import ack, bell, stream, stream_page
from tools import store_clock as c


class Group(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.host = Path(tmp.name) / "host"
        self.t = stream_scale.START
        self.start_at = self.t
        self.fee = 2200
        self.cart = []
        self.public = stream_scale.PUBLIC
        self.config = self.public | {"until": self.t // 1000 + 200}
        self.policy = {
            "origin": c.LAB,
            "item": [11, "LEAD-B", 100000],
            "budget": 4,
            "interval": 2,
            "until": self.t // 1000 + 150,
        }

        def clock():
            return self.t

        for mod, key, fn in [
            (bell, "now", clock),
            (c, "millis", clock),
            (ack, "handoff", functools.partial(ack.handoff, clock=clock)),
        ]:
            ctx = patch.object(mod, key, fn)
            ctx.start()
            self.addCleanup(ctx.stop)
        stream.start(self.host, self.config)
        stream.join(self.host, "yes", self.policy, twice=True)
        stream.join(self.host, "quiet", self.policy | {"item": [11, "LEAD-B", 99999]})
        stream.join(self.host, "once", self.policy)

    def factory(self, origin):
        self.assertEqual(origin, c.LAB)
        q = stream_scale.Simulated(self.fee)
        self.cart.append(q)
        return q

    def tick(self, visit=False, factory=None):
        items = []
        stream.dispatch(
            self.host, visit=visit, factory=factory or self.factory, emit=items.append
        )
        return {item["member"]: item for item in items}

    def event(self, fee, hint=None):
        self.t += 5000
        self.fee = fee
        pub = self.public | {
            "ready": self.t,
            "expires": self.t + 30000,
            "total": 100000 + (fee if hint is None else hint),
        }
        packet = {"event": pub, "tag": f"{self.t:032x}"}
        self.assertEqual(stream.store(self.host, packet), {"stored": packet["tag"]})

    def test_consent_is_independent(self):
        for field in (
            {"origin": "https://else.invalid"},
            {"item": [12, "OTHER", 100000]},
            {"until": self.t // 1000 + 201},
        ):
            with self.assertRaises(ValueError):
                stream.join(self.host, "other", self.policy | field)
        self.event(0)
        self.assertEqual({v["state"] for v in self.tick().values()}, {"unregistered"})
        self.assertEqual(self.cart, [])

    def test_repeated_baseline_restart_revocation(self):
        self.tick(True)
        self.tick(True)
        self.assertEqual(len(self.cart), 3)
        self.event(0)
        first = self.tick()
        self.assertEqual([r["number"] for r in first["once"]["alerts"]], [1])
        self.assertEqual(first["quiet"]["state"], "same")
        self.assertEqual(len(self.cart), 5)
        self.assertFalse(any(v["alerts"] for v in self.tick().values()))
        self.event(2200)
        self.assertEqual(self.tick()["once"]["state"], "done")
        self.event(0)
        self.assertEqual(self.tick()["yes"]["alerts"][0]["number"], 2)
        self.assertEqual(len(self.cart), 7)
        self.assertTrue(all(len(v.calls) == 3 for v in self.cart))
        stream.stop(self.host, "quiet")
        self.assertEqual(self.tick()["quiet"]["state"], "closed")
        stream.stop(self.host)
        # The tombstone deliberately omits live policy fields. The CLI maps
        # both a missing field and an invalid active policy to exit code 2.
        with self.assertRaises((ValueError, KeyError)):
            self.tick()
        self.assertEqual(len(self.cart), 7)

    def test_inaccurate_public_signal_never_confirms_a_price(self):
        self.tick(True)
        self.event(0, hint=2200)
        self.assertEqual(self.tick()["yes"]["state"], "same")
        self.event(2200, hint=0)
        y = self.tick()["yes"]
        self.assertEqual(y, {"member": "yes", "state": "checked", "alerts": []})

    def test_offline_through_exit(self):
        self.tick(True)
        self.event(0)
        self.assertEqual(len(self.tick()["yes"]["alerts"]), 1)
        self.event(2200)
        self.event(0)
        self.assertEqual(self.tick()["yes"]["state"], "same")

    def test_parallel_runs_do_not_double_spend(self):
        self.tick(True)
        self.event(0)
        with ThreadPoolExecutor(4) as pool:
            jobs = [pool.submit(self.tick) for _ in range(4)]
            results = [job.result(timeout=10) for job in jobs]
        self.assertEqual(sum(len(r["yes"]["alerts"]) for r in results), 1)
        self.assertEqual(len(self.cart), 5)

    def test_one_inaccessible_watch_isolated(self):
        self.tick(True)
        self.event(0)
        (self.host / "members" / "once" / "watch.json").chmod(0o644)
        rows = self.tick()
        self.assertEqual(rows["once"]["state"], "failed")
        self.assertEqual(len(rows["yes"]["alerts"]), 1)

    def test_group_stop_while_cart_is_under_way(self):
        self.tick(True)
        self.event(0)
        entered = threading.Event()
        proceed = threading.Event()

        def wait():
            entered.set()
            self.assertTrue(proceed.wait(timeout=5))

        def factory(origin):
            q = self.factory(origin)
            q.abort = wait
            return q

        with ThreadPoolExecutor(1) as pool:
            r = pool.submit(self.tick, factory=factory)
            try:
                self.assertTrue(entered.wait(timeout=5))
                stream.stop(self.host)
            finally:
                proceed.set()
            self.assertFalse(any(v["alerts"] for v in r.result(timeout=5).values()))
        self.assertTrue(all(len(g.calls) <= 1 for g in self.cart[3:]))

    def test_grant_expiry_and_idle(self):
        self.tick(True)
        self.event(0)
        self.t = self.start_at + 150000
        self.event(0)
        self.assertEqual({r["state"] for r in self.tick().values()}, {"closed"})
        self.t += 30000
        result = []
        stream.dispatch(self.host, emit=result.append, factory=self.factory)
        self.assertEqual(result, [{"idle": True}])
        self.assertEqual(len(self.cart), 3)


class Evidence(unittest.TestCase):
    def test_group_costs_and_negative_control(self):
        for i in (0, 1):
            d = json.loads(stream_live.path(i).read_bytes())
            g = stream_check.verify(d, i)["groups"]
            self.assertEqual([r["hits"] for r in g.values()], [2, 4, 4, 4])
            self.assertEqual([r["calls"] for r in g.values()], [9, 6, 6, 15])
            self.assertEqual([r["carts"] for r in g.values()], [12, 9, 9, 9])
            self.assertEqual(g["json"]["body"], 1110)
            self.assertTrue(all(r["members"]["three"]["hits"] == 0 for r in g.values()))

    def test_cannot_substitute_a_quote_or_another_agent(self):
        d = json.loads(stream_live.path(0).read_bytes())
        for key in (
            "price",
            "member",
            "tag",
            "fee",
            "block",
            "time",
            "request",
            "cap",
            "late",
            "display",
        ):
            sample = deepcopy(d)
            hit = sample["lanes"]["json_one"][2]
            if key == "price":
                hit["reply"]["alerts"][0]["total"] -= 1
            elif key == "member":
                hit["reply"]["member"] = "three"
            elif key == "tag":
                sample["wire"]["native"][0]["receipt"]["other"] = "buyer"
            elif key == "fee":
                sample["public"][2]["total"]["total"] += 1
            elif key == "block":
                sample["pages"][2]["block"] = sample["pages"][1]["block"]
            elif key == "time":
                hit["start"] += 400
            elif key == "request":
                hit["reply"]["traffic"].pop()
            elif key == "cap":
                sample["policies"]["three"]["item"][2] += 1
            elif key == "late":
                hit["accepted"] = hit["reply"]["alerts"][0]["expires"]
            else:
                sample["screens"][6] = sample["screens"][8]
            with self.subTest(key=key), self.assertRaises(ValueError):
                stream_check.verify(sample)

    def test_full_results_and_small_replay(self):
        data = json.loads(stream_scale.OUT.read_bytes())
        cases = stream_scale.verify(data)
        self.assertEqual(len(cases), 7)
        for k in stream_scale.MODES:
            self.assertEqual(stream_scale.run(10, 1, k), data[0]["arms"][k])
        last = cases[-1]["arms"]
        self.assertEqual(last["routed"]["alerts"], 2000)
        self.assertEqual(last["broadcast"]["requests"], last["routed"]["requests"])

    def test_downloadable_page(self):
        data = stream_page.render()
        self.assertEqual(data, stream_page.DEST.read_bytes())
        self.assertIn(b"connect-src 'none'", data)
        self.assertNotIn(b"/* DATA */", data)
