import json
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from itertools import product
from pathlib import Path
from unittest.mock import patch

from optional import catch_renew_arrival as lab
from optional import catch_renew_arrival_scope as scope
from tools import offerwatch_renew_arrival as a
from tools import offerwatch_renew_arrival_agent as agent

EX = Path(__file__).resolve().parents[1] / "examples" / "renew-arrival"
KEY = ["Demo", "RP-01", "63122"]
PAST = [105000, 105000, 104000, 104000, 105000, 105000, 105000]
T = 1800000000000
DAY = T // a.DAY


def read(name):
    return (EX / (name + ".csv")).read_bytes()


def offer(t=T, span=5000, stock=1):
    return a.public(KEY, PAST + [100000], 9, t, t + span, stock)


def reference(past=PAST, compact=True):
    return a.history(KEY, past, DAY, compact=compact)


def compare(sale, archive, **kw):
    return a.compare(sale, a.archive(archive), KEY, 100000, 5000, consent=True, **kw)


class Protocol(unittest.TestCase):
    def test_same_information(self):
        for fmt in ("html", "json"):
            wire = a.encode(offer(), fmt)
            self.assertEqual(a.decode(wire), offer())
            for raw in (wire + b" ", wire + wire, b"\xef\xbb\xbf" + wire, wire[:15]):
                with self.assertRaises(ValueError):
                    a.decode(raw)

    def test_samples(self):
        self.assertEqual(a.parse(read("seller"), seller=True), (KEY, PAST + [100000]))
        self.assertEqual(a.parse(read("observer"), seller=False), (KEY, PAST))
        self.assertEqual(a.watch(read("watch")), (KEY, 100000, 5000))
        self.assertEqual(a.cart(read("cart")), KEY + [9, T + 1000, 100000, 1])
        self.assertEqual(
            a.exercise(read("seller"), read("observer"), 100000, 5000, 100000, True),
            "candidate",
        )

    def test_bad_rows(self):
        data = read("seller")
        for raw in (
            data * 2,
            data[:-30],
            data.replace(b"105000", b""),
            data.replace(b"-7", b"-6"),
            data.replace(b"63122", b"12345", 1),
            data.replace(b"Demo", b"=Demo"),
            data.replace(b"104000", b"00017"),
            data.replace(b"100000", b"1000000000"),
        ):
            with self.assertRaises(ValueError):
                a.parse(raw, seller=True)

    def test_strict_fields(self):
        for index, bad in (
            (3, True),
            (4, 0),
            (5, T),
            (6, True),
            (7, 3.0),
            (8, -1),
            (9, 0),
        ):
            row = offer()
            row[index] = bad
            with self.assertRaises(ValueError):
                a.encode(row, "json")
        for bad in ([105000, 105000, 104000], [True, 104000, 105000], [100000, 0, 1]):
            with self.assertRaises(ValueError):
                a.archive_bytes([KEY, DAY, "bounds", bad])

    def test_price_uncertainty(self):
        x = offer()
        for past in product((104999, 105000, None), repeat=7):
            count = past.count(105000)
            if past[-1] is None:
                target = "hold"
            elif past[-1] != 105000 or count + past.count(None) < 5:
                target = "conflict"
            elif count >= 5:
                target = "candidate"
            else:
                target = "hold"
            for short in (True, False):
                self.assertEqual(compare(x, reference(list(past), short)), target)

    def test_scopes(self):
        for i, different in enumerate(("Demo2", "RP-02", "01234")):
            new = KEY.copy()
            new[i] = different
            self.assertEqual(
                compare(offer(), a.history(new, PAST, DAY, compact=True)), "scope"
            )
            self.assertEqual(compare(new + offer()[3:], reference()), "scope")
        self.assertEqual(
            compare(offer(), a.history(KEY, PAST, DAY - 1, compact=False)), "period"
        )

    def test_stock_and_final(self):
        self.assertEqual(compare(offer(stock=0), reference()), "cart")
        self.assertEqual(compare(offer(), reference(), final=99999), "cart")
        self.assertEqual(compare(offer(), reference(), final=100001), "cart")
        self.assertEqual(
            a.compare(
                offer(), a.archive(reference()), KEY, 100000, 5000, consent=False
            ),
            "revoked",
        )

    def test_crossing(self):
        for i, bad in ((7, 100001), (8, 100000), (9, 104999)):
            x = offer()
            x[i] = bad
            self.assertEqual(compare(x, reference()), "skip")


