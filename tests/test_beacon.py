"""Feed an actual Swift cart receipt to the local Beacon host. No site or network."""

import unittest
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy

from optional import swift_check as audit
from tools.beacon import MODES, Receipt, parse
from tools.swift_display import Gate

PRODUCT = b'{"product":1}'
BOTH = b'{"product":1,"shipping":0}'
TEXT = "<p>상품 변경 1회 · 배송 변경 0회</p>".encode()
BASELINE = {"push": None, "html": None, "product": PRODUCT, "text": TEXT, "both": BOTH}


class Representation(unittest.TestCase):
    def test_fields_and_limits(self):
        self.assertEqual(parse("product", PRODUCT), {"product": 1})
        self.assertEqual(parse("both", BOTH), parse("text", TEXT))
        top = 2**63 - 1
        self.assertEqual(
            parse("text", f"<p>상품 변경 0회 · 배송 변경 {top}회</p>".encode()),
            {"product": 0, "shipping": top},
        )
        self.assertEqual(
            parse("both", b'{"shipping":0,"product":1}'),
            {"product": 1, "shipping": 0},
        )

    def test_no_other_views_fields_types_or_markup(self):
        for mode, raw in (
            ("other", BOTH),
            ("html", TEXT),
            ("push", PRODUCT),
            ("both", PRODUCT),
            ("product", BOTH),
            ("product", b'{"product":0,"product":1}'),
            ("product", b'{"product":true}'),
            ("product", b'{"product":1.0}'),
            ("product", b'{"product":-1}'),
            ("product", b'{"product":9223372036854775808}'),
            ("both", b'{"product":1,"shipping":0,"price":0}'),
            ("both", b'{"product":1,"shipping":false}'),
            ("both", b'{"product":1,"shipping":0,"shipping":0}'),
            ("both", BOTH + b" " * 128),
            ("both", BOTH.decode()),
            ("both", None),
            ("text", TEXT + b"\n"),
            ("text", b"<p>" + TEXT + b"</p>"),
            ("text", TEXT.replace(b"1", b"9223372036854775808")),
            ("text", TEXT.replace(b"1", "１".encode())),
            ("text", b"\xff"),
        ):
            with self.subTest(mode=mode, raw=raw), self.assertRaises(ValueError):
                parse(mode, raw)


