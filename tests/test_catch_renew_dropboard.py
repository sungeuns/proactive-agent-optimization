"""Check actual browser observations, enrolment, repeat suppression and stale checks."""

import concurrent.futures
import io
import tempfile
import unittest
import zipfile
from pathlib import Path

from optional import catch_renew_dropboard as lab
from optional import catch_renew_dropboard_share as share
from optional import catch_renew_dropboard_woo as woo
from tools import offerwatch_renew_dropboard as b
from tools import offerwatch_renew_dropboard_replay as replay

FIRST = b.day("2026-01-01")


def at(d):
    return (d - b.EPOCH) * b.DAY + 3500


def report(d, prices):
    return b.lines(
        {"sku": k, "shop": "Lab", "amount": p, "at": at(d), "until": at(d) + 30000}
        for k, p in prices.items()
    )


def csv(caps):
    return (
        "shop,sku,cap\n" + "".join(f"Lab,{k},{v}\n" for k, v in caps.items())
    ).encode()


class LiveView(unittest.TestCase):
    def test_frontend(self):
        d = lab.frozen()
        raw = d["record"]
        self.assertEqual(len(raw["calls"]), 1134)
        self.assertEqual(len(raw["records"]), 42)
        self.assertEqual(sum(len(row["out"]) for row in raw["records"]), 567)
        self.assertLess(
            max(x["us"] for row in raw["records"] for x in row["out"]), 2000000
        )
        c = lab.score(d)
        for name, book in c.items():
            expected = {
                "drops.jsonl": [20, 20, 20],
                "adjacent": [20, 0, 0],
                "windows.jsonl": [20, 34, 47],
                "windows.html": [20, 34, 47],
            }.get(name, [20, 28, 38])
            self.assertEqual([x["hits"] for x in book.values()], expected)
            self.assertEqual([x["total"] for x in book.values()], [23, 46, 69])
            self.assertEqual([x["published"] for x in book.values()], [20, 40, 60])
            self.assertEqual(
                [x["unsupported"] for x in book.values()],
                [0, 0, 4 if name in ("woo.html", "prices.html", "prices.jsonl") else 0],
            )
            self.assertEqual(sum(x["requests"] for x in book.values()), 162)
        # Inspect the numeric text as displayed against cart results by actual SKU.
        archive = [f["carts"] for f in woo.read()["shop"]["frames"] if f["read"]]
        for trial in raw["records"]:
            for event in trial["out"]:
                current = archive[int(event["day"][-2:]) - 1]
                for cap, text in event["shown"]:
                    sku, amount = text.split(" · ")
                    value = int(current[sku]["result"]["total_price"])
                    self.assertEqual(amount, f"{value:,}원")
                    self.assertLessEqual(value, cap)

    def test_tamper(self):
        for field in ("shown", "candidates"):
            data = lab.frozen()
            seen = next(
                e for r in data["record"]["records"] for e in r["out"] if e["shown"]
            )
            seen[field] = []
            with self.assertRaises(ValueError):
                lab.score(data)

    def test_from_real_archive(self):
        raw = woo.csv_bytes()
        caps = {k: 110000 for k in lab.SKUS}
        plan = replay.replay(raw, csv(caps), 3)
        self.assertEqual(plan["opportunities"], 8)
        self.assertEqual([r["window_hits"] for r in plan["starts"]], [7, 5, 6])
        self.assertEqual([r["current_hits"] for r in plan["starts"]], [6, 4, 5])
        with self.assertRaises(ValueError):
            b.pack(raw, "")
        with zipfile.ZipFile(io.BytesIO(b.pack(raw, b.APPROVE))) as z:
            self.assertIsNone(z.testzip())
            self.assertEqual(set(z.namelist()), set(b.PUBLIC))
            for item in z.namelist():
                self.assertEqual(
                    z.read(item), lab.inputs()["pages"]["2026-01-26"][item].encode()
                )
        sample = b"day,shop,sku,price_minor\n2026-01-01,Lab,A,12\n" + b"".join(
            f"2026-01-0{i},Lab,A,9\n".encode() for i in range(2, 6)
        )
        gap = replay.replay(sample, csv({"A": 10}), 4)["starts"][-1]
        self.assertEqual(
            (gap["overlap"], gap["window_hits"], gap["current_hits"]), (1, 0, 1)
        )

    def test_group_measurements(self):
        book = share.frozen()
        for n, eligible, detected in [(1, 2, 2), (10, 27, 25), (100, 359, 315)]:
            trial = book[str(n)]
            self.assertEqual((trial["eligible"], trial["found"]), (eligible, detected))
            for rows in trial["trials"].values():
                self.assertEqual(rows["separate"]["pages"], 26 * n)
                self.assertEqual(rows["both1"]["pages"], 26)
                self.assertEqual(rows["both5"]["pages"], 26 * min(n, 5))
                for z in rows.values():
                    self.assertGreater(z["http"], z["body"])
                    self.assertEqual(z["pages"] + z["quotes"], z["requests"])
                if n == 100:
                    self.assertEqual(
                        [rows[a]["requests"] for a in share.GROUPS],
                        [2915, 341, 445, 39, 193],
                    )


