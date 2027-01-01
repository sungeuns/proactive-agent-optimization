"""Reconstruct both Switch trials from the sealed trace without replay helpers."""

import json
import unittest
from collections import Counter
from hashlib import sha256
from pathlib import Path

from optional.switch import PIN

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "results/measured/switch.json"
PLAN = ROOT / "research/switch-plan.ko.md"
# Class member before and after, starting fee, target delay in milliseconds.
CASES = {
    "valid": (38, 38, 0, 800),
    "blocked": (37, 37, 0, 800),
    "other": (37, 39, 0, 800),
    "move": (37, 38, 0, 800),
    "rate": (38, 38, 301, 800),
    "lateMove": (37, 38, 0, 3500),
    "lateRate": (38, 38, 301, 3500),
    "edge": (37, 38, 0, 4900),
}
FORMATS = {
    "now": "price",
    "mid": "price",
    "last": "price",
    "once": "html",
    "html": "html",
    "json": "json",
    "recover": "json",
}
DELAY = {"now": 0, "mid": 3000, "last": 5300}
CUTS = (1, 200, 500, 1000)


def unique(pairs):
    value = dict(pairs)
    if len(value) != len(pairs):
        raise ValueError("duplicate trace key")
    return value


def snapshot(member, special):
    return {
        "items": [
            [f"X{i:02}", str(9700 + i), "11000", i == member] for i in range(100)
        ],
        "zones": {"63122": [301, special, 20000], "default": [301, 301, 20000]},
    }


def expected_cart(view):
    sku, value, _, member = view["items"][38]
    ordinary, special, threshold = view["zones"]["63122"]
    shipping = 0 if int(value) >= threshold else special if member else ordinary
    return [sku, value, str(int(value) + shipping), str(shipping)]


def eligible(cart):
    sku, unit, total, fee = cart
    return (
        sku == "X38"
        and 0 < int(unit) <= 9800
        and 0 <= int(fee) <= 301
        and int(unit) + int(fee) == int(total) <= 10000
    )


def opportunity(c):
    # An active change counts even if the second publication is late or absent.
    return eligible(c["before"]) or (
        c["fresh"]["changed"] < c["end"] and eligible(c["fresh"]["final"])
    )


def documents(view, step, at, end):
    scope = ["shop", "KR", "KRW", "winter"]
    items = [[sku, p, int(flag)] for sku, p, _, flag in view["items"] if p is not None]
    rates = [[code, *view["zones"][code]] for code in ("63122", "default")]
    body = ["switch-1", scope, step, at, end, items, rates]
    docs = {"json": json.dumps(body, separators=(",", ":"))}
    header = f"switch-1 shop KR KRW winter revision {step} from {at} until {end}"
    for fmt in ("price", "html"):
        full = fmt == "html"
        lines = [header, "SKU Price Class" if full else "SKU Price"]
        lines.extend(" ".join(map(str, row if full else row[:2])) for row in items)
        if full:
            lines.append("Postcode Standard Class1 FreeFrom")
            lines.extend(" ".join(map(str, row)) for row in rates)
        docs[fmt] = "<pre>" + "<br>".join(lines) + "</pre>"
    return docs


class ScreenChecks:
    def verify_frames(self, c, r):
        screen, n = r["screen"], r["notice"]
        gap = screen["maxGap"]
        ttl = c["end"] - c["at"]
        self.assertTrue(0 <= screen["first"] <= gap)
        self.assertTrue(ttl + 120 <= screen["last"] <= gap * screen["frames"])
        self.assertTrue(ttl - 60 <= screen["cleared"] < ttl)
        self.assertEqual((screen["remaining"], screen["late"]), (0, 0))
        if n is None:
            self.assertEqual((screen["writes"], screen["runs"]), ([], []))
            return
        if not screen["writes"]:
            self.assertEqual(screen["runs"], [])
            self.assertLessEqual(c["end"] - n["reported"], 60 + gap)
            return
        [(sku, amount, written)] = screen["writes"]
        cart = c["carts"][r["key"]][2]
        self.assertEqual((sku, amount), (cart[0], f"{int(cart[2]):,}원"))
        self.assertTrue(n["reported"] <= c["at"] + written < c["end"])
        if not screen["runs"]:
            self.assertLessEqual(screen["cleared"] - written, gap + 1)
            return
        [(item, text, first, last, count)] = screen["runs"]
        self.assertEqual((item, text), (sku, amount))
        self.assertTrue(written <= first <= last <= screen["cleared"])
        self.assertTrue(1 <= count <= screen["frames"])
        self.assertLessEqual(first - written, gap + 1)
        self.assertLessEqual(screen["cleared"] - last, gap + 1)
        self.assertLessEqual(last - first, (count - 1) * gap)


