import json
import random
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from optional import catch_renew_intraday as live
from optional import catch_renew_intraday_packet as capacity
from optional import catch_renew_intraday_recovery as recovery
from tools import offerwatch_renew_intraday as span
from tools import offerwatch_renew_intraday_agent as agent
from tools import offerwatch_renew_intraday_feed as feed
from tools import offerwatch_renew_intraday_packet as codec
from tools import offerwatch_renew_intraday_wait as observer
from tools.offerwatch_renew_reprice import update

EX = Path(__file__).resolve().parents[1] / "examples/renew-intraday"
DAY = 1798588800000
DATE = "2026-12-30"


def sample():
    return (EX / "periods.csv").read_bytes()


class Times(unittest.TestCase):
    def test_boundary(self):
        raw = (EX / "intervals.csv").read_bytes()
        for t, ok in [(0, True), (1600, True), (1601, False), (4400, False)]:
            d = span.exercise(raw, t, 1200, 100000)
            self.assertEqual(d["full"], ok)
            self.assertEqual(d["compact"], ok)
        self.assertEqual(span.parse(raw), span.normalize(feed.parse(sample())[1]))
        self.assertFalse(span.exercise(raw, 0, 1200, 99999)["full"])

    def test_no_join_over_gaps(self):
        a = [0, 600, 110000, 1]
        for other in (
            [601, 1201, 110000, 1],
            [600, 1200, 110001, 1],
            [600, 1200, 110000, 0],
        ):
            self.assertFalse(span.matches([a, other], 0, 1200, 100000))
        self.assertTrue(span.matches([a, [600, 1200, 110000, 1]], 0, 1200, 100000))

    def test_reduction(self):
        rng = random.Random(311)
        for _ in range(1800):
            rows = []
            t = 0
            for _ in range(rng.randrange(1, 20)):
                u = t + rng.randrange(1, 15)
                rows.append([t, u, rng.randrange(10, 15), rng.randrange(2)])
                t = u + rng.randrange(2)
            hold = rng.randrange(1, 21)
            cap = rng.randrange(9, 16)
            joined = rng.randrange(t + 1)
            prices = [None] * t
            for a, b, price, sale in rows:
                if sale and price > cap:
                    prices[a:b] = [price] * (b - a)
            answer = any(
                prices[j] is not None and len(set(prices[j : j + hold])) == 1
                for j in range(joined, t - hold + 1)
            )
            kept = span.select(rows, hold)
            current = ["Shop", "Test", "63122", 50, DAY + t, DAY + t + 6000, 1, 10]
            _, decoded, _ = codec.decode(codec.packet(current, rows, hold))
            for options in (rows, kept, decoded):
                self.assertEqual(span.matches(options, joined, hold, cap), answer)

    def test_invalid(self):
        for row in ("0,0,1,1", "00,1,1,1", "1,2,0,1", "1,2,3,2", "1,2,3,1\n1,2,4,1"):
            with self.assertRaises(ValueError):
                span.parse((span.HEADER + "\n" + row).encode())


class Input(unittest.TestCase):
    def test_feed(self):
        for fmt in ("html", "json"):
            ref = feed.compile_offer(sample(), DATE, 1200, fmt)
            row, records, hold = agent.decode(ref)
            self.assertEqual(
                row, ["Demo", "RP-01", "63122", 9, DAY + 4400, DAY + 29400, 1, 100000]
            )
            self.assertEqual(records, [[0, 1300, 109000, 1], [1600, 2800, 105000, 1]])
            self.assertEqual(hold, 1200)
            for bad in (ref + b" ", ref * 2, ref.replace(b"100000", b"0100000")):
                with self.assertRaises(ValueError):
                    agent.decode(bad)

    def test_scope(self):
        for old, new in [
            (b"Demo", b"Other"),
            (b"RP-01", b"RP-02"),
            (b"63122", b"63123"),
            (b",3,", b",1,"),
            (b"1798588800000", b"1798588799999"),
            (b"1798588801300", b"1798588801301"),
            (b",4000,", b",-1,"),
        ]:
            with self.assertRaises(ValueError):
                feed.compile_offer(sample().replace(old, new, 1), DATE, 1200, "html")
        with self.assertRaises(ValueError):
            feed.compile_offer(sample(), "2026-12-29", 1200, "json")

    def test_damage(self):
        row, rows = feed.parse(sample())
        packet = codec.packet(row, rows, 1200)
        for bad in (
            b" ",
            packet + b"\n",
            packet.replace(b"-4000", b"5000"),
            packet.replace(b"1300", b"0"),
            packet.replace(b",1]", b",10001]"),
            packet.replace(b"1300", b"true"),
            packet.replace(b"1500", b"5500"),
        ):
            with self.assertRaises(ValueError):
                codec.decode(bad)

    def test_large(self):
        raw = capacity.cap.offer("fall", 200)
        for fmt in ("html", "json"):
            with self.assertRaises(ValueError):
                feed.compile_offer(raw, DATE, 1200, fmt)
        data = codec.packet(*feed.parse(raw), 1200)
        self.assertEqual(len(codec.decode(data)[1]), 200)
        with self.assertRaises(ValueError):
            codec.packet(*feed.parse(capacity.irregular(500)), 1200)