class Display(unittest.TestCase):
    def setUp(self):
        row = audit.record("r900")
        self.result = row["lanes"]["batch"]["checks"][-1]
        self.policy = audit.lab.wire.grant(row["epoch"], "save")
        self.sent, self.closed = [], []

    def fresh(self, mode="both"):
        self.wall = self.result["at"]
        gate = Gate(self.policy, clock=lambda: self.wall, mono=lambda: 0)
        return Receipt(self.policy, mode, gate=gate)

    def start(self, mode="both"):
        receipt = self.fresh(mode)
        receipt.start(BASELINE[mode])
        self.wall = self.result["checked"] + 1
        return receipt

    def send(self, payload):
        self.sent.append(payload)
        return 17

    def show(self, receipt, result=None):
        return receipt.show(
            self.result if result is None else result, self.send, self.closed.append
        )

    def test_valid_baseline_only_once_with_matching_view(self):
        with self.assertRaises(ValueError):
            self.fresh("unknown")
        for mode in MODES:
            with self.subTest(mode=mode):
                invalid = self.fresh(mode)
                with self.assertRaises(ValueError):
                    invalid.start(PRODUCT if mode in ("push", "html") else None)
                self.assertFalse(self.show(invalid))
                with self.assertRaises(ValueError):
                    invalid.check(self.result, BASELINE[mode])
                valid = self.start(mode)
                with self.assertRaises(ValueError):
                    valid.start(BASELINE[mode])
                if mode == "push":
                    with self.assertRaises(ValueError):
                        valid.check(self.result, BOTH)
        self.assertFalse(self.sent)

    def test_all_modes_allow_one_verified_cart(self):
        for mode in MODES:
            with self.subTest(mode=mode):
                receipt = self.start(mode)
                if mode != "push":
                    sample = self.result["page"] if mode == "html" else BASELINE[mode]
                    self.assertTrue(receipt.check(self.result, sample))
                self.assertTrue(self.show(receipt))
                self.assertFalse(self.show(receipt))
                self.assertEqual(self.sent[-1]["total"], 100000)
                self.assertEqual(self.sent[-1]["basis"], "cart_response")
                self.assertNotIn("shipping", self.sent[-1])
        self.assertEqual(len(self.sent), len(MODES))

    def test_requires_most_recently_checked_object_except_for_push(self):
        for mode in ("html", "product", "both", "text"):
            with self.subTest(mode=mode):
                receipt = self.start(mode)
                self.assertFalse(self.show(receipt))
                sample = self.result["page"] if mode == "html" else BASELINE[mode]
                self.assertTrue(receipt.check(self.result, sample))
                other = deepcopy(self.result)
                self.assertFalse(self.show(receipt, other))
                self.assertTrue(receipt.check(other, sample))
                self.assertFalse(self.show(receipt))
                self.assertTrue(self.show(receipt, other))

    def test_html_requires_strict_payload_and_proof(self):
        page = self.result["page"]
        for result, sample in (
            (self.result, page | {"sale": 1}),
            (self.result, page | {"unit": 97500.0}),
            (self.result, page | {"extra": True}),
            (self.result, page | {"check_at": 0}),
            (self.result, BOTH),
            ({}, page),
            (self.result | {"proof": None}, page),
            (self.result | {"proof": {}}, page),
        ):
            receipt = self.start("html")
            self.assertFalse(receipt.check(result, sample))
            self.assertEqual(receipt.reason, "price")
            self.assertFalse(receipt.check(self.result, page))
            self.assertFalse(self.show(receipt))
        self.assertFalse(self.sent)

    def test_failure_is_sticky_before_and_after_display(self):
        for mode, sample, reason in (
            ("product", b'{"product":2}', "revision"),
            ("product", b'{"product":0}', "revision"),
            ("both", b'{"product":1,"shipping":1}', "revision"),
            ("text", TEXT.replace(b"0", b"1"), "revision"),
            ("html", self.result["page"] | {"unit": 97501}, "price"),
            ("html", self.result["page"] | {"sale": False}, "price"),
            ("html", None, "unavailable"),
            ("both", b'{"product":1,"shipping":0,"shipping":0}', "unavailable"),
            ("text", b"\xff", "unavailable"),
            ("product", None, "unavailable"),
        ):
            for visible in (False, True):
                with self.subTest(mode=mode, sample=sample, visible=visible):
                    self.sent.clear()
                    self.closed.clear()
                    receipt = self.start(mode)
                    good = self.result["page"] if mode == "html" else BASELINE[mode]
                    if visible:
                        self.assertTrue(receipt.check(self.result, good))
                        self.assertTrue(self.show(receipt))
                    self.assertFalse(receipt.check(self.result, sample))
                    self.assertFalse(receipt.check(self.result, good))
                    receipt.cancel("superseded")
                    self.assertEqual(receipt.reason, reason)
                    self.assertFalse(self.show(receipt))
                    self.assertEqual(len(self.sent), int(visible))
                    self.assertEqual(self.closed, [17] if visible else [])

    def test_unchanged_counters_cannot_authorize_tampered_or_expired_cart(self):
        for mutate in (
            lambda r: r["alerts"][0].update(total=1),
            lambda r: r["proof"].update(product=12),
            lambda r: r["proof"].update(sku="OTHER"),
            lambda r: r["page"].update(unit=1),
            lambda r: r.update(values=[97500, 0, 0, 97500]),
            lambda r: r.update(subcodes=[200, 400]),
            lambda r: r.pop("private"),
        ):
            receipt = self.start()
            bad = deepcopy(self.result)
            mutate(bad)
            self.assertTrue(receipt.check(bad, BOTH))
            self.assertFalse(self.show(receipt, bad))
            bad.update(deepcopy(self.result))
            self.assertFalse(self.show(receipt, bad))
        receipt = self.start()
        self.assertTrue(receipt.check(self.result, BOTH))
        self.wall = self.result["alerts"][0]["hide_by"] - 2999
        self.assertFalse(self.show(receipt))
        self.assertFalse(self.sent)

    def test_concurrent_show_and_takedown_are_each_one_shot(self):
        receipt = self.start()
        self.assertTrue(receipt.check(self.result, BOTH))
        with ThreadPoolExecutor(4) as pool:
            self.assertEqual(sum(pool.map(self.show, [receipt] * 12)), 1)
            list(pool.map(receipt.cancel, ["revoked"] * 12))
        self.assertEqual(len(self.sent), 1)
        self.assertEqual(self.closed, [17])
        self.assertFalse(self.show(receipt))
