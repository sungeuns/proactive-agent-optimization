"""Replay paired, actual WooCommerce price HTML and Offer fragments offline."""

import hashlib
import json
import re
import subprocess
import sys
from collections import Counter
from copy import deepcopy
from datetime import datetime, time
from html.parser import HTMLParser
from pathlib import Path
from zoneinfo import ZoneInfo

from .woo import runtime

ROOT = runtime.ROOT
HERE = Path(__file__).resolve().parent
OUT = ROOT / "results/measured/catch-renew-markup.json"
PLAN = ROOT / "research/catch-renew-markup-plan.ko.md"
PLAN_PIN = "7b1e61dcdbe36cd259174c46778a459f745f6b614e962186daa955e284afa7f1"
RAW_PIN = "f3aba3b8f351c606d6ed897bf3fccfc260e5896e9b8e9e64bdd9d7bb6bef567d"
PIN = "b4e55d24786dedd6f902e802576ab3260dd97e18cda21585607a4c890e81d03c"
ZONES = ("Asia/Seoul", "UTC", "America/New_York")
NAMES = [f"WX-{n}" for n in range(101, 109)]
HISTORY = "https://offerwatch.invalid/last-regular"
MODES = (
    "all",
    "lower",
    "changed_start",
    "intermediate",
    "marked_html",
    "marked_offer",
    "posthoc_intermediate_offer",
)
SCHEMA = {
    "steps": ["sale_start_sec", "write", "guest"],
    "guest.body": ["sku", "state", "base", "extended"],
    "state": [
        "unit",
        "regular",
        "sale",
        "active",
        "stock",
        "start_sec",
        "end_sec",
        "observation",
    ],
    "observation": ["ms", "regular"],
    "base_and_extended": ["price_html_fragment_index", "offer_fragment_index"],
    "scores": ["hit", "outside", "miss"],
}


def need(ok):
    if not ok:
        raise ValueError("Invalid WooCommerce markup evidence")


def sha(b):
    return hashlib.sha256(b).hexdigest()


def encode(d):
    return (json.dumps(d, separators=(",", ":"), allow_nan=False) + "\n").encode()


def sources():
    need(sha(PLAN.read_bytes()) == PLAN_PIN)
    files = [
        PLAN,
        HERE / "catch_renew_markup.php",
        HERE / "catch_renew_markup_live.py",
        HERE / "catch_renew_markup_run.sh",
        HERE / "catch_renew_saves.php",
        HERE / "woo" / "patch.php",
        HERE / "woo" / "bootstrap.php",
        Path(runtime.__file__),
    ]
    return {
        str(p.relative_to(ROOT)): sha(p.read_bytes()) for p in files
    } | runtime.PACKAGES


