"""Public input, offline UI parity, durable private agent and measured outcome checks."""

import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from optional import catch_renew_firstdesk_agent as audit
from tools import offerwatch_renew_firstdesk_cli as cli

desk, source = cli.desk, cli.source
T, UNTIL = 1900000000, 1900000120
SITE = "https://shop.example"


def encode(data):
    return json.dumps(data).encode()


class Source(unittest.TestCase):
    def setUp(self):
        self.rows = cli.demo()[0]
        self.good = self.rows[0]

    def test_input(self):
        for raw in (
            b"",
            b"{}",
            b"[NaN]",
            b"[1,]",
            b'[{"id":1,"id":2}]',
            b"[{}]" + b" " * desk.MAX,
            b"[" + b"1," * 1000 + b"1]",
        ):
            with self.assertRaises(ValueError):
                desk.native(raw)
        self.assertEqual(desk.native(b"\xef\xbb\xbf" + encode(self.rows)), self.rows)

    def test_identity(self):
        row = self.good
        for sibling in (
            row,
            row | {"id": 9999},
            row | {"sku": "new"},
            {"id": row["id"]},
            {"sku": row["sku"]},
        ):
            clean = desk.reduce_items(self.rows + [sibling])
            self.assertNotIn(row["sku"], clean)
            self.assertIn("ITEM-1", clean)

    def test_unsupported(self):
        r = self.good
        for change in (
            {"id": True},
            {"sku": "space here"},
            {"type": "variable"},
            {"is_on_backorder": True},
            {"is_in_stock": 1},
            {"is_password_protected": True},
            {"has_options": True},
            {"is_purchasable": False},
            *(
                {"prices": r["prices"] | delta}
                for delta in (
                    {"price": "0"},
                    {"price": "091"},
                    {"price": 1},
                    {"currency_code": "USD"},
                    {"currency_minor_unit": False},
                )
            ),
        ):
            self.assertFalse(desk.reduce_items([r | change]), change)
        self.assertEqual(
            desk.reduce_items([r | {"is_in_stock": False}])[r["sku"]], (r["id"], None)
        )

    def test_origin(self):
        self.assertEqual(source.origin(SITE + "/"), "shop.example")
        for name in (
            "http://shop.example",
            "https://localhost",
            "https://127.0.0.1",
            "https://user@shop.example",
            SITE + "?x=1",
            SITE + "#frag",
            SITE + ":8080",
            SITE + "/store",
            SITE + "/\n",
        ):
            with self.assertRaises(ValueError):
                source.origin(name)
        for ids in ([1, 1], [True], [0], [2**31], range(1001)):
            with self.assertRaises(ValueError):
                source.fetch(SITE, ids, lambda *_: self.fail("invalid request"))

    def test_pages(self):
        rows = [self.good | {"sku": f"T{i}", "id": i} for i in range(1, 102)]
        calls = []

        def get(host, uri):
            self.assertEqual(host, "shop.example")
            calls.append(uri)
            return 101, 2, encode(rows[:100] if uri.endswith("page=1") else rows[100:])

        self.assertEqual(source.fetch(SITE, get=get), rows)
        self.assertEqual(calls[:2], calls[2:])
        self.assertEqual(len(calls), 4)
        for error in ("n", "p", "short", "extra", "order", "price", "duplicate"):
            count = 0

            def changed(host, uri, error=error):
                nonlocal count
                count += 1
                if count != 4:
                    return get(host, uri)
                return {
                    "n": (99, 1, encode(rows[:99])),
                    "p": (101, 1, encode(rows[100:])),
                    "short": (101, 2, b"[]"),
                    "extra": (101, 2, encode(rows[:2])),
                    "order": (101, 2, encode([rows[-1] | {"id": 102}])),
                    "price": (
                        101,
                        2,
                        encode(
                            [rows[-1] | {"prices": rows[-1]["prices"] | {"price": "1"}}]
                        ),
                    ),
                    "duplicate": (101, 2, encode(rows[:1])),
                }[error]

            with self.assertRaises(ValueError, msg=error):
                source.fetch(SITE, get=changed)

    def test_include(self):
        calls = []

        def get(host, uri):
            calls.append(uri)
            return 0, 0, b"[]"

        self.assertEqual(source.fetch(SITE, [3, 1], get), [])
        self.assertEqual(
            calls,
            [
                "/wp-json/wc/store/v1/products?orderby=id&order=asc&per_page=100&page=1&include=1,3"
            ],
        )
        with self.assertRaises(ValueError):
            source.fetch(SITE, [99999], lambda *_: (1, 1, encode(self.rows[:1])))

    def test_browser(self):
        def node(flag):
            return subprocess.check_output(
                ["node", "tests/renew-firstdesk-browser.cjs", flag], cwd=audit.cap.ROOT
            )

        self.assertEqual(node("--sample"), (audit.cap.ROOT / cli.DEMO).read_bytes())
        cases = node("--cases").splitlines()
        self.assertEqual(len(cases), 720)
        cache = {}
        for line in cases:
            sku, limit, delay, intent, reason = json.loads(line)
            key = (limit, delay, intent)
            if key not in cache:
                cache[key] = desk.compare(
                    cli.demo(),
                    5000,
                    UNTIL,
                    list(range(T, T + 40, 10)),
                    limit,
                    intent,
                    delay,
                )["modes"]["proof"]["candidates"]
            self.assertEqual(cache[key].get(sku), reason, line)