class Client(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.path = self.root / "test.db"
        self.caps = csv({"A": 100, "B": 100})
        self.raw = (
            b"day,shop,sku,price_minor\n2026-01-01,Lab,A,150\n2026-01-01,Lab,B,140\n"
            b"2026-01-02,Lab,A,100\n2026-01-02,Lab,B,90\n"
        )
        self.d = FIRST + 1
        shop, days = b.parse(self.raw)
        self.windows = b.public(shop, days, self.d)["windows.jsonl"]
        self.now = at(self.d)
        self.confirm = report(self.d, {"A": 100, "B": 90})
        self.assertEqual(
            b.apply(self.path, "enroll", self.caps, clock=lambda: at(FIRST)),
            {"status": "watching"},
        )

    def reserve(self, q=None):
        return b.apply(
            self.path,
            "reserve",
            self.windows,
            self.confirm if q is None else q,
            lambda: self.now,
        )

    def test_changes_and_withdrawal(self):
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        with self.assertRaises(FileExistsError):
            b.apply(self.path, "enroll", self.caps, clock=lambda: self.now)
        self.assertEqual(self.reserve(report(self.d, {"A": 99}))["status"], "hold")
        card = self.reserve(report(self.d, {"A": 100}))
        self.assertEqual(card["pending"], ["B"])
        self.assertEqual(card["cards"][0]["sku"], "A")
        self.assertEqual(
            replay.pool([self.path], self.windows, lambda: self.now)["items"], ["B"]
        )
        self.assertEqual(len(self.reserve()["cards"]), 1)
        self.assertEqual(self.reserve()["status"], "idle")
        self.assertEqual(b.apply(self.path, "retire"), {"status": "retired"})
        self.assertEqual(self.reserve()["status"], "retired")
        self.assertEqual(
            replay.pool([self.path], self.windows, lambda: self.now),
            {"status": "retired"},
        )

    def test_pool_and_newly_enrolled(self):
        other = self.root / "other.db"
        b.apply(other, "enroll", self.caps, clock=lambda: self.now)
        self.assertEqual(
            b.apply(other, "scan", self.windows, clock=lambda: self.now)["status"],
            "idle",
        )
        self.assertEqual(
            replay.pool([self.path, other], self.windows, lambda: self.now),
            {
                "status": "check",
                "shop": "Lab",
                "day": "2026-01-02",
                "items": ["A", "B"],
            },
        )
        wrong = self.root / "wrong.db"
        b.apply(
            wrong, "enroll", self.caps.replace(b"Lab", b"Other"), clock=lambda: self.now
        )
        for group in [[self.path, self.path], [self.path, wrong], []]:
            with self.assertRaises(ValueError):
                replay.pool(group, self.windows, lambda: self.now)

    def test_order_conflict_and_deadline(self):
        for data in [
            self.windows * 2,
            self.windows[:-1],
            self.windows.replace(b"Lab", b"Other"),
            self.windows.replace(b'"floor":100', b'"floor":99'),
            self.windows.replace(b"2026-01-02", b"2026-01-01"),
        ]:
            with self.assertRaises(ValueError):
                b.apply(self.path, "scan", data, clock=lambda: self.now)
        for q in [
            self.confirm * 2,
            self.confirm.replace(b"Lab", b"Q"),
            self.confirm.replace(b'"amount":100', b'"amount":true'),
        ]:
            with self.assertRaises(ValueError):
                self.reserve(q)
        clock = iter([self.now, self.now + 30000])
        with self.assertRaises(ValueError):
            b.apply(
                self.path,
                "reserve",
                self.windows,
                self.confirm,
                clock=lambda: next(clock),
            )
        clock = iter([self.now, self.now, self.now + 30000])
        self.assertEqual(
            b.apply(
                self.path,
                "reserve",
                self.windows,
                self.confirm,
                clock=lambda: next(clock),
            ),
            {"status": "expired"},
        )
        self.assertEqual(self.reserve()["status"], "idle")

    def test_races(self):
        with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
            results = list(pool.map(self.reserve, [None] * 5))
        self.assertEqual(sum(len(x["cards"]) for x in results), 2)
        self.assertEqual(sum(x["status"] == "reserved" for x in results), 1)

    def test_one_hundred_ledgers(self):
        agents = share.watches()
        paths = [self.root / f"watch-{i}.db" for i in range(100)]
        for path, caps in zip(paths, agents, strict=True):
            b.apply(path, "enroll", csv(caps), clock=lambda: at(FIRST))
        pages = share.archive()
        got = set()
        checks = 0
        for d, files in sorted(pages.items()):
            if d == FIRST:
                continue
            win = files["windows.jsonl"]

            def clock(d=d):
                return at(d)

            hint = replay.pool(paths, win, clock)
            self.assertTrue(set(hint) <= {"shop", "day", "status", "items"})
            if hint["status"] == "idle":
                continue
            checks += 1
            q = report(d, {k: files["quotes"][k] for k in hint["items"]})
            for idx, path in enumerate(paths):
                cards = b.apply(path, "reserve", win, q, clock)["cards"]
                for card in cards:
                    got.add((idx, d, card["sku"], card["amount"]))
        wanted, _ = share.per_agent(pages, agents)
        self.assertEqual(checks, 13)
        self.assertEqual(len(got), 315)
        self.assertEqual(got, wanted)
