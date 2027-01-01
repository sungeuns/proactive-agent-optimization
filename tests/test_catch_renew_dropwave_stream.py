"""Independently reconstruct HTTP/2 decisions and NDJSON bodies. No JS or live shop."""

import hashlib
import json
import unittest
from collections import Counter
from itertools import pairwise
from pathlib import Path
from statistics import median

ROOT = Path(__file__).resolve().parents[1]
STREAM = "9a1ed428d4c9ac8bfe66b91df0196dbd438205b6d72c6f61dda831a103ff5f8c"
WIRE = "8c2bdd5d761ca2d20399dd53ee0c717e3d66045f93bc6cdf617bf42b770ccca7"
TERMS = "Lab/OW-D/1/KRW/guest-virtual-no-extras"
MODES = ("keep1000", "attach", "wave")
SHAPES = ("html", "number", "html-short", "number-short")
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
# Successful, late, cart calls, guest requests, tx, rx, minimum/median/maximum/sum age.
LIVE = {
    "keep1000": (920, 40, 16, 920, 134242, 705510, 0, 147.5, 985, 175046),
    "attach": (916, 44, 18, 48, 116208, 766456, 1, 166, 993, 189319),
    "wave": (924, 36, 16, 92, 117116, 753251, 0, 149, 987, 177529),
}
# Each row contains body bytes and observed HTTP/2 bytes read for the four encodings.
SIZES = {
    "keep1000": (
        (539022, 696908),
        (283022, 440862),
        (459994, 617834),
        (203994, 361880),
    ),
    "attach": ((626696, 765352), (370696, 509352), (483764, 622420), (227764, 366420)),
    "wave": ((597778, 750002), (341778, 494002), (469558, 621782), (213558, 365782)),
}


def pinned(study, digest):
    raw = (ROOT / f"results/measured/catch-renew-dropwave-{study}.json").read_bytes()
    if hashlib.sha256(raw).hexdigest() != digest:
        raise ValueError("archive hash")
    return json.loads(raw)


def price_html(amount):
    return (
        '<span class="woocommerce-Price-amount amount"><bdi><span class="woocommerce-Price-currencySymbol" '
        f'translate="no" dir="auto">&#8361;</span>{amount:,}</bdi></span>'
    )


def length(obj):
    return len(json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode()) + 1


def body(r, x, shape):
    def receipt(ident):
        if ident is None:
            return None
        q = r["quotes"][ident - 1]
        if shape.endswith("-short"):
            return [q["rev"], ident, q["amount"], q["end"] - r["open"]]
        return {k: q[k] for k in ("terms", "rev", "id", "amount", "end")}

    offer = {"terms": TERMS, "rev": r["rev"], "open": r["open"], "until": r["until"]}
    if shape.startswith("html"):
        offer["html"] = price_html(r["price"])
    else:
        offer["amount"] = r["price"]
    if r["mode"] == "attach":
        offer["quote"] = receipt(1)
    size = length(offer)
    if x["pushAt"] is not None:
        size += length(receipt(1))
    if x["asked"] is not None:
        size += length(receipt(x["quote"]))
    return size


