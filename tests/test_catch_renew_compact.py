import io
import json
import tempfile
import unittest
import zipfile
from contextlib import ExitStack

from optional import catch_renew_compact as proof
from optional import catch_renew_compact_kit as kit
from tools import offerwatch_renew_compact as app
from tools import offerwatch_renew_compact_codec as codec
from tools import offerwatch_renew_compact_server as server

api = app.api
hub = app.hub
ITEM = app.wire.Item(1, "CL-01", 120000, 95000, 5000, True, 95000, 98, 160)
OLD = api.Page(100, {1: ITEM}, None, False)
NEW = api.Page(101, {2: ITEM._replace(id=2, sku="CL-02")}, None, False)


def raw(obj):
    return b"data: " + json.dumps(obj, separators=(",", ":")).encode() + b"\n\n"


class Decoder(unittest.TestCase):
    def test_copy(self):
        d = codec.Decoder()
        page = d.packet(codec.full(1, OLD))
        page.items.clear()
        self.assertEqual(d.packet(codec.delta(5, NEW, 1, OLD)), NEW)

    def test_gap(self):
        for packet in [
            codec.delta(3, NEW, 2, OLD),
            codec.full(1, NEW),
            codec.full(2, OLD._replace(at=99)),
            raw([2, 3, 101, None, True, [], []]),
            raw([2, 3, 101, None, 1, [2], []]),
            raw([2, 3, 101, None, 1, [1], [ITEM]]),
            raw([2, 3, 101, None, 1, [1, 1], []]),
            raw([2, 3, 160, None, 1, [], []]),
            raw([2, 3, 101, None, 1, [], [ITEM._replace(id=3, sku="cl-01")]]),
            raw([1, 3, 101, 101, []]),
            raw([1, 3, 101, None, [ITEM._replace(start=102)]]),
            raw([1, 3, 101, None, [ITEM._replace(fee=True)]]),
            codec.full(3, NEW)[:-1],
            b"data: [1, 3,101,null,[]]\n\n",
            b"data: " + b"x" * (api.MAX_BYTES + 1) + b"\n\n",
            hub.BEAT + hub.HOLD,
        ]:
            with self.subTest(prefix=packet[:60]):
                d = codec.Decoder()
                d.packet(codec.full(1, OLD))
                with self.assertRaises(ValueError):
                    d.packet(packet)
                with self.assertRaises(ValueError):
                    d.packet(codec.full(4, NEW))

    def test_hold(self):
        d = codec.Decoder()
        d.packet(codec.full(1, OLD))
        self.assertEqual(d.packet(hub.BEAT), "beat")
        self.assertEqual(d.packet(hub.HOLD), "hold")
        with self.assertRaises(ValueError):
            d.packet(codec.delta(2, NEW, 1, OLD))

    def test_full_equivalence(self):
        d = codec.Decoder()
        before = OLD
        d.packet(codec.full(1, before))
        for seq in range(2, 102):
            start = seq % 8 + 1
            items = {
                i: ITEM._replace(id=i, sku=f"S-{i:04}", stock=i % 3 != 0)
                for i in range(start, start + 1000)
            }
            after = api.Page(102, items, 130, False)
            self.assertEqual(
                d.packet(codec.delta(seq, after, seq - 1, before)),
                api.parse(hub.encode(after)[6:-2], api.BULLETIN),
            )
            before = after


class Bridge(unittest.TestCase):
    def test_backpressure_and_joins(self):
        with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
            board = server.Fanout(tmp, None, 300, 0, 2)

            def join():
                board.mode.compact = True
                return stack.enter_context(board.subscribe())

            def send(group, page):
                board.received = page
                board.publish(group, hub.encode(page))

            one = join()
            send([one], OLD)
            d = codec.Decoder()
            self.assertEqual(d.packet(one.get_nowait()), OLD)
            two = join()
            send([two], OLD)
            self.assertTrue(one.empty())
            self.assertTrue(two.queue[0].startswith(b"data: [1,"))
            page = OLD._replace(at=101)
            send([one, two], page)
            fragment = one.get_nowait()
            self.assertTrue(fragment.startswith(b"data: [2,"))
            self.assertEqual(d.packet(fragment), page)
            reset = two.get_nowait()
            self.assertTrue(reset.startswith(b"data: [1,"))
            self.assertEqual(codec.Decoder().packet(reset), page)
            board.publish([one, two], hub.HOLD)
            self.assertEqual(d.packet(one.get_nowait()), "hold")
            send([one, two], NEW)
            self.assertEqual(d.packet(one.get_nowait()), NEW)

    def test_demo_and_repair(self):
        rows = []
        app.demo(rows.append)
        self.assertEqual(
            [v["status"] for v in rows],
            ["waiting", "waiting", "candidate", "waiting", "reconnect", "candidate"],
        )
        self.assertEqual(
            [v["total_krw"] for v in rows if v["status"] == "candidate"],
            [100000, 100000],
        )

    def test_archive(self):
        with zipfile.ZipFile(io.BytesIO(kit.check())) as data:
            self.assertIsNone(data.testzip())
            for path in kit.MODULES:
                self.assertEqual(data.read(path), kit.source(path))
            self.assertEqual(data.read(kit.SHOP), kit.seller())

    def test_observed(self):
        s = proof.check()
        self.assertEqual(
            [s["summary"][k]["timely"] for k in proof.LANES], [4, 4, 8, 8, 8, 8]
        )
        self.assertEqual(s["gzip"], {"negotiated": 4, "checks": 56})
        self.assertEqual(sum(v["recover"] for v in s["edges"]["gap"].values()), 2)
        for k in ("fee", "ended", "revoke"):
            self.assertFalse(any(v["submitted"] for v in s["edges"][k].values()))

    def test_tampering(self):
        for tag in ("clock", "fee", "pixel", "bytes", "event", "http"):
            r = proof.raw("main")["records"][0]
            if tag == "clock":
                r["end"] += 1
            elif tag == "fee":
                r["calls"][-1][-1][4] += 1
            elif tag == "pixel":
                r["frames"][20][1] = "wrong"
            elif tag == "bytes":
                r["agents"]["delta"]["trace"][-1][2] += 100
            elif tag == "event":
                r["agents"]["delta"]["events"][-1][1]["total_krw"] += 1
            else:
                r["requests"].pop()
            with self.assertRaises(ValueError):
                proof.audit(r)
