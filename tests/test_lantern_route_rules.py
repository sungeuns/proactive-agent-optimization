"""Compare route selection and budget crossings to a literal postcode scan."""

import random
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

from tools import lantern_route as router


def zone(zid, order, fee, *rules):
    return {
        "id": zid,
        "order": order,
        "patterns": sorted(set(rules)),
        "fee": fee,
        "method": f"flat_rate:{zid}",
    }


def state(*zones, unit=95000):
    return {
        "series": "Example",
        "id": 10,
        "sku": "LOC01",
        "unit": unit,
        "zones": sorted(zones, key=lambda z: (z["order"], z["id"])),
    }


def applies(code, rule):
    if rule.endswith("*"):
        return code.startswith(rule[:-1])
    if "..." in rule:
        start, end = rule.split("...")
        return start <= code <= end
    return code == rule


def match(snapshot, code):
    for z in snapshot["zones"]:
        if not z["patterns"] or any(applies(code, r) for r in z["patterns"]):
            return z["id"], snapshot["unit"] + z["fee"]
    raise AssertionError("missing fallback")


def scan(old, new, codes):
    runs, needed = [], {}
    for n in codes:
        text = f"{n:05d}"
        current, amount = match(new, text)
        if runs and runs[-1][2] == current:
            runs[-1][1] = n
        else:
            runs.append([n, n, current])
        if old is not None and amount < match(old, text)[1]:
            needed.setdefault(current, text)
    return runs, needed


def generated(rng):
    # Add probes around the original random endpoints, before formatting patterns.
    probes = {0, 99999}
    zones = [zone(1, rng.randrange(6), rng.randrange(10))]
    for zid in range(2, rng.randrange(3, 13) + 1):
        rules = []
        for _ in range(rng.randint(1, 4)):
            first = end = rng.randrange(100000)
            kind = rng.randrange(3)
            if kind == 0:
                rules.append(f"{first:05d}")
            elif kind == 1:
                digits = rng.randint(1, 4)
                scale = 10**digits
                first -= first % scale
                end = first + scale - 1
                rules.append(f"{first:05d}"[:-digits] + "*")
            else:
                end = min(99999, first + rng.randrange(5000))
                rules.append(f"{first:05d}...{end:05d}")
            for bound in (first, end):
                probes.update((max(0, bound - 1), bound, min(99999, bound + 1)))
        zones.append(zone(zid, rng.randrange(6), rng.randrange(10), *rules))
    return state(*zones, unit=rng.randrange(94998, 95003)), probes