class DropWaveStream(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.stream = pinned("stream", STREAM)
        cls.wire = pinned("wire", WIRE)
        cls.runs = cls.stream["runs"]

    def order(self, *times):
        self.assertTrue(all(type(t) is int and t > 0 for t in times))
        self.assertEqual(list(times), sorted(times))

    def test_plan_carts_and_issuance(self):
        self.assertEqual(len(self.runs), 48)
        self.assertEqual(len(self.stream["boot"]), 2)
        previous = 1
        for i, r in enumerate(self.runs):
            shop = 1 + i // 24
            if i % 24 == 0:
                boot = self.stream["boot"][shop - 1]
                item = boot["initial"]
                self.order(
                    previous, boot["before"], boot["ready"], item["begin"], item["end"]
                )
                self.assertEqual(
                    (item["amount"], item["html"]), (120000, price_html(120000))
                )
                previous = item["end"]
            case, shift = divmod(i if shop == 1 else 47 - i, 3)
            price, duration, n = CASES[case]
            mode = MODES[(case + shift) % 3]
            self.assertEqual(
                (r["shop"], r["case"], r["rev"], r["mode"]),
                (shop, case + 1, i + 1, mode),
            )
            self.assertEqual(
                (r["price"], r["duration"], r["until"] - r["open"]),
                (price, duration, duration),
            )
            self.assertEqual(sum(p["cap"] >= price for p in r["readers"]), n)
            for key, value in (("saved", price), ("closed", 120000)):
                item = r[key]
                self.assertEqual(
                    (item["amount"], item["html"]), (value, price_html(value))
                )
                self.order(item["start"], item["begin"], item["end"], item["returned"])
            self.order(
                previous,
                r["saved"]["start"],
                r["saved"]["returned"],
                r["open"],
                r["sent"],
                r["until"],
                r["closed"]["start"],
            )
            previous = max(
                r["closed"]["returned"], max(x["finished"] for x in r["readers"])
            )
            quotes = r["quotes"]
            self.assertEqual(
                len(quotes), 2 if case == 7 else int(n > 0 or mode == "attach")
            )
            self.assertEqual(r["issued"] is not None, mode == "wave" and n > 0)
            if r["issued"] is not None:
                self.order(r["sent"], quotes[0]["returned"], r["issued"], r["until"])
            if mode == "attach":
                self.order(r["open"], quotes[0]["returned"], r["sent"])
            for j, q in enumerate(quotes, 1):
                self.assertEqual(
                    (q["id"], q["terms"], q["rev"], q["amount"]),
                    (j, TERMS, i + 1, price),
                )
                self.order(
                    r["open"],
                    q["asked"],
                    q["start"],
                    q["begin"],
                    q["end"],
                    q["returned"],
                    r["until"],
                )
                if mode != "attach" or j != 1:
                    self.assertEqual(
                        q["asked"],
                        min(a["at"] for a in r["charges"] if a["quote"] == j),
                    )
            for a, b in pairwise(quotes):
                self.assertGreaterEqual(b["asked"] - a["end"], 1000)

    def test_all_readers_dedup_and_age(self):
        dispatch = Counter()
        for r in self.runs:
            readers = r["readers"]
            mode = r["mode"]
            self.assertEqual(r["connections"], 100)
            self.assertEqual([x["id"] for x in readers], list(range(100)))
            self.assertEqual(sorted(x["connection"] for x in readers), list(range(100)))
            charges = {q["connection"]: q for q in r["charges"]}
            self.assertEqual(len(charges), len(r["charges"]))
            for i, x in enumerate(readers):
                wait = (
                    (37 * i + 11 * r["case"])
                    % 100
                    * (1300 if r["case"] == 8 else 300)
                    // 99
                )
                cap = 95000 + 1000 * (i % 25)
                self.assertEqual((x["cap"], x["wait"]), (cap, wait))
                self.order(
                    r["sent"], x["received"], x["woke"], x["done"], x["finished"]
                )
                self.assertGreaterEqual(x["woke"] - x["received"], wait - 1)
                eligible = cap >= r["price"]
                pushed = x["pushAt"] is not None
                self.assertEqual(pushed, r["issued"] is not None)
                if pushed:
                    self.order(r["issued"], x["pushAt"], x["finished"])
                    self.assertLessEqual(x["received"], x["pushAt"])
                    dispatch["push"] += 1
                    dispatch["ignored"] += int(not eligible)
                if mode == "attach":
                    dispatch["attached"] += 1
                have = mode == "attach" or (pushed and x["pushAt"] <= x["woke"])
                fresh = have and x["woke"] - r["quotes"][0]["end"] < 1000
                need = eligible and x["woke"] < r["until"] and not fresh
                a = charges.pop(x["connection"], None)
                self.assertEqual((x["asked"] is not None, a is not None), (need, need))
                chosen = 1 if eligible and have else None
                if a:
                    self.order(x["woke"], x["asked"], a["at"], a["atReply"], x["done"])
                    chosen = a["quote"]
                    self.assertIn(chosen, (1, 2))
                    q = r["quotes"][chosen - 1]
                    self.order(q["returned"], a["atReply"])
                    self.assertLess(a["at"] - q["end"], 1000)
                    if pushed:
                        dispatch["refresh" if have else "inflight"] += 1
                self.assertEqual(x["quote"], chosen)
                if not eligible:
                    expected = "high"
                elif x["done"] >= r["until"]:
                    expected = "late"
                else:
                    self.assertIsNotNone(chosen)
                    q = r["quotes"][chosen - 1]
                    self.order(q["returned"], x["done"])
                    self.assertLess(x["done"] - q["end"], 1000)
                    expected = "ok"
                self.assertEqual(x["status"], expected)
                # For the pinned Node build the HTTP/2 header and frame overhead has
                # two observed sizes on followup, depending on header compression.
                self.assertEqual(x["tx"], 72 + int(need) * (19 + len(str(r["rev"]))))
                extra = x["rx"] - body(r, x, "html") - 86 - 9 * int(mode == "wave")
                self.assertIn(extra, (22, 45) if need else (0,))
            self.assertFalse(charges)
        self.assertEqual(
            dispatch,
            Counter(push=1400, attached=1600, ignored=440, inflight=46, refresh=46),
        )

    def test_stream_totals(self):
        for mode in MODES:
            rows = [r for r in self.runs if r["mode"] == mode]
            readers = [x for r in rows for x in r["readers"]]
            ages = [
                x["done"] - r["quotes"][x["quote"] - 1]["end"]
                for r in rows
                for x in r["readers"]
                if x["status"] == "ok"
            ]
            stats = Counter(x["status"] for x in readers)
            self.assertEqual((len(rows), len(readers), stats["high"]), (16, 1600, 640))
            self.assertEqual(
                (
                    stats["ok"],
                    stats["late"],
                    sum(len(r["quotes"]) for r in rows),
                    sum(len(r["charges"]) for r in rows),
                    sum(x["tx"] for x in readers),
                    sum(x["rx"] for x in readers),
                    min(ages),
                    median(ages),
                    max(ages),
                    sum(ages),
                ),
                LIVE[mode],
            )

    def test_all_four_representations(self):
        self.assertEqual(self.wire["node"], self.stream["node"])
        self.assertEqual(
            self.wire["source"]["results/measured/catch-renew-dropwave-stream.json"],
            STREAM,
        )
        self.assertEqual(len(self.wire["rows"]), 192)
        total = Counter()
        for i, z in enumerate(self.wire["rows"]):
            r = self.runs[i // 4]
            shape = SHAPES[i % 4]
            readers = r["readers"]
            stats = (
                shape,
                r["mode"],
                r["rev"],
                len(readers),
                sum(body(r, x, shape) for x in readers),
                sum(x["tx"] for x in readers),
                sum(x["status"] == "ok" for x in readers),
                len(r["charges"]),
            )
            self.assertEqual(
                tuple(
                    z[k]
                    for k in (
                        "shape",
                        "mode",
                        "rev",
                        "count",
                        "body",
                        "tx",
                        "hits",
                        "requests",
                    )
                ),
                stats,
            )
            overhead = (
                z["rx"]
                - z["body"]
                - 86 * len(readers)
                - 9 * sum(x["pushAt"] is not None for x in readers)
            )
            extra, rest = divmod(overhead - 22 * z["requests"], 23)
            self.assertEqual(rest, 0)
            self.assertTrue(0 <= extra <= z["requests"])
            for key in ("body", "rx"):
                total[r["mode"], shape, key] += z[key]
        for mode in MODES:
            self.assertEqual(
                tuple((total[mode, s, "body"], total[mode, s, "rx"]) for s in SHAPES),
                SIZES[mode],
            )