class Device(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.db = self.home / "watch.db"
        self.src = self.home / "offer"
        self.hist = self.home / agent.FILE
        agent.update(self.hist, reference())
        agent.update(self.src, a.encode(offer(), "html"))
        clock = patch.object(agent, "now", return_value=T + 100)
        self.clock = clock.start()
        self.addCleanup(clock.stop)
        agent.enroll(self.db, read("watch"), consent=True, include=True)
        self.clock.return_value = T + 1000

    def verdict(self, bill=None):
        return agent.resolve(self.db, self.src, bill)["status"]

    def test_explicit_opt_in(self):
        for consent, include in ((False, True), (True, False), (1, True)):
            with self.assertRaises(ValueError):
                agent.enroll(
                    self.home / "new", read("watch"), consent=consent, include=include
                )
        self.assertFalse((self.home / "new").exists())

    def test_one_claim(self):
        with ThreadPoolExecutor(8) as pool:
            results = list(pool.map(self.verdict, [read("cart")] * 8))
        self.assertEqual(results.count("claimed"), 1)
        self.assertEqual(results.count("consumed"), 7)
        agent.update(self.src, a.encode(offer(), "json"))
        self.assertEqual(self.verdict(), "consumed")

    def test_expiry_boundary(self):
        self.clock.return_value = T + 3580
        self.assertEqual(self.verdict(), "check")
        self.clock.return_value = T + 3581
        self.assertEqual(self.verdict(), "expired")

    def test_freshness_and_utc(self):
        agent.update(self.src, a.encode(offer(span=90000), "json"))
        self.clock.return_value = T + 30000
        self.assertEqual(self.verdict(), "expired")
        midnight = (DAY + 1) * a.DAY
        agent.update(self.src, a.encode(offer(midnight - 2000), "json"))
        self.clock.return_value = midnight - 1419
        self.assertEqual(self.verdict(), "expired")
        self.clock.return_value = midnight
        self.assertEqual(self.verdict(), "expired")

    def test_delayed_commit(self):
        self.clock.side_effect = [T + 1000, T + 3600]
        self.assertEqual(self.verdict(read("cart")), "expired")
        self.clock.side_effect = None
        self.assertEqual(self.verdict(), "check")

    def test_wrong_cart(self):
        bill = read("cart")
        for src, dst in (
            (b"Demo", b"Shop"),
            (b"63122", b"12345"),
            (b",9,", b",8,"),
            (b"100000,", b"100001,"),
            (b",1\n", b",0\n"),
            (str(T + 1000).encode(), str(T + 99).encode()),
            (str(T + 1000).encode(), str(T + 1001).encode()),
        ):
            self.assertEqual(self.verdict(bill.replace(src, dst)), "cart")
        self.assertEqual(self.verdict(bill), "claimed")

    def test_revoke_after_read(self):
        self.assertEqual(self.verdict(), "check")
        agent.revoke(self.db)
        self.assertEqual(self.verdict(read("cart")), "revoked")

    def test_file_safety(self):
        self.hist.chmod(0o644)
        with self.assertRaises(ValueError):
            self.verdict()
        self.hist.chmod(0o600)
        with self.assertRaises(ValueError):
            agent.resolve(self.db, self.hist)
        p = self.home / "alias"
        p.symlink_to(self.src)
        with self.assertRaises(ValueError):
            agent.resolve(self.db, p)

    def test_changing_archive(self):
        agent.update(self.hist, agent.PENDING)
        self.assertEqual(self.verdict(), "pending")
        agent.update(self.hist, reference(PAST[:-1] + [None]))
        self.assertEqual(self.verdict(), "hold")
        agent.update(self.hist, reference())
        self.assertEqual(self.verdict(), "check")
        agent.update(self.hist, reference([100000] * 6 + [105000]))
        self.assertEqual(self.verdict(read("cart")), "conflict")


class Evidence(unittest.TestCase):
    def test_complete(self):
        data = lab.payload()
        self.assertEqual(data, json.loads(lab.OUT.read_bytes()))
        self.assertEqual(data["total"]["cases"], 360)
        for fmt in ("html", "json"):
            for method, shown in zip(lab.plan.METHODS, (0, 22, 6, 12, 12), strict=True):
                group = lab.recap(
                    [
                        r
                        for r in data["runs"]
                        if r["method"] == method and r["format"] == fmt
                    ]
                )
                self.assertEqual(group["eligible"], 22)
                self.assertEqual(group["screens"].get("shown", 0), shown)
                if method != "copy":
                    self.assertFalse(group["screens"].get("wrong"))

    def test_changed_record(self):
        shop = lab.read("first")
        lane = shop["runs"][1]["lanes"][0]
        lane["source"][0][0] += 1
        with self.assertRaises(ValueError):
            lab.audit(shop, False)

    def test_changed_claim(self):
        shop = lab.read("first")
        lane = next(r for r in shop["runs"][-1]["lanes"] if r["claim"])
        lane["claim"]["status"] = "claimed"
        with self.assertRaises(ValueError):
            lab.audit(shop, False)

    def test_market(self):
        raw = scope.OUT.read_bytes()
        self.assertEqual(sha256(raw).hexdigest(), scope.PIN)
        data = json.loads(raw)
        scope.verify(data)
        tables = [x["cap95drop5"]["all"] for x in data["panels"].values()]
        self.assertEqual(sum(t["market"][0] for t in tables), 509)
        self.assertEqual(sum(t["exact"][0] for t in tables), 5550)
        tables[0]["market"][0] += 1
        with self.assertRaises(ValueError):
            scope.verify(data)

    def test_specific_seller(self):
        base = scope.empty()["cap95drop5"]
        scope.score(base, [110] * 7, 100, [90] * 7, [110] * 7, [110] * 7, 5, False)
        self.assertEqual(base["all"]["exact"], [1, 0, 0, 0])
        self.assertEqual(base["higher"]["market"], [0, 1, 0, 0])
        scope.score(base, [101] * 7, 100, [90] * 7, [100] * 7, [120] * 7, 5, True)
        self.assertEqual(base["cheapest"]["middle"], [0, 0, 1, 0])
