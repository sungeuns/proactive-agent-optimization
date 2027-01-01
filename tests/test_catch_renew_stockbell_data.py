"""Independent short calendars, stock labels and the actual frame pairing."""

import unittest
from copy import deepcopy
from itertools import pairwise, product
from unittest.mock import patch

from optional import catch_renew_stockbell_data as d
from tools import offerwatch_renew_stockbell as feed

AVAILABLE = (d.ON, 90)
OFF_WITH_PRICE = (d.OFF, 90)
SOLD = (d.OFF, 0)
MIXED = (d.MAYBE, 0)


def replay(rows, days=None):
    out = d.book()
    d.assess(out, rows, days if days is not None else list(range(len(rows))))
    return out


class SnapshotTests(unittest.TestCase):
    def test_opposing_or_non_boolean_signals_are_not_stock_evidence(self):
        wool = {
            "productId": "x",
            "price": 90,
            "isAvailable": False,
            "inStoreAvailabilityInfo": {"status": "UNAVAILABLE"},
        }
        self.assertEqual(d.fields(wool, True)[1], OFF_WITH_PRICE)
        for flag, status in [
            (True, "UNAVAILABLE"),
            (False, "IN_STOCK"),
            (False, "SEE_IN_STORE"),
            (1, "IN_STOCK"),
            (None, "UNAVAILABLE"),
        ]:
            row = wool | {
                "isAvailable": flag,
                "inStoreAvailabilityInfo": {"status": status},
            }
            self.assertEqual(d.fields(row, True)[1][0], d.MAYBE)
        coles = {
            "id": 7,
            "size": "1pc",
            "availabilityType": "InStoreAndOnline",
            "availability": False,
            "pricing": {"now": d.Decimal("0.90")},
        }
        self.assertEqual(d.fields(coles, False)[1], OFF_WITH_PRICE)
        self.assertEqual(
            d.fields(coles | {"availabilityType": "InStoreOnly"}, False)[1],
            (d.MAYBE, 90),
        )
        self.assertEqual(d.fields(coles | {"availability": True}, False)[1], AVAILABLE)
        self.assertIsNone(d.fields(coles | {"size": ""}, False))

    def test_exhaustive_adjacent_labels_and_prices(self):
        options = (
            AVAILABLE,
            SOLD,
            OFF_WITH_PRICE,
            MIXED,
            d.ABSENT,
            (d.ON, 0),
            (d.MAYBE, 90),
        )
        for sample in product(options, repeat=4):
            if sample[0] == d.ABSENT:
                continue
            g = replay(sample)
            starts = [
                i
                for i in range(1, 4)
                if sample[i - 1][0] == d.OFF and sample[i] == AVAILABLE
            ]
            price = [i for i in range(1, 4) if not sample[i - 1][1] and sample[i][1]]
            confirmed = g["policies"]["confirmed"]
            self.assertEqual(confirmed["sent"], len(starts))
            self.assertEqual(g["policies"]["price"]["sent"], len(price))
            self.assertEqual(
                g["policies"]["price"]["hit"], len(set(price) & set(starts))
            )
            self.assertEqual(g["events"]["repeats"], max(len(starts) - 1, 0))
            self.assertEqual(
                g["events"]["priorOffPrice"],
                sum(sample[i - 1] == OFF_WITH_PRICE for i in starts),
            )
            d.verify_shop(
                g
                | {
                    "input": {
                        "rows": g["audits"]["seen"],
                        "empty": 0,
                        "badKey": 0,
                        "duplicates": 0,
                    }
                },
                4,
            )

    def test_confirmation_without_usable_amount_and_mixed_marker(self):
        g = replay([SOLD, (d.ON, 0), AVAILABLE, d.ABSENT, AVAILABLE, MIXED, AVAILABLE])
        self.assertEqual(g["events"]["returns"], 0)
        self.assertEqual(g["events"]["noAmount"], 1)
        self.assertEqual(g["policies"]["price"]["contradicted"], 1)
        self.assertEqual(g["policies"]["price"]["uncertain"], 2)

    def test_hidden_observations_and_delay(self):
        g = replay([SOLD, AVAILABLE, AVAILABLE, SOLD, AVAILABLE, AVAILABLE])
        self.assertEqual(g["hidden"]["1"]["lateSingle"], 2)
        self.assertEqual(g["hidden"]["1"]["fromOffFresh"], 0)
        self.assertEqual(g["hidden"]["3"]["split"], 1)
        self.assertEqual(g["hidden"]["3"]["fromOffFresh"], 1)
        self.assertEqual(g["next"]["yes"], 2)
        self.assertEqual(g["cooldown"]["3"], 2)
        self.assertEqual(g["cooldown"]["7"], 1)

    def test_exact_phase_sums(self):
        for down, up, p in product(range(1, 13), repeat=3):
            brute = sum(-down <= x - p < 0 and x < up for x in range(p))
            self.assertEqual(d.phases(down, up, p), brute)

    def test_fuel_conflicts_and_unknown(self):
        g = d.gas_book()
        trace = [
            (0, 1300),
            (2, 9999),
            (3, 9999),
            (4, 1000),
            (4, 1100),
            (5, 1300),
            (6, 9999),
            (9, 1500),
            (10, 1600),
            (15, 9999),
            (19, 1500),
        ]
        rows = d.archive.timeline(trace, g["audit"])
        self.assertEqual([b[0] - a[0] for a, b in pairwise(rows)][:3], [2, 1, 1])
        d.gas_run(g, rows, 21)
        self.assertEqual(g["events"]["returns"], 2)
        self.assertEqual(g["events"]["uncertain"], 1)
        self.assertEqual(g["events"]["censored"], 1)
        self.assertEqual(g["events"]["another"], 1)
        self.assertEqual(g["cooldown"]["1"], 1)
        self.assertLess(g["periodic"]["5"]["samePrice"], g["periodic"]["5"]["stock"])

    def test_tamper_check(self):
        doc = deepcopy(d.read())
        doc["retail"]["colesDaily"]["stores"]["0"]["events"]["same"] += 1
        with self.assertRaises(ValueError):
            d.verify(doc)