class Local(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name).resolve()
        self.db = self.folder / "store.db"
        self.sale = self.folder / "1.json"
        clock = patch.object(agent, "now", return_value=DAY + 1600)
        self.addCleanup(clock.stop)
        self.timer = clock.start()
        self.watch = (EX / "watch.csv").read_bytes()
        agent.enroll(self.db, self.watch, consent=True, minimum=1200)
        self.timer.return_value = DAY + 4500
        self.week = self.folder / agent.FILE
        update(self.week, live.plan.history("rise", DAY // span.DAY))
        self.data = codec.packet(*feed.parse(sample()), 1200)
        with agent.db.device(self.db) as profile:
            self.device = profile.copy()
        self.body = codec.narrow(self.data, self.device, DAY + 4500)
        update(self.sale, self.body)
        self.cart = (
            (EX / "cart.csv")
            .read_bytes()
            .replace(b"1800000001000", str(DAY + 4500).encode())
        )

    def test_observe(self):
        update(self.sale, b"pending")
        with ThreadPoolExecutor(1) as pool:
            result = pool.submit(observer.wait, self.db, self.sale, 3)
            time.sleep(0.08)
            update(self.sale, self.body)
            result = result.result()
        self.assertEqual(result["status"], "check")
        self.assertEqual(result["orders"], 0)
        self.assertEqual(agent.resolve(self.db, self.sale)["status"], "check")

    def test_retry(self):
        with patch.object(
            agent, "resolve", side_effect=[ValueError(), {"status": "check"}]
        ) as probe:
            self.assertEqual(observer.check(self.db, self.sale)["status"], "check")
            self.assertEqual(probe.call_count, 2)
        with (
            patch.object(agent, "resolve", side_effect=ValueError()) as probe,
            self.assertRaises(ValueError),
        ):
            observer.check(self.db, self.sale)
        self.assertEqual(probe.call_count, 2)

    def test_private(self):
        for patch_data in (
            {"active": False},
            {"scope": ["Demo", "RP-02", "63122"]},
            {"sustained": 1},
            {"claimed": DAY // span.DAY},
        ):
            with self.assertRaises(ValueError):
                codec.narrow(self.data, self.device | patch_data, DAY + 4500)
        with self.assertRaises(ValueError):
            codec.narrow(self.data, self.device, DAY + 30000)
        later = codec.narrow(
            self.data, self.device | {"created": DAY + 1601}, DAY + 4500
        )
        self.assertEqual(agent.decode(later)[1], [])

    def test_one(self):
        with ThreadPoolExecutor(6) as pool:
            rows = list(
                pool.map(
                    lambda _: agent.resolve(self.db, self.sale, self.cart)["status"],
                    range(6),
                )
            )
        self.assertEqual(rows.count("claimed"), 1)
        self.assertEqual(rows.count("consumed"), 5)

    def test_consent_and_cart(self):
        with self.assertRaises(ValueError):
            agent.enroll(self.folder / "new", self.watch, consent=False, minimum=1200)
        for src, dst in (
            (b"100000,", b"100001,"),
            (b",9,", b",8,"),
            (b",1\n", b",0\n"),
        ):
            self.assertEqual(
                agent.resolve(self.db, self.sale, self.cart.replace(src, dst))[
                    "status"
                ],
                "cart",
            )
        agent.revoke(self.db)
        self.assertEqual(
            agent.resolve(self.db, self.sale, self.cart)["status"], "revoked"
        )

    def test_wrong_duration(self):
        update(self.sale, feed.compile_offer(sample(), DATE, 1, "json"))
        with self.assertRaises(ValueError):
            agent.resolve(self.db, self.sale)


class Evidence(unittest.TestCase):
    def test_history(self):
        report = live.payload()
        self.assertEqual(report, json.loads(live.OUT.read_bytes()))
        self.assertEqual(report["methods"]["current"]["screens"]["wrong"], 20)
        self.assertEqual(
            report["methods"]["retry"]["screens"], {"quiet": 32, "shown": 28, "miss": 4}
        )

    def test_cache(self):
        report = recovery.payload()
        self.assertEqual(report, json.loads(recovery.OUT.read_bytes()))
        self.assertEqual(report["methods"]["watch"]["reads"], 76)
        self.assertEqual(
            report["methods"]["watch"]["screens"], report["methods"]["100ms"]["screens"]
        )

    def test_tampering(self):
        shop = live.read("first")
        shop["runs"][0]["prior"][0][0]["events"][0][1] += 1
        with self.assertRaises((AssertionError, ValueError)):
            live.audit(shop, False)
        shop = recovery.read("first")
        shop["runs"][0]["lanes"][1]["transport"]["save"] = 0
        with (
            recovery.trial.configure(),
            self.assertRaises((AssertionError, ValueError)),
        ):
            live.audit(shop, False, transport=recovery.transport)
