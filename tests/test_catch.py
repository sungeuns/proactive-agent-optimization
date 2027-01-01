"""Event proofs, private state and paired retail simulations."""

import itertools
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from pathlib import Path

from optional import catch as audit
from optional import catch_ceiling as bound
from optional import catch_kit as kit
from optional import catch_trial as trial
from tools import offerwatch_catch as wire
from tools import offerwatch_catch_fit as fit
from tools import offerwatch_catch_local as local
from tools import offerwatch_catch_second as second


def tables(values):
    return [{"B": p} if p else {} for p in values]


def feed(prices):
    return (
        "hour,sku,total\n"
        + "".join(
            f"{i},B,{price}\n" if price else f"{i},,\n"
            for i, price in enumerate(prices)
        )
    ).encode()


class Simulation(unittest.TestCase):
    def test_merchant_output_and_live_episodes(self):
        for tail in itertools.product((0, 90, 100, 101, 120), repeat=5):
            prices = [80, *tail]
            history = tables(prices)
            reference = bound.publish(prices)
            sent = {name: {} for name in bound.ARMS}
            for t in range(2, 6):
                for mode, events in sent.items():
                    seq = history[max(1, t - (3 if mode == "twice" else 2)) : t + 1]
                    body = local.offer("S", t, seq, mode)
                    if body:
                        events[t] = second.parse(body, "S", t)["B"]
            self.assertEqual(sent, reference)
            for cap in (90, 100, 115):
                active = bound.episodes(prices, cap)
                for mode, rows in sent.items():
                    earned = {}
                    for t, path in rows.items():
                        result = wire.crossing(path, t, cap, 1)
                        if result:
                            earned.setdefault(result[0], set()).add(t)
                            self.assertEqual(prices[t], result[1])
                    depth = bound.ARMS.index(mode)
                    self.assertEqual(
                        earned,
                        {
                            k: {t for t in v if t - k <= depth}
                            for k, v in active.items()
                        },
                    )

    def test_cost_of_same_tick_bundling(self):
        p = [0, 120, 95, 99, 99, 99]
        for other in ([0, 80, 80, 75, 75, 75], [0, 80, 80, 80, 80, 80]):
            observed = [[(100, p), (100, other)]]
            values = trial.aggregate(observed, len(p))
            direct = values["results"]["loss1_2"]
            self.assertEqual(direct["target"], 1)
            self.assertEqual(direct["other_product"], int(other[3] == 75))
            self.assertEqual(direct["bundle"]["valid"], int(other[3] == 75))
            self.assertEqual(direct["repeat"]["valid"], 1)
            self.assertEqual(
                values["fees"]["bundle"]["packets"],
                values["fees"]["instant"]["packets"],
            )
            self.assertEqual(direct["instant"]["valid"], 0)

    def test_all_short_histories_and_schedules(self):
        # The true opportunities and timing bound are independent of the emitter.
        for path in itertools.product((0, 99, 101), repeat=6):
            prices = [99, *path]
            events = bound.episodes(prices, 100)
            for _, missing in trial.schedules(len(prices)):
                r = trial.score(prices, 100, missing)
                self.assertEqual(r["target"], list(events))
                for mode, depth in (("instant", 0), ("repeat", 1)):
                    self.assertEqual(
                        r[mode]["valid"],
                        [
                            k
                            for k, v in events.items()
                            if any(t - k <= depth for t in v - missing)
                        ],
                    )
                self.assertEqual(
                    r["history"]["valid"],
                    [
                        k
                        for k, v in events.items()
                        if any(t - k <= 1 and t % 2 for t in v - missing)
                    ],
                )
                for key, step in (("hourly", 1), ("periodic", 2)):
                    last = 1
                    good = []
                    bad = 0
                    for t in range(1, len(prices), step):
                        if t in missing:
                            continue
                        if prices[last] > 100 and prices[t] == 99:
                            hits = [k for k, v in events.items() if k > last and t in v]
                            good.extend(hits)
                            bad += not hits
                        last = t
                    self.assertEqual(
                        (good, bad), (r[key]["valid"], r[key]["unsupported"])
                    )

    def test_raw_ledger(self):
        prices = [0, 110, 90, 99, 97, 0, 99]
        for lost, count in (([], 1), ([2], 1), ([2, 3], 1), ([2, 3, 4], 0)):
            out = fit.evaluate(feed(prices), 100, lost, local.offer)
            self.assertEqual(out["eligible"], 1)
            self.assertEqual(out["reachable"], count)
            self.assertEqual(out["twice"]["valid"], count)
            self.assertEqual(out["repeat"]["valid"], int(len(lost) < 2))
        for wrong in (
            b"0,,\n",
            b"7,b,1\n",
            b"7,B,0\n",
            b"7,B,1.5\n",
            b"7,A,-20\n",
            b"7,,\n7,A,1\n",
            b'7,"B",1\n',
            b"8,B,1\n",
        ):
            with self.assertRaises(ValueError):
                fit.ledger(feed(prices) + wrong)
        for missed in ([0], [1], [2, 2], [7], [True]):
            with self.assertRaises(ValueError):
                fit.evaluate(feed(prices), 100, missed, local.offer)

    def test_aggregate_pins_and_invariants(self):
        document = audit.read()
        old = trial.retail.previous.read()
        for year, panel in document["panels"].items():
            for counter in (
                "target",
                "offline_again",
                "other_product",
                "ended_or_final",
            ):
                wrong = deepcopy(panel)
                wrong["results"]["loss1_0"][counter] += 1000
                with self.assertRaises(ValueError):
                    audit.check_panel(wrong, old["panels"][year])

    def test_packet_checks(self):
        body = second.publish("Store", 5, tables([110, 99, 99, 98]))
        self.assertEqual(second.parse(body, "Store", 5), {"B": [110, 99, 99, 98]})
        for i, value in [
            (0, "v"),
            (1, "else"),
            (2, 5.0),
            (2, 6),
            (3, [["B", [101, 99, 98, 101]]]),
            (3, [["B", [100, True]]]),
            (3, [["B", [100, 0]]]),
            (3, [["B", [90, 80]], ["b", [100, 99]]]),
            (3, []),
        ]:
            document = wire.decode(body)
            document[i] = value
            with self.assertRaises(ValueError):
                second.parse(wire.encode(document), "Store", 5)
        for bad in (body + b" ", body[:-1], b"{}", b"\xff"):
            with self.assertRaises(ValueError):
                second.parse(bad, "Store", 5)
        with self.assertRaises(ValueError):
            wire.parse(body, "Store", 5)
        with self.assertRaises(ValueError):
            second.publish("Store", 5, [{"b": 80}, {}, {}, {"B": 90}])

    def test_why_three_prices_gave_two_salvageable_deals(self):
        rows = ["hour,sku,total", "0,,"]
        shop = {
            "COFFEE": [13000, 9000, 9500, 9500],
            "CUP": [11000, 9500, 11000, 11000],
            "TEA": [12000, 12000, 9900, 9900],
        }
        for name, values in shop.items():
            rows.extend(f"{t},{name},{price}" for t, price in enumerate(values, 1))
        data = "\r\n".join(rows).encode()
        report = fit.explain(data, 10000, [2, 3], local.offer)
        for snippet in [
            "할인 3건",
            "기회 2건",
            "COFFEE · 2시",
            "확인가 9,500원",
            "CUP · 2시",
            "3시에 한도 초과",
            "TEA · 3시",
            "한 번 더 4시",
            "두 번 더 4시",
        ]:
            self.assertIn(snippet, report)
        for bad in (b"1,TEA,9,500", b"1,TEA," + b"1" * 140000):
            with self.assertRaisesRegex(fit.LedgerError, "3행"):
                fit.ledger(b"hour,sku,total\n0,,\n" + bad)

    def test_isolated_kit(self):
        kit.test(kit.build())


