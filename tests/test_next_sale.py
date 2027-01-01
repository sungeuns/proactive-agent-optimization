"""First observed new sale, cost limits and the end-to-end evidence."""

import json
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from optional import next_bridge as bridge
from optional import next_check as audit
from optional import next_live as live
from tools import next_sale as n
from tools.next_demo import BASE, event, grant


class Watch(unittest.TestCase):
    def setUp(self):
        self.now = BASE
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory())) / "state"
        self.enterContext(patch.object(n.c, "millis", lambda: self.now * 1000))
        self.cart = self.enterContext(patch.object(n, "quote"))
        self.p = grant()
        n.begin(self.folder, self.p)
        self.now += 7
        self.msg = event(1, self.now - 1, self.now)
        self.factory = lambda o: SimpleNamespace(traffic=[])

    def tick(self, m=None, *, proof=None, total=100000):
        msg = m or self.msg
        self.cart.return_value = (
            [97500, 2500, total - 100000, total],
            (self.now * 1000, proof if proof is not None else msg["offer"]),
        )
        return n.hear(self.folder, msg, self.factory)

    def cancel(self, ref=None):
        return n.hear(
            self.folder,
            {
                "origin": n.c.LAB,
                "product": 11,
                "cancel": ref or self.msg["offer"]["instance"],
                "read": self.now,
            },
        )

    def test_registration_boundaries(self):
        self.assertEqual(n.current(self.folder)["spent"], 0)
        self.assertEqual(self.tick(event(2, BASE + 1, self.now))["state"], "existing")
        self.now += 1
        self.assertEqual(self.tick(event(3, BASE + 2, self.now))["state"], "checked")
        self.assertEqual(self.cart.call_count, 1)

    def test_old_after_newer_expensive(self):
        above = event(1, self.now - 3, self.now)
        above["offer"]["unit"] = 100001
        self.assertEqual(self.tick(above)["state"], "above")
        self.assertEqual(self.tick(self.msg)["state"], "conflict")
        self.assertEqual(
            self.tick(event(1, self.now - 3, self.now - 2))["state"], "old"
        )
        self.cart.assert_not_called()
        self.now += 11
        self.assertEqual(
            self.tick(event(2, self.now - 4, self.now))["state"], "checked"
        )

    def test_stale_and_short(self):
        self.now += 30
        self.assertEqual(self.tick()["state"], "old")
        m = event(1, self.now - 2, self.now)
        m["offer"]["end"] = self.now + 4
        self.assertEqual(self.tick(m)["state"], "short")
        self.cart.assert_not_called()

    def test_crossed_and_unconfirmed_cart(self):
        other = event(2, self.now - 1, self.now)
        self.assertEqual(self.tick(proof=other["offer"])["state"], "changed")
        self.assertEqual(self.tick()["state"], "duplicate")
        self.now += 1
        self.assertEqual(
            self.tick(event(2, self.now - 1, self.now), proof=[])["state"],
            "unconfirmed",
        )
        self.now += 1
        self.assertEqual(
            self.tick(event(2, self.now - 1, self.now), total=100001)["state"],
            "changed",
        )
        self.now += 1
        self.assertEqual(self.tick(event(3, self.now - 1, self.now))["state"], "spent")
        self.assertEqual(self.cart.call_count, 3)

    def test_cancel_and_stop(self):
        self.assertEqual(self.cancel()["hide"], [])
        self.assertEqual(self.tick()["state"], "old")
        self.cart.assert_not_called()
        n.stop(self.folder)
        self.assertEqual(n.memory.current(self.folder), {"stopped": True})
        with self.assertRaises(ValueError):
            self.tick()

    def test_targeted_withdrawal(self):
        self.assertEqual(self.tick()["state"], "checked")
        self.assertEqual(
            self.cancel(event(3, BASE, BASE)["offer"]["instance"])["hide"], []
        )
        self.assertEqual(self.tick()["state"], "done")
        self.assertEqual(self.cancel()["hide"], [1])
        self.assertEqual(self.tick()["alerts"], [])

    def test_changed_after_delivery(self):
        self.assertEqual(self.tick()["state"], "checked")
        self.now += 1
        other = event(2, self.now - 1, self.now)
        other["offer"]["unit"] = 110000
        self.assertEqual(self.tick(other)["hide"], [1])
        self.assertEqual(self.cart.call_count, 1)

    def test_stop_during_checkout(self):
        def cancel(fetch, p, active):
            active()
            self.cancel()
            active()

        self.cart.side_effect = cancel
        with self.assertRaises(ValueError):
            self.tick()
        self.assertEqual(n.current(self.folder)["spent"], 1)
        self.assertIsNone(n.current(self.folder)["sent"])
        self.assertEqual(self.tick()["state"], "old")

    def test_failure_charges_and_restarts(self):
        self.cart.side_effect = TimeoutError
        with self.assertRaises(TimeoutError):
            self.tick()
        self.cart.side_effect = None
        self.assertEqual(self.tick()["state"], "duplicate")
        self.now += 29 * 86400
        valid = event(2, self.now - 5, self.now)
        self.assertEqual(self.tick(valid)["state"], "checked")
        self.now += 86400
        with self.assertRaises(ValueError):
            self.tick(valid)

    def test_concurrent_retries_and_clock(self):
        with ThreadPoolExecutor(6) as pool:
            rows = list(pool.map(lambda _: self.tick(), range(12)))
        self.assertEqual(sum(len(d["alerts"]) for d in rows), 1)
        self.assertEqual(self.cart.call_count, 1)
        self.now -= 1
        with self.assertRaises(ValueError):
            self.tick()

    def test_wire_and_policy(self):
        for corrupted in (
            {"read": self.now + 1},
            {"regular_at": self.now + 1},
            {"product": True},
            {"sku": "X"},
            {"unit": "97500"},
            {"instance": "uuid"},
            {"action": "buy"},
            {"end": self.now},
        ):
            with self.assertRaises(ValueError):
                self.tick(self.msg | {"offer": self.msg["offer"] | corrupted})
        with self.assertRaises(ValueError):
            self.tick(self.msg | {"origin": "https://elsewhere.example"})
        self.cart.assert_not_called()
        for altered in (
            {"budget": 0},
            {"until": BASE + 30 * 86400 + 1},
            {"interval": False},
            {"shipping": -1},
        ):
            with self.assertRaises(ValueError):
                n.policy(self.p | altered, BASE * 1000)