class Watch(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.path = Path(td.name) / "watch"
        self.cfg = {
            "shop": "shop",
            "origin": "local",
            "include": [],
            "until": UNTIL,
            "fee": 5000,
            "sku": "ITEM-3",
            "limit": 100000,
            "intent": "either",
            "status": "open",
            "ticket": "private",
        }
        self.data = cli.demo()
        self.clock = lambda: T * 1000
        cli.create(self.path, self.cfg, lambda _: self.data[0], self.clock)

    def step(self, j):
        return cli.run(self.path, reader=lambda _: self.data[j], clock=self.clock)

    def test_private(self):
        with self.assertRaises(ValueError):
            cli.create(self.path, self.cfg, lambda _: self.fail(), self.clock)
        with self.assertRaises(ValueError):
            cli.publish(self.path, "proof", self.clock)
        for j in (1, 2, 3):
            event = self.step(j)
        self.assertEqual(event["reason"], "both")
        self.assertEqual(self.step(3), event)
        cli.cancel(self.path)
        self.assertEqual(
            cli.review(self.path, lambda *_: self.fail())["action"], "cancelled"
        )
        self.assertEqual(
            cli.run(self.path, reader=lambda _: self.fail())["action"], "cancelled"
        )

    def test_mismatch_unknown(self):
        row = self.data[0][3]
        for altered in (
            [],
            [row | {"id": 99999}],
            [row | {"sku": "replacement"}],
            [row | {"type": "variable"}],
        ):
            state = desk.stored(self.path)
            other = desk.project(state, "shop", altered, 5000, T, UNTIL, T * 1000)
            new = desk.project(other, "shop", [row], 5000, T, UNTIL, T * 1000)
            self.assertIsNone(
                desk.select(state, new, "ITEM-3", 100000, "either", "proof", T * 1000)
            )
            with self.assertRaises(ValueError):
                desk.project(state, "other", altered, 5000, T, UNTIL, T * 1000)
            with self.assertRaises(ValueError):
                desk.select(
                    state,
                    new | {"ids": {}},
                    "ITEM-3",
                    100000,
                    "either",
                    "proof",
                    T * 1000,
                )

    def test_rollback(self):
        old = desk.stored(self.path)
        with self.assertRaises(ValueError):
            cli.run(
                self.path, reader=lambda _: self.data[1], clock=lambda: T * 1000 - 1
            )
        self.assertEqual(desk.stored(self.path), old)
        self.assertEqual(
            cli.run(
                self.path, reader=lambda _: self.fail(), clock=lambda: UNTIL * 1000
            )["action"],
            "expired",
        )
        for i in range(1, 128):
            self.step(i % 2)
        self.assertEqual(self.step(1)["edition"], 128)
        with self.assertRaises(ValueError):
            self.step(0)
        self.assertEqual(self.step(1)["edition"], 128)

    def test_race(self):
        def read(_):
            cli.cancel(self.path)
            return self.data[1]

        with self.assertRaises(ValueError):
            cli.run(self.path, reader=read, clock=self.clock)
        self.assertEqual(desk.stored(self.path)["page"]["edition"][0], 1)

    def test_receipt(self):
        for j in (1, 2, 3):
            self.step(j)
        t = self.clock()
        ask = lambda op, fields: None
        quote = {"sku": "ITEM-3", "total": 100000, "seq": 4, "before_ms": t + 2500}
        with patch.object(cli.cart, "confirm", return_value=quote):
            self.assertEqual(
                cli.review(self.path, ask, lambda _: self.data[3], self.clock)[
                    "action"
                ],
                "pending",
            )
        saved = {
            "ticket": "private",
            "seq": 4,
            "sku": "ITEM-3",
            "total": 100000,
            "reason": "both",
            "shown_ms": t,
        }

        def resume(receipt):
            def ask(op, fields):
                self.assertEqual(op, "lookup")
                return receipt

            return cli.review(self.path, ask, lambda _: self.fail(), lambda: t + 3500)

        for change in (
            {"shown_ms": t - 1},
            {"shown_ms": t + 2500},
            {"ticket": "other"},
            {"seq": True},
            {"seq": 4.0},
            {"sku": "ITEM-0"},
            {"reason": "discount"},
            {"total": 99999},
        ):
            with self.assertRaises(ValueError):
                resume(saved | change)
        self.assertEqual(resume(saved)["action"], "done")
        self.assertEqual(
            cli.review(self.path, lambda *_: self.fail()), {"action": "done"}
        )


class Captures(unittest.TestCase):
    def test_native(self):
        main = audit.native
        self.assertEqual(main.check()["total"]["proof"]["shown"], 10)
        for k in ("text", "late", "slot", "source"):
            raw = main.frozen()
            case = raw["stores"][0]["checks"][0]["calls"][0]
            if k == "text":
                case["card"]["text"] = "wrong"
            elif k == "late":
                case["card"]["shown"] += 9999
            elif k == "slot":
                case["trace"][0] = 7
            else:
                raw["sources"] = {}
            with self.assertRaises(ValueError):
                main.summarize(raw)

    def test_agent(self):
        self.assertEqual(audit.check()["total"]["show"], 6)
        for k in ("death", "wrong", "replay", "time"):
            data = audit.frozen()
            ops = data["stores"][0]["ops"][-10:]
            if k == "death":
                ops[3]["exit"] = 0
            elif k == "wrong":
                ops[0]["calls"][0]["trace"][0] = 0
            elif k == "replay":
                ops[4]["calls"][0]["receipt"]["seq"] = 3
            else:
                ops[6]["calls"][1]["before"] += 10000
            with self.assertRaises(ValueError):
                audit.summarize(data)