class RouteRules(unittest.TestCase):
    def test_full_postcode_space_with_relocation_and_shadowing(self):
        main = zone(1, 30, 7000)
        prefix = zone(2, 20, 9000, "63*", "0*", "9999*")
        span = zone(3, 10, 8000, "63120...63125", "00001...00005", "99998...99999")
        stages = [
            state(main, prefix, span, zone(4, 5, 5000, "63122", "00000", "99999")),
            state(main, prefix, span, zone(4, 5, 5000, "04524", "00000", "99999")),
            state(main, prefix, span, zone(4, 10, 5000, "63122", "04524")),
            state(zone(1, 0, 3000), prefix, span, zone(4, 10, 5000, "63122")),
        ]
        old = None
        for snapshot in stages:
            runs, targets = scan(old, snapshot, range(100000))
            self.assertEqual(router.partition(snapshot), runs)
            self.assertEqual(
                list(router.targets(old, snapshot).items()), list(targets.items())
            )
            old = snapshot

    def test_seeded_overlaps_and_order_ties(self):
        rng = random.Random(13171)
        old, left = generated(rng)
        for trial in range(90):
            new, right = generated(rng)
            codes = sorted(left | right | {rng.randrange(100000) for _ in range(8)})
            runs, needed = scan(old, new, codes)
            with self.subTest(trial=trial):
                self.assertEqual(router.partition(new), runs)
                self.assertEqual(
                    list(router.targets(old, new).items()), list(needed.items())
                )
            old, left = new, right

    def test_first_falling_fragment_can_be_inside_a_longer_run(self):
        old = state(
            zone(9, 0, 4000, "00000...01000"),
            zone(6, 2, 6000, "01001", "20000"),
            zone(8, 3, 7000),
        )
        new = state(zone(4, 0, 5000))
        self.assertEqual(router.partition(new), [[0, 99999, 4]])
        self.assertEqual(router.targets(old, new), {4: "01001"})

    def test_nominal_price_reduction_that_loses_free_shipping(self):
        main = zone(1, 5, 3000)
        free = zone(2, 0, 0, "63*") | {"method": "free_shipping:2"}
        paid = zone(2, 0, 3000, "63*") | {"method": "flat_rate:3"}
        first = state(main, free, unit=95000)
        second = state(main, paid, unit=94999)
        self.assertEqual(router.targets(first, second), {1: "00000"})
        self.assertEqual(router.targets(second, first), {2: "63000"})

    def test_equal_money_changing_qualification_does_not_trigger(self):
        old = state(zone(1, 1, 8000), zone(2, 0, 8000, "63122"))
        moved = state(zone(1, 1, 8000), zone(2, 0, 8000, "04524"))
        self.assertNotEqual(router.partition(old), router.partition(moved))
        self.assertEqual(router.targets(old, moved), {})
        same = state(zone(1, 1, 7000), zone(2, 0, 7000, "04524"), unit=96000)
        self.assertEqual(router.targets(moved, same), {})

    def test_reject_ambiguous_and_impossible_policies(self):
        default = zone(1, 1, 3000)
        other = zone(2, 1, 4000, "04524")
        for zones in [
            [],
            [other],
            [default, zone(2, 2, 0)],
            [other, default],
            [default, other | {"id": 1}],
            [default, other | {"order": True}],
            [default, other | {"fee": True}],
            [default, other | {"fee": -1}],
            [default, other | {"method": "free_shipping:2"}],
            [default, other | {"fee": 0, "method": "free_shipping:1"}],
            [default, other | {"method": "flat_rate:02"}],
            [default, other | {"patterns": ["04111", "04111"]}],
            [default, other | {"patterns": ["63122", "04524"]}],
            [default, other | {"patterns": [f"{i:05d}" for i in range(33)]}],
            [default, *[zone(i, i, 0, "00*") for i in range(2, 14)]],
        ]:
            with self.subTest(zones=zones), self.assertRaises(ValueError):
                router.partition(state() | {"zones": zones})

    def test_reject_non_postal_inputs_and_missing_zeroes(self):
        for code in [
            "",
            4524,
            "4524",
            "000000",
            " 00000",
            "00000\n",
            "０４５２４",
            "*",
            "12**",
            "01.02",
            "12345*",
            "1...23",
            "10000...00001",
            "04524....12345",
            "00000...00001...00002",
        ]:
            with self.subTest(code=code), self.assertRaises(ValueError):
                router.bounds(code)
        for code in ("01*", "12345...99999", 4524, "4524"):
            with self.assertRaises(ValueError):
                router.postcode(code)


def receipt(zid, code, fee):
    money = {"currency_code": "KRW", "currency_minor_unit": 0}
    rate = money | {
        "method_id": "flat_rate",
        "rate_id": f"flat_rate:{zid}",
        "price": str(fee),
        "taxes": "0",
        "selected": True,
    }
    cart = {
        "id": 10,
        "sku": "LOC01",
        "unit": "95000",
        "quantity": 1,
        "address_matches": True,
        "errors": [],
        "has_calculated_shipping": True,
        "needs_shipping": True,
        "packages": [{"id": 0, "rates": [rate]}],
        "totals": money
        | {
            "total_tax": "0",
            "total_fees": "0",
            "total_shipping": str(fee),
            "total_price": str(95000 + fee),
        },
    }
    return {"zone": zid, "sample": code, "at": 1020, "end": 1040, "cart": cart}


def packet(seq, snapshot, *proofs):
    return {
        "profile": router.PROFILE,
        "seq": seq,
        "at": 1000,
        "expires": 3000,
        "state": snapshot,
        "receipts": list(proofs),
    }


