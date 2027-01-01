"""Compare complete histories with seller-side quantity and price evidence."""

import gzip
import sys
from collections import Counter

from tools import offerwatch_renew_lotkeep_cost as cost

from . import catch_renew_lotkeep as screen
from . import catch_renew_lotsync as corpus
from .catch_renew_lotkeep_kit import SCOPE
from .catch_renew_readycast import exact, need, old

k = cost.k
OUT = screen.OUT.with_name("catch-renew-lotkeep-cost.json")


def packed(item):
    raw = k.encode(item)
    return [len(raw), len(gzip.compress(raw, compresslevel=9, mtime=0))]


def replay(rows):
    publisher = k.create(SCOPE)
    book = None
    trail = []
    for row in rows:
        r = row["store"]
        packet = k.publish(
            publisher, {"local": r["seller"], "observed": r["after"] // 1000}
        )
        book = cost.advance(SCOPE, book, packet)
        trail.append(book)
    return trail


def audit(rows):
    books = replay(rows)
    table = [b["head"]["current"] for b in books]
    all_rows = Counter()
    market = Counter()
    sizes = []
    for i, code in enumerate(k.PAIRS):
        a, b = map(int, code)
        low = (a + b) * 96000
        high = (a + b) * 97000
        for cap in [low - 1, low, high - 1, high]:
            states = [
                k.sync.lot.choose(v["menu"], SCOPE["skus"], a, b, 4000, cap + 4000)[
                    "verdict"
                ]
                == "possible"
                for v in table
            ]
            measured = code == "21" and cap == 288000
            if measured:
                exact(states, [s["store"]["carts"][0]["cart"] == 292000 for s in rows])
            for end in range(1, len(states)):
                if not states[end]:
                    continue
                last_bad = False
                for start in range(end - 1, -1, -1):
                    if not states[start]:
                        last_bad = True
                        continue
                    before = table[start]["seq"]
                    quantity = books[end]["head"]["lastShort"][i] > before
                    predicted = cost.interrupted(books[end], before, i, cap)
                    exact(predicted, last_bad)
                    need(not quantity or last_bad)
                    for counter in (all_rows, market) if measured else (all_rows,):
                        counter["both"] += 1
                        counter["returns"] += last_bad
                        counter["quantity"] += quantity
                        counter["extra"] += last_bad and not quantity
    distinct = [
        v
        for i, v in enumerate(table)
        if i == len(table) - 1 or table[i + 1]["seq"] != v["seq"]
    ]
    final = books[-1]
    need(len(distinct) == table[-1]["seq"])
    for n in (2, 4, 16, 64, len(distinct)):
        sizes.append(
            {
                "events": n,
                "whole": packed(distinct[-n:]),
                "quantity": packed(final["head"]),
                "cost": packed(final),
            }
        )
    return {
        "all": dict(all_rows),
        "watched": dict(market),
        "sizes": sizes,
        "maxPoints": max(len(m) for book in books for m in book["costs"]),
    }


def compare(doc):
    rows = doc["rows"]
    results = Counter()
    for j in range(0, len(rows), 4):
        initial, middle, back, _ = rows[j : j + 4]
        books = replay(rows[j : j + 4])
        was = initial["store"]["carts"][0]["cart"] == 292000
        now = back["store"]["carts"][0]["cart"] == 292000
        needed = now and not (was and middle["store"]["carts"][0]["cart"] == 292000)
        prediction = now and (not was or cost.interrupted(books[2], 1, 2, 288000))
        marker = bool(back["reading"]["changed"])
        results["expected"] += needed
        results["marked"] += marker
        results["cost"] += prediction
        results["false"] += prediction and not needed
        results["miss"] += not prediction and needed
        if marker != prediction:
            exact(back["step"][0], "priceGap")
        if prediction != needed:
            exact(back["step"][0], "foreign")
    return dict(results)


def report():
    return {
        key: {
            "paired": audit(corpus.load(key)["rows"]),
            "scenes": compare(screen.load(key)),
        }
        for key in ("first", "repeat")
    }


if __name__ == "__main__":
    data = report()
    raw = old.lab.canonical(data)
    if sys.argv[1:] == ["--write"]:
        with OUT.open("xb") as f:
            f.write(raw)
    need(OUT.read_bytes() == raw)
    print(data)