class Recorded(unittest.TestCase):
    def test_price_reader_and_sample(self):
        step = json.loads(live.path("full").read_bytes())["steps"][3]
        data = step["page"]
        msg = live.packet(step, "html")
        p = grant()
        now = step["ready"]
        self.assertEqual(n.unpack(msg, p, now), data["data"])
        for markup in (
            "<!--" + msg["html"] + "-->",
            msg["html"] * 2,
            msg["html"].replace("97,500", "97,501"),
            "<p>100,000원</p>" + msg["html"],
            msg["html"].replace("<ins ", "<ins hidden "),
        ):
            with self.assertRaises(ValueError):
                n.unpack(msg | {"html": markup}, p, now)
        page = {
            "id": 11,
            "sku": data["sku"],
            "prices": data["prices"],
            "on_sale": data["sale"],
            "extensions": {"offerwatch-next": data["data"]},
        }

        def collector(origin):
            self.assertEqual(origin, n.c.LAB)

            def fetch(path):
                self.assertEqual(path, n.c.API + "products/11")
                return n.c.compact(page), None

            return fetch

        with patch.object(n.c, "millis", lambda: data["data"]["read"] * 1000):
            self.assertEqual(
                n.sample(n.c.LAB, 11, "LEAD-B", collector), live.packet(step, "json")
            )
            page["prices"]["currency_code"] = "USD"
            with self.assertRaises(ValueError):
                n.sample(n.c.LAB, 11, "LEAD-B", collector)

    def test_paired_replay(self):
        for case in live.CASES:
            d = json.loads(live.path(case).read_bytes())
            rows = audit.verify(d, case)
            for key in ("json", "html", "one", "cart", "eager"):
                self.assertFalse(rows[key]["wrong"])
                self.assertEqual(rows[key]["valid"], case != "steady")
            self.assertEqual(rows["below"]["requests"], 0)
            self.assertEqual(rows["revoked"]["requests"], 0)
            if case in ("lost", "retro"):
                self.assertGreater(rows["dated"]["tail"], 0)
            if case == "retro":
                self.assertFalse(rows["changed"]["valid"])
            d["steps"][1]["page"]["data"]["regular_at"] += 1
            with self.assertRaises(ValueError):
                audit.verify(d, case)

    def test_tampered(self):
        case = "full"
        for action in ("requests", "proof", "frames", "prices"):
            d = json.loads(live.path(case).read_bytes())
            reply = d["lanes"]["json"]["events"][3]["reply"]
            if action == "requests":
                reply["traffic"][0][2] = 400
            if action == "proof":
                reply["proof"]["instance"] = "00000000-0000-4000-8000-000000000000"
            if action == "prices":
                d["steps"][0]["page"]["prices"]["price"] = "1000"
            if action == "frames":
                d["frames"]["json"]["ticks"][5] += 1000
            with self.assertRaises(ValueError):
                audit.verify(d, case)

    def test_withdrawal_timings(self):
        from statistics import median

        raw = json.loads(bridge.REPORT.read_bytes())
        values = bridge.grade(raw)
        for m, expected in [("warm", 7), ("zip", 124), ("wait", 473)]:
            self.assertEqual(median(r["blank"] for r in values[m]), expected)
            self.assertTrue(
                all(0 < r["blank"] - r["last"] <= r["gap"] for r in values[m])
            )
        self.assertEqual(
            min(
                a["last"] - b["blank"]
                for a, b in zip(values["zip"], values["warm"], strict=True)
            ),
            101,
        )
        raw["trials"][2]["void"]["cancel"] = raw["trials"][1]["void"]["cancel"]
        with self.assertRaises(ValueError):
            bridge.grade(raw)

    def test_aggregate_against_screens(self):
        from tools.next_page import evidence

        d = evidence()
        self.assertEqual(d["mx"], [7843, 3931, 0])
        self.assertEqual(d["records"], 21577969)
        for m, expected in {
            "native": (1, 0, 3),
            "dated": (1, 3, 12),
            "eager": (3, 0, 36),
            "cart": (3, 0, 24),
            "changed": (2, 0, 21),
            "limited": (0, 0, 12),
            "json": (3, 0, 9),
            "html": (3, 0, 9),
            "one": (3, 0, 9),
            "below": (0, 0, 0),
            "revoked": (0, 0, 0),
        }.items():
            counts = tuple(
                sum(s[m][k] for s in d["cases"].values())
                for k in ("valid", "wrong", "requests")
            )
            self.assertEqual(counts, expected, m)

    def test_zip(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "OfferWatch-Next.zip"
            path.write_bytes(live.kit.package())
            cmd = [sys.executable, "-I", "-B", path]
            response = json.loads(subprocess.check_output([*cmd, "demo"]))
            self.assertEqual(response["cart_checks"], 1)
            self.assertEqual(
                response["steps"],
                ["armed", "existing", "checked", "done", "cancel", "stopped"],
            )
            for arg in ("--guest-cart", "--new-sale"):
                r = subprocess.run(
                    [*cmd, "begin", str(Path(tmp) / "state"), arg],
                    capture_output=True,
                    check=False,
                )
                self.assertEqual(r.returncode, 2)