class RouteDevice(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.db = root / "local.db"
        self.enterContext(patch.object(router, "now", return_value=1100))
        router.register(self.db, "demo", "Example", 10, "LOC01")
        self.members = [
            {"slot": "alpha", "code": "04524", "cap": 100000},
            {"slot": "beta", "code": "63122", "cap": 100000},
            {"slot": "gamma", "code": "04524", "cap": 102000},
        ]
        router.add(self.db, "demo", self.members)
        self.first = state(zone(1, 20, 7000), zone(2, 0, 5000, "63122"))
        self.second = state(zone(1, 20, 7000), zone(2, 0, 5000, "04524"))
        self.msg = packet(2, self.second, receipt(2, "04524", 5000))
        self.assertEqual(self.consume(packet(1, self.first))["ready"], [])

    def consume(self, msg):
        return router.receive(self.db, "demo", msg)

    def test_destination_history_survives_seller_rule_move(self):
        self.assertEqual(
            [r["slot"] for r in self.consume(self.msg)["ready"]], ["alpha"]
        )
        self.assertEqual(
            self.consume(self.msg), {"seq": 2, "duplicate": True, "ready": []}
        )
        reverse = packet(3, self.first, receipt(2, "63122", 5000))
        self.assertEqual([r["slot"] for r in self.consume(reverse)["ready"]], ["beta"])

    def test_withdrawal_suppresses_one_slot_and_leaves_the_rest(self):
        router.withdraw(self.db, "demo", "alpha")
        self.assertEqual(self.consume(self.msg)["ready"], [])
        reverse = packet(3, self.first, receipt(2, "63122", 5000))
        self.assertEqual([r["slot"] for r in self.consume(reverse)["ready"]], ["beta"])

    def test_join_during_stream_establishes_an_independent_baseline(self):
        router.add(self.db, "demo", [self.members[0] | {"slot": "late"}])
        self.assertEqual(
            [r["slot"] for r in self.consume(self.msg)["ready"]], ["alpha"]
        )
        router.withdraw(self.db, "demo", "alpha")
        router.add(self.db, "demo", [self.members[0] | {"code": "63122"}])
        reverse = packet(3, self.first, receipt(2, "63122", 5000))
        self.assertEqual([r["slot"] for r in self.consume(reverse)["ready"]], ["beta"])
        self.assertEqual(
            [r["slot"] for r in self.consume(self.msg | {"seq": 4})["ready"]], ["late"]
        )
        self.assertEqual(
            [r["slot"] for r in self.consume(reverse | {"seq": 5})["ready"]],
            ["alpha", "beta"],
        )

    def test_same_fee_wrong_instance_and_swapped_receipts_are_held(self):
        current = state(zone(1, 20, 4000), zone(2, 0, 4000, "04524"))
        first = receipt(1, "00000", 4000)
        second = receipt(2, "04524", 4000)
        wrong = receipt(1, "04524", 4000) | {"zone": 2}
        for invalid in ((second, first), (first, wrong), (first, first), (second,)):
            with self.assertRaises(ValueError):
                self.consume(packet(2, current, *invalid))
        accepted = self.consume(packet(2, current, first, second))
        self.assertEqual([r["slot"] for r in accepted["ready"]], ["alpha"])

    def test_damaged_packets_never_advance_the_device(self):
        for path, value in [
            ("seq", 3),
            ("seq", True),
            ("profile", "other"),
            ("state.series", "Other"),
            ("state.id", 11),
            ("state.sku", "OTHER"),
            ("state.zones.0.fee", 4999),
            ("receipts", []),
            ("receipts.0.zone", 1),
            ("receipts.0.sample", "63122"),
            ("receipts.0.cart.packages.0.rates.0.rate_id", "flat_rate:7"),
            ("receipts.0.cart.packages.0.rates.0.selected", False),
            ("receipts.0.cart.packages.0.rates", []),
            ("receipts.0.cart.address_matches", False),
            ("receipts.0.cart.totals.total_price", "99999"),
            ("receipts.0.cart.errors", ["stock"]),
            ("receipts.0.at", 999),
            ("receipts.0.end", 1101),
            ("expires", 1100),
            ("expires", 3021),
            ("at", 1101),
            ("unexpected", True),
        ]:
            row = deepcopy(self.msg)
            target = row
            keys = path.split(".")
            for key in keys[:-1]:
                target = target[int(key) if key.isdigit() else key]
            target[keys[-1]] = value
            with self.subTest(path=path), self.assertRaises(ValueError):
                self.consume(row)
        self.assertEqual(len(self.consume(self.msg)["ready"]), 1)
        with self.assertRaises(ValueError):
            self.consume(self.msg | {"expires": 2999})

    def test_reject_stale_quote_after_processing(self):
        with (
            patch.object(router, "now", side_effect=[1100, 3000]),
            self.assertRaises(ValueError),
        ):
            self.consume(self.msg)
        self.assertEqual(len(self.consume(self.msg)["ready"]), 1)