class PublisherTests(unittest.TestCase):
    def run_gate(self, fmt, rows, interval):
        market = {
            "shop": "public",
            "zone": "test",
            "block": "g1",
            "codes": ["p"],
            "until": 100000,
        }
        seller = feed.Publisher(market, fmt)
        listener = feed.Gate(market, [["p", 100]], "confirmed-" + fmt)
        result = []
        with (
            patch.object(feed.fg, "clock") as now,
            patch.object(feed.prior, "us") as clock,
        ):
            for seq, (state, total) in enumerate(rows, 1):
                stamp = seq * interval
                now.return_value = stamp
                clock.return_value = stamp * 1000
                status = (
                    "ready"
                    if state == d.ON and total
                    else "held"
                    if state == d.OFF
                    else "unknown"
                )
                amount = total if status == "ready" else None
                data = seller.issue(seq, stamp, amount, status, now=stamp)
                listener.ingest(data)
                _, wakes = listener.step(stamp * 1000)
                result.extend(row[2] for row in wakes)
        return result

    def test_same_labels_same_result_and_expired_observation(self):
        for seq in product(
            (SOLD, OFF_WITH_PRICE, AVAILABLE, MIXED, d.ABSENT), repeat=3
        ):
            n = sum(a[0] == d.OFF and b == AVAILABLE for a, b in pairwise(seq))
            for fmt in ("html", "json"):
                self.assertEqual(self.run_gate(fmt, seq, 2999), ["return"] * n)
        for fmt in ("html", "json"):
            self.assertEqual(self.run_gate(fmt, [OFF_WITH_PRICE, AVAILABLE], 3000), [])


class CandidateFeedTests(unittest.TestCase):
    def test_independent_previous_and_current_snapshot(self):
        from tools import offerwatch_renew_stockbell_feed as daily

        def packet(rev, item):
            rows = [
                "store,market,key,revision,observed_ms",
                f"shop,kr,Q,{rev},{rev * 86400000}",
                "id,availability,price",
                "fixed,in_stock,100 KRW",
            ]
            if item != d.ABSENT:
                state, price = item
                status = {d.ON: "in_stock", d.OFF: "out_of_stock", d.MAYBE: "unknown"}[
                    state
                ]
                rows.append(f"sku,{status}," + (f"{price} KRW" if price else ""))
            return "\n".join(rows).encode()

        options = (
            AVAILABLE,
            (d.ON, 88),
            (d.ON, 0),
            OFF_WITH_PRICE,
            SOLD,
            MIXED,
            (d.MAYBE, 90),
            d.ABSENT,
        )
        for a, b in product(options, repeat=2):
            report = daily.compare(packet(1, a), packet(2, b), now=2 * 86400000)
            g = replay([a, b])
            counts = g["events"]
            self.assertEqual(report["use"], "recheck-only")
            self.assertEqual(len(report["candidates"]), counts["returns"])
            self.assertEqual(
                len(report["missedByPriceDrop"]),
                counts["returns"] - counts["lowerThanOff"],
            )
