"""Independent HTTP/1.1 ledger for the frozen DropWave trials. Standard library only."""

import hashlib
import json
import unittest
from collections import Counter, defaultdict
from itertools import pairwise
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "results/measured/catch-renew-dropwave.json"
PIN = "59b5ee16a93e5098777eed3e16aa63220519c585fe76c9362d03f872730fc4dd"
TERMS = "Lab/OW-D/1/KRW/guest-virtual-no-extras"
MODES = ("own", "merge", "keep100", "keep1000", "attach")
CASES = (
    (95000, 250, 100),
    (95000, 500, 100),
    (95000, 1200, 100),
    (107000, 500, 52),
    (114000, 500, 24),
    (119000, 500, 4),
    (119500, 500, 0),
    (95000, 1500, 100),
)
# Accepted, late, cart calls, HTTP followups, bytes received and sent by readers.
TOTALS = {
    "own": (726, 234, 731, 920, 1041498, 177482),
    "merge": (916, 44, 359, 921, 1077501, 177454),
    "keep100": (923, 37, 56, 923, 1077681, 177598),
    "keep1000": (924, 36, 16, 924, 1078030, 177670),
    "attach": (916, 44, 18, 48, 1073504, 113904),
}


def request_bytes(path):
    # Loopback port has five digits. The time and port representatives preserve width.
    return len(
        f"GET {path} HTTP/1.1\r\nHost: 127.0.0.1:12345\r\nConnection: keep-alive\r\n\r\n".encode()
    )


def response_bytes(obj):
    body = json.dumps(obj, separators=(",", ":"), ensure_ascii=False).encode()
    head = (
        "HTTP/1.1 200 OK\r\ncontent-type: application/json\r\ncache-control: no-store\r\n"
        f"content-length: {len(body)}\r\nDate: Thu, 31 Dec 2026 00:00:00 GMT\r\n"
        "Connection: keep-alive\r\nKeep-Alive: timeout=5\r\n\r\n"
    )
    return len(head.encode()) + len(body)


def html(amount):
    return (
        '<span class="woocommerce-Price-amount amount"><bdi><span class="woocommerce-Price-currencySymbol" '
        f'translate="no" dir="auto">&#8361;</span>{amount:,}</bdi></span>'
    )


def active(r):
    return sum(x["cap"] >= r["price"] for x in r["readers"])