class PrivateWatch(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.shop = Path(tmp.name) / "shop"
        self.db = Path(tmp.name) / "device"
        self.settings = {"series": "A", "sku": "B", "cap": 100, "until": 7}
        local.handle(self.db, "watch", 1, self.settings)
        local.handle(self.shop, "shop", 1, ("A", "twice", {"B": 120}))

    def step(self, op, t=None, data=None):
        return local.handle(self.db, op, t, data)["status"]

    def change(self, t, cost):
        return local.handle(self.shop, "update", t, {"B": cost})

    def test_withdrawn_and_role_binding(self):
        packet = self.change(2, 99)
        self.assertEqual(self.step("sync", 2, packet), "queued")
        with self.assertRaises(FileExistsError):
            self.step("watch", 2, self.settings)
        with self.assertRaises(ValueError):
            local.handle(self.shop, "withdraw")
        self.assertEqual(self.step("withdraw"), "withdrawn")
        self.assertEqual(self.step("take", 2), "withdrawn")
        self.assertEqual(self.step("sync", 2, packet), "withdrawn")

    def test_conflicting_price_irreversibly_stops_pending(self):
        self.step("sync", 2, self.change(2, 99))
        self.assertEqual(
            self.step("sync", 2, wire.publish("A", 2, tables([120, 98]))), "conflict"
        )
        self.assertEqual(self.step("take", 2), "conflict")

    def test_overlap_of_two_slots(self):
        self.step("sync", 2, self.change(2, 99))
        packet = second.publish("A", 4, tables([120, 98, 99, 99]))
        self.assertEqual(self.step("sync", 4, packet), "conflict")
        self.assertEqual(self.step("take", 4), "conflict")

    def test_an_unrelated_offer_does_not_hide_a_conflict(self):
        self.step("sync", 2, self.change(2, 99))
        self.assertEqual(self.step("take", 2), "review")
        other = wire.publish("A", 3, [{"C": 120}, {"C": 98}])
        self.assertEqual(self.step("sync", 3, other), "empty")
        shock = second.publish("A", 4, tables([120, 110, 101, 98]))
        self.assertEqual(self.step("sync", 4, shock), "conflict")
        self.assertEqual(self.step("take", 4), "conflict")

    def test_expiration_and_unconfirmed_price(self):
        packet = self.change(2, 90)
        self.assertEqual(self.step("sync", 2, packet), "queued")
        self.assertEqual(self.step("take", 3), "empty")
        with self.assertRaises(ValueError):
            self.step("sync", 2, packet)
        self.assertEqual(self.step("take", 7), "expired")
        self.assertEqual(self.step("take", 4), "expired")

    def test_repeatable_publish_and_private_consume(self):
        first = self.change(2, 90)
        self.assertEqual(self.change(2, 90), first)
        self.assertFalse(self.change(4, 70))
        with self.assertRaises(ValueError):
            self.change(4, 60)
        self.assertEqual(self.step("sync", 2, first), "queued")
        with ThreadPoolExecutor(max_workers=6) as pool:
            replies = list(pool.map(lambda _: self.step("take", 2), range(12)))
        self.assertCountEqual(replies, ["review"] + ["empty"] * 11)
        self.assertEqual(self.step("sync", 2, first), "replay")
        self.assertEqual(self.step("take", 2), "empty")

    def test_second_repair_still_uses_current_price(self):
        self.change(2, 97)
        self.change(3, 98)
        data = self.change(4, 99)
        self.assertEqual(self.step("sync", 4, data), "queued")
        self.assertEqual(
            local.handle(self.db, "take", 4),
            local.view("review", sku="B", entry=2, tick=4, total=99),
        )
        self.assertEqual(self.step("sync", 5, self.change(5, 88)), "empty")
        self.assertFalse(self.change(6, 108))
        self.assertEqual(self.step("sync", 7, self.change(7, 95)), "expired")
