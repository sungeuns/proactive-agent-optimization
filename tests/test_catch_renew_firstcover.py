"""Exercise the seller's public commitment and the host's private lifecycle."""

import itertools
import json
import subprocess
import tempfile
from pathlib import Path
from unittest import TestCase

from optional import catch_renew_firstcover as study
from optional import catch_renew_firstcover_gap as coupons
from tests.test_catch_renew_firstbasket import example
from tools import offerwatch_renew_firstcover as app
from tools import offerwatch_renew_firstcover_budget as groups

book, watch, cli = app.book, app.watch, app.cli
T = 1900000030000
ROOT = Path(__file__).resolve().parents[1]


class OnDevice(TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.p = Path(folder.name) / "watch.db"
        self.d = cli.demo()
        self.now = T
        self.clock = lambda: self.now
        self.policy = app.declaration(self.d)
        self.calls = []
        self.state = None
        self.changes = {}
        self.mark = None
        self.lost = False
        self.initialize(self.p)

    def initialize(self, path):
        watch.start(
            path,
            book.cut(self.d, 1),
            ["ITEM-0", "ITEM-1"],
            110000,
            "either",
            self.clock,
        )
        watch.receive(path, self.d, self.clock)

    def host(self, op, data):
        self.calls.append(op)
        if op == "lookup":
            self.assertEqual(data["ticket"], self.reply["ticket"])
            return self.reply
        if op == "show":
            self.assertEqual(data["shipping_until_ms"], T + 9750)
            self.assertEqual(data["maxKRW"], 5000)
            self.assertEqual(data["before_ms"], T + 2500)
            self.reply = {
                k: data[k] for k in ("ticket", "seq", "total", "reason", "skus")
            } | {"shown_ms": self.now}
            return None if self.lost else self.reply
        self.assertNotIn("limit", data)
        self.assertNotIn("skus", data)
        self.assertNotIn("ticket", data)
        if op == "products":
            self.assertNotIn("include=", data["path"])
            return book.encode(cli.samples()[-1])
        if op == "cart":
            return book.encode(example())
        rec = {"ok": True, "issued_ms": T, "until_ms": T + 10000, "cart": example()}
        if op == "covered":
            rec.update(saved=0, at_ms=T)
        else:
            self.assertEqual(op, "cover")
            self.assertEqual(data["board"], book.checkpoint(self.d))
        if op == self.mark:
            watch.cancel(self.p)
        return rec | self.changes.get(op, {})

    def protect(self):
        return app.protect(self.p, self.host, self.policy, self.clock)

    def test_success(self):
        self.assertEqual(
            self.protect(), {"action": "done", "total": 110000, "reason": "both"}
        )
        self.assertEqual(self.protect(), {"action": "done"})
        self.assertEqual(self.calls, ["products", "cart", "cover", "covered", "show"])
        self.assertEqual(set(watch.load(self.p)), {"active", "done"})

    def test_html(self):
        self.policy = app.declaration(self.d, True)
        self.assertEqual(self.protect()["action"], "done")

    def test_replay(self):
        self.lost = True
        self.assertEqual(self.protect()["action"], "pending")
        self.now += 17000
        self.assertEqual(self.protect()["action"], "done")
        self.assertEqual(
            self.calls, ["products", "cart", "cover", "covered", "show", "lookup"]
        )

    def test_wrong_receipt(self):
        self.lost = True
        self.protect()
        self.reply.update(total=1)
        with self.assertRaises(ValueError):
            self.protect()
        self.assertEqual(self.calls.count("show"), 1)

    def test_early_cancel(self):
        watch.cancel(self.p)
        self.assertEqual(self.protect(), {"action": "cancelled"})
        self.assertFalse(self.calls)

    def test_withdraw_after_grant(self):
        self.mark = "cover"
        with self.assertRaises(ValueError):
            self.protect()
        self.assertEqual(self.calls[-1], "cover")
        self.assertFalse(watch.load(self.p)["active"])

    def test_withdraw_after_check(self):
        self.mark = "covered"
        with self.assertRaises(ValueError):
            self.protect()
        self.assertEqual(self.calls[-1], "covered")

    def test_unrelated_policy(self):
        h = app.declaration(self.d, True)
        raw = self.policy
        for changed in [
            h + b"!",
            h.replace(b"5000", b"5001"),
            b"{}",
            b"x" * 4097,
            raw.replace(b"5000", b"5000.0"),
            raw.replace(b'"maxKRW":', b'"maxKRW":5000,"maxKRW":'),
            app.declaration(book.cut(self.d, 3)),
            app.declaration(self.d | {"shop": "east"}),
        ]:
            self.policy = changed
            with self.assertRaises(ValueError):
                self.protect()
            self.assertEqual(self.calls, [])

    def test_invalid_grants(self):
        i = 0
        for op, variants in (
            (
                "cover",
                [
                    {"issued_ms": T - 251, "until_ms": T + 9749},
                    {"issued_ms": T + 251, "until_ms": T + 10251},
                    {"until_ms": T + 9999},
                    {"ok": False},
                    {"ok": 1},
                    {"cart": example() | {"fees": ["later"]}},
                ],
            ),
            (
                "covered",
                [
                    {"at_ms": T + 251},
                    {"issued_ms": T + 1},
                    {"until_ms": T + 9999},
                    {"ok": False},
                    {"saved": True},
                    {"saved": 5001},
                    {"cart": example() | {"errors": ["out"]}},
                ],
            ),
        ):
            for change in variants:
                i += 1
                self.p = self.p.with_name(f"bad{i}")
                self.initialize(self.p)
                self.changes = {op: change}
                with self.assertRaises(ValueError):
                    self.protect()
                self.assertNotIn("show", self.calls)
                self.assertEqual(
                    watch.status(watch.load(self.p), T)["action"], "lookup"
                )

    def test_clock(self):
        def slow(op, data):
            value = self.host(op, data)
            if op == "covered":
                self.now += 2500
            return value

        with self.assertRaises(ValueError):
            app.protect(self.p, slow, self.policy, self.clock)
        self.assertNotIn("show", self.calls)

    def test_local_wall_time(self):
        self.now += 90000
        self.assertEqual(self.protect()["action"], "expired")
        self.assertEqual(self.calls, [])


class Merchant(TestCase):
    def test_min_coupon(self):
        for subtotal, h, f, b, q in itertools.product(
            range(1, 15), range(1, 16), range(7), [False, True], range(1, 14)
        ):
            cap = 7

            def cost(c, subtotal=subtotal, b=b, h=h, f=f):
                return (
                    subtotal - c + (0 if (subtotal if b else subtotal - c) >= h else f)
                )

            result = groups.gap.compare(subtotal, h, f, b, q, cap)["least"]
            choices = [k for k in range(min(subtotal, cap) + 1) if cost(k) <= q]
            self.assertEqual(result["within"], bool(choices))
            self.assertEqual(result["coupon"], choices[0] if choices else 0)
            self.assertEqual(result["total"], cost(result["coupon"]))

    def test_exact_bound(self):
        for q, h, f in itertools.product(range(1, 65), range(1, 70), range(16)):
            upper = max(max(0, p + f - q) if p < h else 0 for p in range(1, q + 1))
            self.assertEqual(groups.reserve(q, h, f), upper)
        self.assertEqual(groups.reserve(110000, 110000, 5000), 4999)
        self.assertEqual(groups.reserve(110000, 110001, 5000), 5000)

    def test_coupon_raises_bill(self):
        r = groups.gap.compare(110001, 110001, 3000, False)
        self.assertEqual(r["gap"]["total"], 113000)
        self.assertEqual(r["least"]["coupon"], 3001)
        self.assertEqual(
            groups.gap.compare(110001, 110001, 3000, True)["least"]["coupon"], 1
        )

    def test_amounts(self):
        for x in [False, 1.1, "5", -1, 10**11]:
            with self.assertRaises(ValueError):
                groups.gap.compare(110001, 110001, x, False)
            with self.assertRaises(ValueError):
                groups.reserve(110000, x, 5000)
        with self.assertRaises(ValueError):
            groups.gap.compare(110000, 110000, 0, 1)

    def test_csv(self):
        header = (",".join(groups.COLUMNS) + "\n").encode()
        row = b"110000,110000,5000,10\n"
        stats = groups.audit(header + row)
        self.assertEqual(stats["partialExcessKRW"], 49990)
        self.assertEqual(stats["additionalKRW"], 10)
        self.assertEqual(groups.audit(b"\xef\xbb\xbf" + header + row), stats)
        for bad in [
            b"",
            row,
            header,
            header + b"1,2,3,0",
            header + b"1,2,3,2,3",
            header + b"1,2,+3,1",
            header + b"1,2,3,001",
            header + row + b"\n",
            header + b"a" * groups.MAX,
        ]:
            with self.assertRaises(ValueError):
                groups.audit(bad)

    def test_browser(self):
        rows = subprocess.check_output(
            ["node", "tests/renew-firstcover-browser.cjs", "--cases"],
            cwd=ROOT,
            timeout=30,
        )
        seen = set()
        for text in rows.splitlines():
            *args, raw, helped, final = json.loads(text)
            self.assertNotIn(tuple(args), seen)
            seen.add(tuple(args))
            r = app.support(*args)
            self.assertEqual(
                [r["before"], r["shippingSupport"], r["after"]], [raw, helped, final]
            )
        self.assertEqual(len(seen), 3456)


class Records(TestCase):
    def test_replay(self):
        r = study.check()["total"]
        self.assertEqual([r[key]["valid"] for key in study.live.MODES], [0, 2, 2, 6, 6])
        d = coupons.check()["total"]
        self.assertEqual(d["least"]["within"], 72)
        self.assertEqual(d["gap"]["aboveInitial"], 8)

    def test_bad_post(self):
        d = study.frozen()
        d["stores"][0]["runs"][9]["post"][6][3] += 1
        with self.assertRaises(ValueError):
            study.summarize(d)

    def test_bad_clock(self):
        d = study.frozen()
        d["stores"][0]["runs"][4]["review"]["calls"][-1]["card"]["last"] += 1000
        with self.assertRaises(ValueError):
            study.summarize(d)

    def test_bad_amount(self):
        d = coupons.frozen()
        d[0]["records"][0][-1][0][-1][6][1] += 1
        with self.assertRaises(ValueError):
            coupons.summarize(d)
