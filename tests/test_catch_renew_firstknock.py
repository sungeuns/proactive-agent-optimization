"""Regression tests for local trigger decisions, actual evidence, and opt-out."""

import copy
import json
import unittest

from optional import catch_renew_firstknock as study
from tools import offerwatch_renew_firstknock as agent
from tools import offerwatch_renew_firstknock_listen as client


class Marker(unittest.TestCase):
    def test_slots_are_stable(self):
        a = "b1 " + "0" * 512 + "\n"
        for index in range(64):
            k = 3 + index * 8
            b = a[:k] + "c452010e" + a[k + 8 :]
            self.assertEqual(study.affected(a, b), {index})
            self.assertEqual(agent.tag(b, index + 64), agent.tag(b, index + 128))

    def test_recovery(self):
        ok = "k1 " + "a" * 24 + "\n"
        for raw in (
            None,
            [],
            ok.strip(),
            ok + "x",
            ok * 2,
            ok.replace("a", "."),
            "b1 " + "F" * 512 + "\n",
        ):
            self.assertEqual(agent.wake(raw, 10, None, True), {"action": "recover"})
        saved = agent.tag(ok, 10)
        self.assertEqual(agent.wake(ok, 10, saved, True)["action"], "wait")
        self.assertEqual(agent.wake(ok, 10, saved, True, True)["action"], "refresh")
        self.assertEqual(agent.wake(ok, 10, None, False), {"action": "off"})

    def test_hold(self):
        for bad in (
            b"{}",
            b"[]",
            b"?",
            b"0",
            b"[" * 2000,
            b"\xff",
            b'{"op":"wake","op":"other"}',
            b" " * 65537,
        ):
            self.assertEqual(agent.evaluate(bad), {"action": "hold"})

    def test_listener(self):
        self.assertEqual(
            client.demo(), ["baseline", "wait", "retry", "quiet", "check_cart"]
        )

        def read(path):
            if path == client.SIGNAL:
                return "k1 " + "a" * 24 + "\n"
            return json.dumps(
                {
                    "id": 10,
                    "sku": "OW-D",
                    "prices": {
                        "currency_code": "KRW",
                        "currency_minor_unit": 0,
                        "price": "118000",
                    },
                    "is_purchasable": True,
                    "is_in_stock": True,
                }
            )

        w = json.loads(study.listener.EXAMPLE.read_bytes())
        service = client.Listener(w, read)
        self.assertEqual(
            [service.step() for _ in range(13)], ["baseline", *(["wait"] * 11), "quiet"]
        )
        w["enabled"] = False
        self.assertEqual(service.step(), "off")
        w["enabled"] = True
        self.assertEqual(service.step(), "off")

    def test_reject_wrong_offer(self):
        w = json.loads(study.listener.EXAMPLE.read_bytes())
        for changes in (
            {"sku": "OW-X"},
            {"id": 11},
            {"id": True},
            {"is_in_stock": 1},
            {"prices": {}},
            {
                "prices": {
                    "currency_code": "USD",
                    "currency_minor_unit": 0,
                    "price": "110000",
                }
            },
        ):
            row = {
                "id": 10,
                "sku": "OW-D",
                "prices": {
                    "currency_code": "KRW",
                    "currency_minor_unit": 0,
                    "price": "110000",
                },
                "is_purchasable": True,
                "is_in_stock": True,
            }

            def read(path, item=row | changes):
                return (
                    "k1 " + "b" * 24 + "\n"
                    if path == client.SIGNAL
                    else json.dumps(item)
                )

            self.assertEqual(client.Listener(w, read).step(), "hold")

    def test_ports(self):
        for bad in (0, True, 1023, 65536, "outside"):
            with self.assertRaises(ValueError):
                client.local(bad)


class Evidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.clock = study.read(study.TRACE, study.PINS["trial"])

    def test_six_arms(self):
        data = study.check()["sales"]
        self.assertEqual(
            [data["arms"][k]["timely"] for k in study.live.MODES], [6, 6, 10, 8, 8, 10]
        )
        self.assertEqual(
            [data["arms"][k]["pages"] for k in study.live.MODES],
            [16, 11, 48, 15, 15, 18],
        )
        self.assertEqual(sum(r["unwanted"] for r in data["arms"].values()), 0)

    def test_reject_edited_trace(self):
        base = self.clock["stores"][0]["trials"][0]
        for key, ref in [
            (("saved", "end"), base["stop"]),
            (("screen", 0, "shown"), 0),
            (("visits", 0, "cart", "result", "total"), 109999),
            (("normalCart", "status"), 400),
            (("visits", 0, "page", "price"), 104000),
            (("timing", 0, 4), ["fast"]),
            (("watch", "enabled"), False),
            (("saved", "stamp"), base["markers"][0]),
            (("close", "orders"), 1),
        ]:
            with self.subTest(key=key):
                x = copy.deepcopy(base)
                node = x
                for k in key[:-1]:
                    node = node[k]
                node[key[-1]] = ref
                with self.assertRaises(ValueError):
                    study.trial(x, 0, 0)

    def test_cart_and_deadline(self):
        r = self.clock["stores"][0]["trials"][0]
        v = r["visits"][0]
        args = {
            "op": "review",
            "watch": r["watch"],
            "page": v["page"],
            "cart": v["cart"],
            "now": r["stop"] - 1,
        }

        def run(**changes):
            return agent.evaluate(json.dumps(args | changes).encode())["action"]

        self.assertEqual(run(), "candidate")
        self.assertEqual(run(now=r["stop"]), "expired")
        self.assertEqual(run(watch=r["watch"] | {"seen": True}), "seen")
        self.assertEqual(run(watch=r["watch"] | {"enabled": False}), "off")
        for bad in (
            {"currency": "USD"},
            {"quantity": True},
            {"end": r["stop"]},
            {"sku": "OW-D1"},
            {"status": 400},
        ):
            self.assertEqual(run(cart=v["cart"] | bad), "hold")

    def test_probe_and_http(self):
        data = study.read(study.listener.OUT, study.PINS["listen"])
        data["shops"][0]["events"][7]["requests"].pop()
        with self.assertRaises(ValueError):
            study.listen(data)
        doc = study.read(study.PROBE, study.PINS["probe"])
        doc[1]["stamps"][10] = doc[1]["stamps"][9]
        with self.assertRaises(ValueError):
            study.probe(doc)