class DropWaveLoad(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        raw = DATA.read_bytes()
        if hashlib.sha256(raw).hexdigest() != PIN:
            raise ValueError("independent measurement pin")
        cls.doc = json.loads(raw)
        cls.rows = cls.doc["runs"]

    def order(self, *times):
        self.assertTrue(all(type(k) is int and k > 0 for k in times))
        self.assertEqual(list(times), sorted(times))

    def test_paired_shops_and_schedule(self):
        self.assertEqual(self.doc["node"], "v24.19.0")
        self.assertEqual(len(self.doc["boot"]), 2)
        self.assertEqual(len(self.rows), 80)
        previous = 1
        for shop, boot in enumerate(self.doc["boot"], 1):
            initial = boot["initial"]
            self.assertEqual(
                (initial["html"], initial["amount"]), (html(120000), 120000)
            )
            self.order(
                previous,
                boot["before"],
                boot["ready"],
                initial["begin"],
                initial["end"],
            )
            previous = initial["end"]
            for i, r in enumerate(self.rows[(shop - 1) * 40 : shop * 40]):
                index = i if shop == 1 else 39 - i
                case, offset = divmod(index, 5)
                price, duration, n = CASES[case]
                self.assertEqual(
                    (r["shop"], r["rev"], r["case"], r["mode"]),
                    (
                        shop,
                        (shop - 1) * 40 + i + 1,
                        case + 1,
                        MODES[(case + offset) % 5],
                    ),
                )
                self.assertEqual(
                    (r["price"], r["duration"], r["until"] - r["open"], active(r)),
                    (price, duration, duration, n),
                )
                first, last = r["saved"], r["closed"]
                for item, amount in ((first, price), (last, 120000)):
                    self.assertEqual(
                        (item["amount"], item["html"]), (amount, html(amount))
                    )
                    self.order(
                        item["start"], item["begin"], item["end"], item["returned"]
                    )
                self.order(
                    previous,
                    first["start"],
                    first["returned"],
                    r["open"],
                    r["sent"],
                    r["until"],
                    last["start"],
                )
                previous = max(last["returned"], max(x["done"] for x in r["readers"]))

    def test_all_real_quotes_and_broker_windows(self):
        for r in self.rows:
            quotes = r["quotes"]
            mode = r["mode"]
            uses = defaultdict(list)
            for edge in r["charges"]:
                if edge["quote"] is not None:
                    uses[edge["quote"]].append(edge)
                else:
                    self.assertEqual(mode, "own")
                    self.assertGreaterEqual(edge["atReply"], r["until"])
            self.assertEqual(
                set(uses), set(range(2 if mode == "attach" else 1, len(quotes) + 1))
            )
            if mode == "attach":
                self.assertGreaterEqual(len(quotes), 1)
                self.order(
                    r["open"], quotes[0]["asked"], quotes[0]["returned"], r["sent"]
                )
            for index, q in enumerate(quotes, 1):
                self.assertEqual(
                    (q["terms"], q["id"], q["amount"], q["rev"]),
                    (TERMS, index, r["price"], r["rev"]),
                )
                self.order(
                    r["open"],
                    q["asked"],
                    q["start"],
                    q["begin"],
                    q["end"],
                    q["returned"],
                    r["closed"]["start"],
                )
                self.assertLess(q["start"], r["until"])
                if index == 1 and mode == "attach":
                    continue
                linked = uses[index]
                first = min(e["at"] for e in linked)
                self.assertIn(q["asked"] - first, (0, 1))
                if mode == "own":
                    self.assertEqual(len(linked), 1)
                for e in linked:
                    self.assertLess(e["at"], r["until"])
                    self.assertLessEqual(q["returned"], e["atReply"])
                    if mode == "merge":
                        self.assertLessEqual(e["at"], min(x["atReply"] for x in linked))
                    if mode in ("keep100", "keep1000", "attach"):
                        self.assertLess(
                            e["at"] - q["end"], 100 if mode == "keep100" else 1000
                        )
            for a, b in pairwise(quotes):
                self.assertLessEqual(a["returned"], b["start"])
                if mode != "own":
                    self.assertGreaterEqual(
                        b["asked"] - a["end"],
                        {"merge": 0, "keep100": 100, "keep1000": 1000, "attach": 1000}[
                            mode
                        ],
                    )

    def test_8000_decisions_and_exact_http_sizes(self):
        for r in self.rows:
            people = r["readers"]
            self.assertEqual(r["connections"], 100)
            self.assertEqual([x["id"] for x in people], list(range(100)))
            self.assertEqual(sorted(x["connection"] for x in people), list(range(100)))
            edges = {c["connection"]: c for c in r["charges"]}
            self.assertEqual(len(edges), len(r["charges"]))
            msg = {
                "terms": TERMS,
                "rev": r["rev"],
                "html": html(r["price"]),
                "open": r["open"],
                "until": r["until"],
            }
            upfront = r["quotes"][0] if r["mode"] == "attach" else None
            if upfront:
                msg["quote"] = upfront
            for i, x in enumerate(people):
                cap = 95000 + 1000 * (i % 25)
                wait = (
                    (37 * i + 11 * r["case"])
                    % 100
                    * (1300 if r["case"] == 8 else 300)
                    // 99
                )
                self.assertEqual((x["cap"], x["wait"]), (cap, wait))
                self.order(r["sent"], x["received"], x["woke"], x["done"])
                self.assertGreaterEqual(x["woke"] - x["received"], wait - 1)
                valid = cap >= r["price"]
                needs = (
                    valid
                    and x["woke"] < r["until"]
                    and (upfront is None or x["woke"] - upfront["end"] >= 1000)
                )
                e = edges.pop(x["connection"], None)
                self.assertEqual(e is not None, needs)
                self.assertEqual(x["asked"] is not None, needs)
                sent = request_bytes("/next")
                received = response_bytes(msg)
                quote = upfront if valid else None
                if e:
                    self.order(x["woke"], x["asked"], e["at"], e["atReply"], x["done"])
                    quote = (
                        r["quotes"][e["quote"] - 1] if e["quote"] is not None else None
                    )
                    sent += request_bytes(f"/guest/{r['rev']}")
                    received += response_bytes(quote)
                self.assertEqual((x["tx"], x["rx"]), (sent, received))
                self.assertEqual(x["quote"], quote["id"] if quote else None)
                if not valid:
                    status = "high"
                elif x["done"] >= r["until"]:
                    status = "late"
                else:
                    self.assertIsNotNone(quote)
                    self.assertLessEqual(quote["returned"], x["done"])
                    self.assertLess(x["done"] - quote["end"], 1000)
                    status = "ok"
                self.assertEqual(x["status"], status)
            self.assertEqual(edges, {})

    def test_cost_for_demand_and_no_demand(self):
        for m in MODES:
            rows = [r for r in self.rows if r["mode"] == m]
            guests = [x for r in rows for x in r["readers"]]
            statuses = Counter(x["status"] for x in guests)
            self.assertEqual(
                (
                    len(rows),
                    len(guests),
                    statuses["high"],
                    sum(active(r) for r in rows),
                ),
                (16, 1600, 640, 960),
            )
            observed = (
                statuses["ok"],
                statuses["late"],
                sum(len(r["quotes"]) for r in rows),
                sum(len(r["charges"]) for r in rows),
                sum(x["rx"] for x in guests),
                sum(x["tx"] for x in guests),
            )
            self.assertEqual(observed, TOTALS[m])
            quiet = [r for r in rows if r["case"] == 7]
            self.assertEqual(
                [len(r["quotes"]) for r in quiet], [int(m == "attach")] * 2
            )
            self.assertFalse(any(r["charges"] for r in quiet))
        self.assertEqual(
            sum(a["quote"] is None for r in self.rows for a in r["charges"]), 189
        )
        self.assertEqual(sum(len(r["charges"]) for r in self.rows), 3736)
        self.assertEqual(sum(len(r["quotes"]) for r in self.rows), 1180)
        self.assertEqual(
            sum(x["status"] == "ok" for r in self.rows for x in r["readers"]), 4405
        )