class Switch(ScreenChecks, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        raw = DATA.read_bytes()
        if sha256(raw).hexdigest() != PIN:
            raise ValueError("unexpected Switch trace")
        cls.data = json.loads(raw, object_pairs_hook=unique)
        cls.cases = [
            case for shop in cls.data["stores"] for case in shop["cases"].values()
        ]

    def test_setup_reverse_order_and_independent_final_carts(self):
        self.assertEqual(self.data["plan"], sha256(PLAN.read_bytes()).hexdigest())
        a, b = self.data["stores"]
        self.assertEqual(a["browser"], b["browser"])
        self.assertEqual(a["versions"], b["versions"])
        previous = 0
        for reverse, shop in enumerate((a, b)):
            self.assertIs(shop["reverse"], bool(reverse))
            self.assertEqual(shop["orders"], 0)
            direction = -1 if reverse else 1
            self.assertEqual(list(shop["cases"]), list(CASES)[::direction])
            for name, c in shop["cases"].items():
                self.assertEqual(
                    [s["key"] for s in c["screens"]], list(FORMATS)[::direction]
                )
                old, new, cost, delay = CASES[name]
                f, at, end = c["fresh"], c["at"], c["end"]
                self.assertEqual(end, (c["registered"] // 1000 + 10) * 1000)
                self.assertEqual(end - at, 6000)
                self.assertTrue(
                    previous < c["registered"] < c["start"] < c["ready"] < at - 400
                )
                self.assertTrue(
                    at + delay
                    <= f["change"]
                    <= f["changed"]
                    <= f["readAt"]
                    < f["acquired"]
                )
                self.assertEqual(c["initial"], snapshot(old, cost))
                final = snapshot(new, 0)
                if f["acquired"] >= end:
                    self.assertEqual(name, "edge")
                    self.assertLess(f["changed"], end)
                    # The sale expired during the read. One command returned
                    # an inactive item, the other failed to confirm a view.
                    expired = snapshot(new, 0)
                    expired["items"][38][1:3] = [None, None]
                    self.assertEqual(f["snapshot"], None if reverse else expired)
                    # The independently timed guest check still saw the sale.
                    began, finished, actual = c["carts"]["last"]
                    self.assertTrue(f["changed"] <= began < finished < end)
                    self.assertEqual(actual, f["final"])
                else:
                    self.assertEqual(f["snapshot"], final)
                for view, cart in ((c["initial"], c["before"]), (final, f["final"])):
                    self.assertTrue(all(type(r[-1]) is bool for r in view["items"]))
                    self.assertEqual(cart, expected_cart(view))
                self.assertEqual(c["after"], 11000)
                previous = end

    def test_paired_publications_and_suppression(self):
        for c in self.cases:
            first, second = c["publications"]
            end, f = c["end"], c["fresh"]
            self.assertTrue(c["at"] <= first["entered"] <= first["sent"] < f["change"])
            self.assertTrue(f["acquired"] <= second["entered"] <= second["sent"])
            self.assertEqual(first["step"], 1)
            self.assertEqual(first["docs"], documents(c["initial"], 1, c["start"], end))
            if f["snapshot"] == c["initial"] or second["entered"] >= end:
                self.assertEqual((second["step"], second["docs"]), (None, None))
            else:
                self.assertEqual(second["step"], 2)
                self.assertEqual(
                    second["docs"], documents(f["snapshot"], 2, f["readAt"], end)
                )

    def test_receivers_reconnect_checkpoint_and_one_guest_check(self):
        for c in self.cases:
            carts = c["carts"]
            self.assertCountEqual(carts, [r["key"] for r in c["screens"] if r["check"]])
            for r in c["screens"]:
                with self.subTest(at=c["at"], path=r["key"]):
                    self.verify_receiver(c, r)

    def verify_receiver(self, c, r):
        key, at, end = r["key"], c["at"], c["end"]
        self.assertEqual(r["format"], FORMATS[key])
        self.assertIs(r["replayed"], True)
        connections = r["connections"]
        reconnect = key == "recover" and not eligible(c["before"])
        self.assertEqual(len(connections), 1 + int(reconnect))
        self.assertTrue(c["ready"] <= connections[0] <= c["publications"][0]["entered"])
        ids = [i for i, t in r["received"]]
        self.assertEqual(ids[0], 1)
        if reconnect:
            self.assertTrue(at + 4450 <= connections[1] <= r["received"][1][1])
            correction = c["publications"][1]
            if correction["step"] and correction["sent"] < connections[1]:
                self.assertEqual(ids[1], 2)
            if correction["entered"] > r["received"][1][1]:
                self.assertEqual(ids[1], 1)
        updates = key in ("recover", "json", "html") and not eligible(c["before"])
        wanted = [1, 2] if updates and c["publications"][1]["step"] else [1]
        # Restoring a connection may yield the identical first edition once.
        self.assertIn(ids, [wanted, [1, *wanted]] if reconnect else [wanted])
        self.assertEqual([i for i, _, _ in r["writes"]], wanted)
        seen = {}
        previous = connections[0]
        for i, now in r["received"]:
            self.assertTrue(
                previous <= now and c["publications"][i - 1]["entered"] <= now
            )
            seen.setdefault(i, now)
            previous = now
        check = r["check"]
        for step, spent, saved in r["writes"]:
            self.assertTrue(max(seen[step], at + DELAY.get(key, 0)) <= saved)
            if step == 1 and len(ids) > 1:
                self.assertLessEqual(saved, r["received"][1][1])
            projected = expected_cart(
                c["initial"] if step == 1 else c["fresh"]["snapshot"]
            )
            can_spend = key in DELAY or eligible(projected)
            self.assertFalse(spent and not can_spend)
            if saved < end - 50:
                self.assertIs(spent, can_spend)
                if spent:
                    self.assertIsNotNone(check)
        if check is None:
            self.assertIsNone(r["notice"])
            return
        step, spent, saved = r["writes"][-1]
        self.assertIs(spent, True)
        self.assertEqual(
            (check["step"], check["item"], check["postcode"]), (step, "X38", "63122")
        )
        start, stop, cart = c["carts"][key]
        self.assertTrue(saved <= check["asked"] <= start < stop <= check["returned"])
        self.assertLess(check["asked"], end)
        f = c["fresh"]
        # A quote spanning an edit may legitimately use either regime.
        if stop < f["change"]:
            self.assertEqual(cart, c["before"])
        elif start > f["changed"]:
            self.assertEqual(cart, f["final"])
        else:
            self.assertIn(cart, (c["before"], f["final"]))
        notice = r["notice"]
        if not eligible(cart) or check["returned"] >= end:
            self.assertIsNone(notice)
        elif check["returned"] < end - 60:
            self.assertIsNotNone(notice)
        if notice is not None:
            self.assertTrue(opportunity(c))
            self.assertTrue(check["returned"] <= notice["reported"] < end)
            sku, p, total, fee = cart
            self.assertEqual(
                notice,
                {
                    "reported": notice["reported"],
                    "item": sku,
                    "price": p,
                    "total": total,
                    "shipping": fee,
                    "localId": "local-one",
                    "step": step,
                    "before": end,
                },
            )

    def test_frames_match_real_cart_once_and_clear_before_deadline(self):
        for c in self.cases:
            for r in c["screens"]:
                with self.subTest(at=c["at"], path=r["key"]):
                    self.verify_frames(c, r)

    def test_all_eligible_events_remain_in_each_denominator(self):
        observed = {}
        eligible_cases = {c["at"] for c in self.cases if opportunity(c)}
        self.assertEqual(len(eligible_cases), 12)
        self.assertEqual(sum(c["fresh"]["acquired"] >= c["end"] for c in self.cases), 2)
        for key in FORMATS:
            counts = Counter()
            opportunities = set()
            checked = set()
            for c in self.cases:
                (r,) = (s for s in c["screens"] if s["key"] == key)
                if r["check"]:
                    checked.add(c["at"])
                # Use the configuration when available, even for watchers
                # that spent their cart before the merchant made an edit.
                fresh = c["fresh"]
                final = (
                    expected_cart(fresh["snapshot"])
                    if fresh["acquired"] < c["end"]
                    else c["carts"]["last"][2]
                )
                if eligible(expected_cart(c["initial"])) or (
                    eligible(final) and fresh["changed"] < c["end"]
                ):
                    opportunities.add(c["at"])
                for _, _, first, last, _ in r["screen"]["runs"]:
                    self.assertIn(c["at"], eligible_cases & checked)
                    self.assertTrue(0 <= first <= last < c["end"] - c["at"])
                    for cut in CUTS:
                        counts[cut] += last - first >= cut
            self.assertEqual(opportunities, eligible_cases)
            self.assertTrue(
                len(eligible_cases & checked)
                >= counts[1]
                >= counts[200]
                >= counts[500]
                >= counts[1000]
            )
            if key in DELAY:
                self.assertEqual(len(checked), len(self.cases))
            if key == "once":
                self.assertEqual(
                    checked, {c["at"] for c in self.cases if eligible(c["before"])}
                )
            observed[key] = (len(checked), *(counts[n] for n in CUTS))
        self.assertEqual(
            observed,
            {
                "now": (16, 2, 2, 2, 2),
                "mid": (16, 6, 6, 6, 6),
                "last": (16, 12, 12, 0, 0),
                "once": (2, 2, 2, 2, 2),
                "html": (10, 10, 10, 10, 7),
                "json": (10, 10, 10, 10, 6),
                "recover": (10, 10, 10, 10, 7),
            },
        )
