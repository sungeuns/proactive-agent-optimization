import json
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from itertools import product
from pathlib import Path
from unittest.mock import patch

from optional import catch_renew_daybook as http
from optional import catch_renew_daybook_export as export
from optional import catch_renew_daybook_fee as fee
from tools import offerwatch_renew_daybook as book
from tools import offerwatch_renew_daybook_agent as agent
from tools.offerwatch_renew_reprice import update

EX = Path(__file__).resolve().parents[1] / "examples/renew-daybook"
KEY = ["Demo", "RP-01", "63122"]
T = 1800000000000
DAY = T // agent.a.DAY


def read(name):
    return (EX / (name + ".csv")).read_bytes()


def offer():
    return KEY + [9, T, T + 5000, 1, 100000]


def record():
    return agent.a.history(KEY, [105000] * 7, DAY, compact=False)


class PriceTable(unittest.TestCase):
    def test_example(self):
        rows = book.exercise(read("week"), 100000, 5000)
        self.assertEqual(len(rows), 12)
        self.assertEqual([k for k, x, y in rows if x != y], ["RP-04", "RP-09"])
        self.assertEqual(
            [k for k, x, _ in rows if x == "candidate"],
            [f"RP-{n:02d}" for n in (1, 3, 6, 7, 8, 10, 11)],
        )
        self.assertEqual(
            book.parse(b"\xef\xbb\xbf" + read("week").replace(b"\n", b"\r\n")),
            book.parse(read("week")),
        )

    def test_observed(self):
        day = date(2026, 12, 30)
        prior = b"\n".join(
            x for x in read("week").splitlines() if not x.startswith(b"2026-12-30")
        )
        self.assertEqual(
            agent.a.archive(agent.prior(prior, "RP-04", day))[-1][-1], None
        )
        with self.assertRaises(ValueError):
            agent.prior(read("week"), "RP-01", day)
        with self.assertRaises(ValueError):
            agent.prior(prior, "RP-01", date(2026, 12, 31))
        self.assertEqual(book.decision([105000] * 7, None, 100000, 5000), "unavailable")

    def test_bounds(self):
        def meets(xs):
            return xs[-1] > 100000 and sum(x >= 105000 for x in xs) >= 5

        for past in product((None, 100000, 100001, 104999, 105000), repeat=7):
            lo = meets([x or 1 for x in past])
            hi = meets([x or 999999 for x in past])
            want = "candidate" if lo else "hold" if hi else "skip"
            self.assertEqual(book.decision(past, 100000, 100000, 5000), want)

    def test_bad_inputs(self):
        data = read("week")
        for bad in (
            data + data.splitlines()[1],
            data.replace(b"-23,", b"-22,", 1),
            data.replace(b"63122", b"00000", 1),
            data.replace(b"Demo", b"X", 1),
            data.replace(b"105000", b"1.5", 1),
            data.replace(b",1\n", b",2\n", 1),
            data.replace(b"RP-01", b"=5", 1),
            data.replace(b"2026-12", b"2026-13", 1),
            data[:40],
            b"a" * (book.LIMIT + 1),
        ):
            with self.assertRaises(ValueError):
                book.parse(bad)

    def test_canonical(self):
        for fmt in ("html", "json"):
            body = agent.encode(offer(), fmt)
            self.assertEqual(agent.decode(body), offer())
            for bad in (
                body + b" ",
                body * 2,
                body.replace(b"100000", b"0100000"),
                body[:6],
            ):
                with self.assertRaises(ValueError):
                    agent.decode(bad)
        for i, bad in [(4, T + 5000), (5, T), (6, True), (7, 0)]:
            sale = offer()
            sale[i] = bad
            with self.assertRaises(ValueError):
                agent.encode(sale, "json")