def clock(text):
    need(re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d[+-]\d\d:\d\d", text))
    return int(datetime.fromisoformat(text).timestamp())


class Price(HTMLParser):
    """Recognize this fixture's actual bdi nodes, ignoring accessibility duplicates."""

    def __init__(self, html):
        super().__init__()
        self.values = []
        self.bdi = None
        self.sale = False
        self.proof = None
        self.deadline = None
        self.feed(html)
        self.close()
        need(len(self.values) == 1 + int(self.sale))
        self.price = self.values[-1]
        need((self.proof is None) == (self.deadline is None))

    def handle_starttag(self, tag, attrs):
        props = dict(attrs)
        need(len(attrs) == len(props))
        if tag == "bdi":
            need(self.bdi is None)
            self.bdi = ""
        if tag == "ins":
            need(not self.sale)
            self.sale = True
        if tag == "small":
            need(self.proof is None)
            self.proof = [
                int(props["data-observed-ms"]),
                int(props["data-regular-krw"]),
            ]
        if tag == "time":
            need(self.deadline is None)
            self.deadline = clock(props["datetime"])

    def handle_data(self, data):
        if self.bdi is not None:
            self.bdi += data

    def handle_endtag(self, tag):
        if tag == "bdi":
            need(re.fullmatch(r"[1-9]\d{0,2}(,\d{3})*₩", self.bdi))
            self.values.append(int(self.bdi[:-1].replace(",", "")))
            self.bdi = None


def eligible(pair, price, deadline, last, now):
    return bool(
        pair
        and last < pair[0] <= now
        and pair[1] > price
        and deadline
        and now < deadline * 1000
    )


def pair_from(offer):
    if HISTORY not in offer:
        return None
    need(re.fullmatch(r"[1-9]\d*/[1-9]\d*", offer[HISTORY]))
    return list(map(int, offer[HISTORY].split("/")))


def picks(old, middle, current, last, now):
    """Only use guest-side fields. Teacher state is never passed to this function."""
    h, o = Price(current[0]), json.loads(current[1])
    eh, eo = Price(current[2]), json.loads(current[3])
    before = json.loads(old[1])
    mid = Price(middle[0])
    mid_offer = json.loads(middle[1])
    end = clock(eo["validThrough"]) if "validThrough" in eo else None
    return {
        "all": h.sale,
        "lower": h.sale and h.price < Price(old[0]).price,
        "changed_start": bool(
            o.get("validFrom") and o["validFrom"] != before.get("validFrom")
        ),
        "intermediate": h.sale and not mid.sale and h.price < mid.price,
        "marked_html": eh.sale and eligible(eh.proof, eh.price, eh.deadline, last, now),
        "marked_offer": eo["availability"] == "https://schema.org/InStock"
        and eligible(pair_from(eo), int(eo["price"]), end, last, now),
        # Added after the trial. Only the unmodified intermediate and latest Offers.
        "posthoc_intermediate_offer": (
            mid_offer["availability"]
            == o["availability"]
            == "https://schema.org/InStock"
            and len(mid_offer["priceSpecification"]) == 1
            and len(o["priceSpecification"]) == 2
            and mid_offer["price"] == o["priceSpecification"][1]["price"]
            and int(o["price"]) < int(mid_offer["price"])
            and "validThrough" in o
            and now < clock(o["validThrough"]) * 1000
        ),
    }


def check_fragments(record, zone, at):
    sku, state, base, extended = record
    unit, regular, _sale, on, stock, start, end, pair = state
    need(sku in NAMES and regular == 120000 and unit == (95000 if on else 120000))
    h, eh = Price(base[0]), Price(extended[0])
    expected = [regular, unit] if on else [unit]
    need(h.values == eh.values == expected and h.sale == eh.sale == on)
    need(h.proof is None and h.deadline is None)
    offer, extra = json.loads(base[1]), json.loads(extended[1])
    need(HISTORY not in offer and offer["@type"] == "Offer")
    need(
        offer["availability"]
        == "https://schema.org/" + ("InStock" if stock else "OutOfStock")
    )
    need(int(offer["price"]) == unit and offer["priceCurrency"] == "KRW")
    specs = offer["priceSpecification"]
    need([int(spec["price"]) for spec in specs] == list(reversed(expected)))
    need(all(spec["priceCurrency"] == "KRW" for spec in specs))
    if on:
        need(specs[1]["priceType"] == "https://schema.org/ListPrice")
    for key, t in (("validFrom", start), ("validThrough", end)):
        if on and t:
            need(
                offer[key] == datetime.fromtimestamp(t, zone).isoformat()
                and clock(offer[key]) == t
            )
        else:
            need(key not in offer)
    d = offer["priceValidUntil"]
    need(re.fullmatch(r"\d{4}-\d\d-\d\d", d) and specs[0]["validThrough"] == d)
    if on and end:
        need(d == datetime.fromtimestamp(end, zone).date().isoformat())
    expected_pair = pair if on and stock and start and end and pair[0] else None
    need(eh.proof == pair_from(extra) == expected_pair)
    extra.pop(HISTORY, None)
    need(offer == extra and extended[0].startswith(base[0]))
    if expected_pair:
        need(0 < pair[0] <= at and pair[1] == 120000 and eh.deadline == end)
        need(datetime.fromtimestamp(end, zone).isoformat() in extended[0])
    else:
        need(base == extended)
    return [*base, *extended]


def local_end_error(offer, zone):
    day = datetime.fromisoformat(offer["priceValidUntil"]).date()
    return int(datetime.combine(day, time(23, 59, 59), zone).timestamp()) - clock(
        offer["validThrough"]
    )


def audit_shop(shop, zone_name):
    zone = ZoneInfo(zone_name)
    v, steps = shop["versions"], shop["steps"]
    need(
        v["timezone"] == zone_name
        and v["woocommerce"] == "11.4.1"
        and v["wordpress"] == "7.2"
    )
    anchor = shop["anchor"]
    last = anchor * 1000
    proof = {k: [0, 0] for k in NAMES}
    public = []
    stored = []
    ops = ["seed"] + ["normal", "again"] * 3 + ["stockcheck", "negative"]
    for j, ((label, write, guest), op) in enumerate(zip(steps, ops, strict=True)):
        need(
            last
            <= write["start"]
            <= write["end"]
            <= guest["start"]
            <= guest["end"]
            < (anchor + 300) * 1000
        )
        need(
            write["op"] == op
            and guest["op"] == "read"
            and write["orders"] == guest["orders"] == 0
        )
        if j == 0:
            need(label == anchor - 120)
        if j in (2, 4):
            need(last < label * 1000 <= write["start"])
        if j == 6:
            need(label == steps[4][0])
        keys = {1: NAMES[2:7], 3: NAMES[:5], 5: NAMES[2:7], 7: NAMES[:4]}.get(j, NAMES)
        need(write["body"] == keys and [r[0] for r in guest["body"]] == NAMES)
        state = {}
        fragments = {}
        for row in guest["body"]:
            sku, values = row[:2]
            n = int(sku[3:])
            if sku not in keys:
                need(values == stored[-1][sku])
            else:
                mid = op in ("normal", "stockcheck")
                stock = not ((j == 7 and n == 104) or (j == 8 and n == 103))
                if mid and stock:
                    need(
                        write["start"] <= values[7][0] <= write["end"]
                        and values[7][1] == 120000
                    )
                    proof[sku] = values[7]
                start = None if mid else label + 60 * int(j == 8 and n == 101)
                end = (
                    None
                    if mid or (j == 8 and n == 102)
                    else anchor + (300 if n % 2 else 600)
                )
                on = not mid and not (j == 8 and n == 101)
                need(
                    values
                    == [
                        95000 if on else 120000,
                        120000,
                        0 if mid else 95000,
                        on,
                        stock,
                        start,
                        end,
                        proof[sku],
                    ]
                )
            fragments[sku] = check_fragments(row, zone, guest["end"])
            state[sku] = values
        last = guest["end"]
        public.append(fragments)
        stored.append(state)

    def score(index):
        before, mid, cur = public[index - 2 : index + 1]
        target = [
            k
            for k in NAMES
            if stored[index - 1][k][:7] == [120000, 120000, 0, False, True, None, None]
            and stored[index][k][3:5] == [True, True]
            and stored[index][k][6]
        ]
        previous, at = (steps[j][2]["end"] for j in (index - 2, index))
        choices = {k: picks(before[k], mid[k], cur[k], previous, at) for k in NAMES}
        groups = {name: [k for k in NAMES if choices[k][name]] for name in MODES}
        scores = {
            name: [
                len(set(g) & set(target)),
                len(set(g) - set(target)),
                len(set(target) - set(g)),
            ]
            for name, g in groups.items()
        }
        costs = [sum(len(row[i].encode()) for row in cur.values()) for i in range(4)]
        return {
            "target": target,
            "selected": groups,
            "scores": scores,
            "bytes": dict(
                zip(
                    ("html", "offer", "marked_html", "marked_offer"), costs, strict=True
                )
            ),
            "intermediate_html_bytes": sum(
                len(row[0].encode()) for row in mid.values()
            ),
            "intermediate_offer_bytes": sum(
                len(row[1].encode()) for row in mid.values()
            ),
        }

    rounds = [score(i) for i in (2, 4, 6)]
    controls = score(8)
    need(not controls["target"])
    same = [sum(public[4][k][i] == public[6][k][i] for k in NAMES) for i in (0, 1)]
    different = sorted(set(rounds[1]["target"]) ^ set(rounds[2]["target"]))
    offers = [json.loads(public[j][k][1]) for j in (2, 4) for k in NAMES]
    ends = sorted({o["validThrough"] for o in offers})
    dates = sorted({o["priceValidUntil"] for o in offers})
    gap = sorted({local_end_error(o, zone) for o in offers})
    return {
        "rounds": rounds,
        "controls": controls,
        "same_html_offer": same,
        "truth_changed": different,
        "ends": ends,
        "dates": dates,
        "end_of_day_error_s": gap,
        "default_date_no_end": json.loads(public[8][NAMES[1]][1])["priceValidUntil"],
    }


def combine(rows):
    keys = rows[0]["scores"]
    costs = Counter()
    for r in rows:
        costs.update(r["bytes"])
    costs["intermediate_html"] = sum(r["intermediate_html_bytes"] for r in rows)
    costs["intermediate_offer"] = sum(r["intermediate_offer_bytes"] for r in rows)
    return {
        "scores": {
            k: [sum(r["scores"][k][j] for r in rows) for j in range(3)] for k in keys
        },
        "bytes": dict(costs),
    }


def summarize(shops):
    reports = {zone: audit_shop(s, zone) for zone, s in zip(ZONES, shops, strict=True)}
    return {
        "by_zone": reports,
        "primary": combine([r for s in reports.values() for r in s["rounds"][:2]]),
        "same_dates": combine([s["rounds"][2] for s in reports.values()]),
        "controls": combine([s["controls"] for s in reports.values()]),
    }


def indexed(shops, fn):
    copy = deepcopy(shops)
    for shop in copy:
        for _, _, readout in shop["steps"]:
            for record in readout["body"]:
                for pos in (2, 3):
                    record[pos] = [fn(x) for x in record[pos]]
    return copy


def build(shops):
    index = {}
    compact = indexed(shops, lambda x: index.setdefault(x, len(index)))
    return {
        "sources": sources(),
        "schema": SCHEMA,
        "raw_sha256": sha(encode(shops)),
        "shops": compact,
        "fragments": list(index),
        "summary": summarize(shops),
    }


def restore(data):
    return indexed(data["shops"], data["fragments"].__getitem__)


def read():
    raw = OUT.read_bytes()
    need(sha(raw) == PIN)
    data = json.loads(raw)
    restored = restore(data)
    need(data["raw_sha256"] == RAW_PIN and encode(build(restored)) == raw)
    return data


if __name__ == "__main__":
    if sys.argv[1:] == ["--live"]:
        data = json.loads(
            subprocess.check_output(
                ["sh", HERE / "catch_renew_markup_run.sh"], timeout=150
            )
        )
        print(encode(build(data)).decode(), end="")
    else:
        need(not sys.argv[1:])
        d = read()["summary"]
        for k in ("primary", "same_dates", "controls"):
            print(k, d[k])
        for z, r in d["by_zone"].items():
            print(
                z,
                r["ends"],
                r["end_of_day_error_s"],
                r["same_html_offer"],
                r["truth_changed"],
            )