class Device(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.db = self.home / "watch.db"
        self.src = self.home / "offer"
        self.hist = self.home / agent.FILE
        update(self.hist, record())
        update(self.src, agent.encode(offer(), "html"))
        clock = patch.object(agent, "now", return_value=T + 100)
        self.clock = clock.start()
        self.addCleanup(clock.stop)
        agent.enroll(self.db, read("watch"), consent=True, include=True)
        self.clock.return_value = T + 1000

    def verdict(self, bill=None):
        return agent.resolve(self.db, self.src, bill)["status"]

    def test_explicit(self):
        for consent, include in ((False, True), (True, False), (1, True)):
            with self.assertRaises(ValueError):
                agent.enroll(
                    self.home / "new", read("watch"), consent=consent, include=include
                )

    def test_atomic(self):
        with ThreadPoolExecutor(8) as pool:
            output = list(pool.map(self.verdict, [read("cart")] * 8))
        self.assertEqual(output.count("claimed"), 1)
        self.assertEqual(output.count("consumed"), 7)
        update(self.src, agent.encode(offer(), "json"))
        self.assertEqual(self.verdict(), "consumed")

    def test_rollback(self):
        self.assertEqual(self.verdict(), "check")
        for old, new in (
            (b"100000,", b"100001,"),
            (b"63122", b"63123"),
            (b",9,", b",7,"),
            (b",1\n", b",0\n"),
            (str(T + 1000).encode(), str(T + 99).encode()),
            (str(T + 1000).encode(), str(T + 1001).encode()),
        ):
            self.assertEqual(self.verdict(read("cart").replace(old, new)), "cart")
        agent.revoke(self.db)
        self.assertEqual(self.verdict(read("cart")), "revoked")

    def test_window(self):
        self.clock.return_value = T + 3580
        self.assertEqual(self.verdict(), "check")
        self.clock.return_value = T + 3581
        self.assertEqual(self.verdict(), "expired")
        self.clock.side_effect = [T + 1000, T + 3600]
        self.assertEqual(self.verdict(read("cart")), "expired")
        self.clock.side_effect = None
        self.clock.return_value = T + 1200
        self.assertEqual(self.verdict(), "check")

    def test_history(self):
        update(self.hist, agent.PENDING)
        self.assertEqual(self.verdict(), "pending")
        update(self.hist, agent.a.history(KEY, [105000] * 7, DAY - 1, compact=False))
        self.assertEqual(self.verdict(), "period")
        update(
            self.hist, agent.a.history(KEY, [105000] * 6 + [None], DAY, compact=False)
        )
        self.assertEqual(self.verdict(), "hold")
        self.hist.chmod(0o644)
        with self.assertRaises(ValueError):
            self.verdict()


class Measurements(unittest.TestCase):
    def test_http(self):
        d = http.payload()
        self.assertEqual(d, json.loads(http.OUT.read_bytes()))
        self.assertEqual(d["requests"]["allDays"]["all"]["httpBytes"], 10390)
        self.assertEqual(d["total"]["screens"]["unknown"], 1)
        self.assertEqual(d["total"]["screens"]["wrong"], 8)

    def test_export(self):
        d = export.payload()
        self.assertEqual(d, json.loads(export.OUT.read_bytes()))
        self.assertEqual((d["matched"], d["missed"], d["incorrect"]), (178, 2, 0))
        self.assertEqual(sum(x["adjustedMatches"] for x in d["runs"]), 192)

    def test_charge(self):
        d = fee.payload()
        self.assertEqual(d, json.loads(fee.OUT.read_bytes()))
        self.assertEqual(d["groups"]["stale"]["screens"]["wrong"], 2)
        for m in ("cart", "flag", "exact"):
            self.assertEqual(d["groups"][m]["screens"], {"shown": 8, "quiet": 12})

    def test_measurement_corruption(self):
        s = fee.read("repeat")
        s["panels"][6]["flag"]["doc"]["rows"][3][-1] = 0
        with self.assertRaises((ValueError, AssertionError)):
            fee.review(
                s["panels"], s["public"]["at"] * http.MS, iter(s["metrics"]), True
            )
        s = export.read("first")
        s["panels"][0]["export"]["csv"] += "\n"
        with self.assertRaises((ValueError, AssertionError)):
            export.review(s, "first")
