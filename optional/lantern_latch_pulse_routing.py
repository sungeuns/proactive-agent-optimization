"""Private routing of daily price-drop hints on two observed Malaysian retail panels."""

import argparse
import hashlib
import json
from calendar import monthrange
from collections import Counter

from tools.sale_times import require, unique

from . import directory_history as source
from .lantern_flash_panel import MONTHS

OUT = source.ROOT / "results/measured/lantern-latch-pulse-routing.json"
PLAN = source.ROOT / "research/lantern-latch-pulse-routing-plan.ko.md"
PLAN_SHA = "bdf9ec3f00dd7e7b9eacd27e0ae8b72dad142a35a5e62f4c13d5c5e3c6e8b3d6"
PIN = "abeeae7f11957d8ffd44b1383b784cb413b32bbc3c207cdb03b051dc2dfe3d37"
CREDIT = {
    "authors": "KPDN and DOSM, Malaysia",
    "source": "https://data.gov.my/data-catalogue/pricecatcher",
    "license": "https://creativecommons.org/licenses/by/4.0/",
    "months_sha256": MONTHS,
    "changes": "Selected continuous observed unit prices on days 21–30. Simulated local subscriptions, routing and loss. Aggregates only.",
}
WIDTHS = (1, 2, 5, 10)
FIRST, LAST = 21, 30
ARMS = ("broadcast", "watched_drop", "crossing", "two_copies")
LOSS = ("perfect", "independent10", "outage25")
INPUT = (
    "source_rows",
    "enrollment_shops",
    "enrollment_items",
    "complete_items",
    "catalogs",
    "catalog_items",
    "exports",
    "export_rows",
    "comparisons",
    "drop_exports",
    "unchanged_exports",
    "catalog_drops",
    "watched_items",
    "watched_drops",
    "entries",
)
BASE = (
    "watches",
    "watch_updates",
    "with_catalog_drop",
    "with_watched_drop",
    "with_entry",
    "simultaneous",
    "outage_entries",
    "entries",
)
SCORE = (
    "cap_checks",
    "batches",
    "attempts",
    "irrelevant_attempts",
    "lost",
    "arrived",
    "duplicates",
    "wakes",
    "useful",
    "irrelevant",
    "items_checked",
    "timely",
    "missed",
)


def canonical(doc):
    return (json.dumps(doc, sort_keys=True, separators=(",", ":")) + "\n").encode()


def fingerprint(tag, *parts):
    key = "|".join(map(str, ("offerwatch-routing-v1", tag, *parts)))
    return hashlib.sha256(key.encode("ascii")).digest()


def lost(month, seller, width, index, day, copy):
    token = fingerprint("loss", month, seller, width, index, day, copy)
    return int.from_bytes(token[:8], "big") * 10 < 2**64


def collect(stream):
    """Intersect consecutive daily exports. Never carry a price over a gap."""
    shops = {}
    info = dict.fromkeys(INPUT, 0)
    for day, book in enumerate(stream, 1):
        info["source_rows"] += sum(map(len, book.values()))
        if day == FIRST:
            info["enrollment_shops"] = len(book)
            info["enrollment_items"] = sum(map(len, book.values()))
            shops = {
                shop: {sku: [value] for sku, value in products.items()}
                for shop, products in book.items()
            }
        elif FIRST < day <= LAST:
            for shop, products in shops.items():
                today = book.get(shop, {})
                for sku in list(products):
                    if sku not in today:
                        del products[sku]
                    else:
                        products[sku].append(today[sku])
    info["complete_items"] = sum(map(len, shops.values()))
    return info, {
        shop: rows for shop, rows in shops.items() if len(rows) >= max(WIDTHS)
    }


def route(hist, info, month, seller, products):
    """One full observed catalog per shop. Only the private host uses caps."""
    items = sorted(products, key=lambda k: fingerprint("sku", month, seller, k))
    size = len(items)
    watched = size - size % max(WIDTHS)
    paths = [products[k] for k in items]
    caps = [path[0] * 95 // 100 for path in paths[:watched]]
    info["catalogs"] += 1
    info["catalog_items"] += size
    info["watched_items"] += watched
    info["exports"] += LAST - FIRST + 1
    info["export_rows"] += (LAST - FIRST + 1) * size
    info["comparisons"] += (LAST - FIRST) * size
    for i in range(1, LAST - FIRST + 1):
        changes = [row[i] - row[i - 1] for row in paths]
        drops = [delta < 0 for delta in changes]
        hits = [paths[k][i] <= cap < paths[k][i - 1] for k, cap in enumerate(caps)]
        info["unchanged_exports"] += not any(changes)
        info["drop_exports"] += any(drops)
        info["catalog_drops"] += sum(drops)
        info["watched_drops"] += sum(drops[:watched])
        info["entries"] += sum(hits)
        if not any(drops):
            continue
        day = FIRST + i
        for width in WIDTHS:
            for index in range(watched // width):
                p = index * width
                interested = any(drops[p : p + width])
                n = sum(hits[p : p + width])
                # First-attempt loss is paired by watch and day across policies.
                first = lost(month, seller, width, index, day, 1)
                second = bool(n and lost(month, seller, width, index, day, 2))
                hist[width][interested, n, day == 25, first, second] += 1


def tally(stats, width, count, hits, copies, dropped):
    delivered = copies - dropped
    awake = int(delivered > 0)
    stats["batches"] += count
    stats["attempts"] += count * copies
    stats["irrelevant_attempts"] += count * copies * (hits == 0)
    stats["lost"] += count * dropped
    stats["arrived"] += count * delivered
    stats["duplicates"] += count * (delivered - awake)
    stats["wakes"] += count * awake
    stats["useful"] += count * awake * (hits > 0)
    stats["irrelevant"] += count * awake * (hits == 0)
    stats["items_checked"] += count * awake * width
    stats["timely"] += count * hits * awake
    stats["missed"] += count * hits * (not awake)


def summarize(info, width, hist):
    out = dict.fromkeys(BASE, 0)
    out["watches"] = info["watched_items"] // width
    out["watch_updates"] = out["watches"] * (LAST - FIRST)
    out["cases"] = {
        loss: {arm: dict.fromkeys(SCORE, 0) for arm in ARMS} for loss in LOSS
    }
    for arms in out["cases"].values():
        for key in ("crossing", "two_copies"):
            arms[key]["cap_checks"] = info["watched_drops"]
    for (interested, n, outage, first, second), count in hist.items():
        require(0 <= n <= width and (not n or interested))
        out["with_catalog_drop"] += count
        out["with_watched_drop"] += count * interested
        out["with_entry"] += count * (n > 0)
        out["simultaneous"] += count * (n > 1)
        out["outage_entries"] += count * n * outage
        out["entries"] += count * n
        for arm in ARMS:
            if arm == "watched_drop" and not interested:
                continue
            if arm in ("crossing", "two_copies") and not n:
                continue
            copies = 2 if arm == "two_copies" else 1
            dropped = first + second * (copies == 2)
            for case, failed in (
                ("perfect", 0),
                ("independent10", dropped),
                ("outage25", outage * copies),
            ):
                tally(out["cases"][case][arm], width, count, n, copies, failed)
    return out


def analyze(month, stream):
    info, shops = collect(stream)
    hist = {width: Counter() for width in WIDTHS}
    for shop, products in shops.items():
        route(hist, info, month, shop, products)
    return {
        "input": info,
        "widths": {str(w): summarize(info, w, hist[w]) for w in WIDTHS},
    }


def combined(rows):
    # Month-level counts add. Overlapping stores are distinct store-months.
    if type(rows[0]) is int:
        return sum(rows)
    return {k: combined([r[k] for r in rows]) for k in rows[0]}


def report():
    panels = {
        month: analyze(
            month,
            source.daily(month, digest, monthrange(*map(int, month.split("-")))[1]),
        )
        for month, digest in MONTHS.items()
    }
    return {
        "credit": CREDIT,
        "plan_sha256": PLAN_SHA,
        "months": panels,
        "pooled": combined(list(panels.values())),
    }


def counts(record, fields):
    require(set(record) == set(fields))
    require(all(type(v) is int and v >= 0 for v in record.values()))


def check_scores(stats, info, row, width, case, arm):
    counts(stats, SCORE)
    copies = 2 if arm == "two_copies" else 1
    private = arm in ("crossing", "two_copies")
    batches = {
        "broadcast": row["with_catalog_drop"],
        "watched_drop": row["with_watched_drop"],
    }.get(arm, row["with_entry"])
    require(stats["batches"] == batches)
    require(stats["cap_checks"] == (info["watched_drops"] if private else 0))
    require(stats["attempts"] == copies * batches == stats["lost"] + stats["arrived"])
    require(stats["irrelevant_attempts"] == copies * (batches - row["with_entry"]))
    require(stats["arrived"] == stats["duplicates"] + stats["wakes"])
    require(stats["wakes"] == stats["useful"] + stats["irrelevant"] <= batches)
    require(stats["duplicates"] <= (copies - 1) * stats["wakes"])
    require(stats["irrelevant"] <= batches - row["with_entry"])
    require(stats["items_checked"] == width * stats["wakes"])
    require(stats["timely"] + stats["missed"] == row["entries"])
    require(stats["useful"] <= stats["timely"] <= width * stats["useful"])
    failed = row["with_entry"] - stats["useful"]
    require(0 <= failed <= stats["missed"] <= width * failed)
    if case == "perfect":
        require(stats["lost"] == stats["missed"] == 0)
    elif case == "outage25":
        require(stats["missed"] == row["outage_entries"])


def check_panel(data):
    require(set(data) == {"input", "widths"})
    info = data["input"]
    counts(info, INPUT)
    require(info["source_rows"] >= info["export_rows"] >= info["catalog_items"])
    require(info["enrollment_shops"] >= info["catalogs"] > 0)
    require(
        info["enrollment_items"]
        >= info["complete_items"]
        >= info["catalog_items"]
        >= info["watched_items"]
        >= 10 * info["catalogs"]
    )
    require(info["catalog_items"] - info["watched_items"] <= 9 * info["catalogs"])
    require(info["exports"] == info["catalogs"] * (LAST - FIRST + 1))
    require(
        info["drop_exports"] + info["unchanged_exports"]
        <= info["exports"] - info["catalogs"]
    )
    require(info["export_rows"] == info["comparisons"] + info["catalog_items"])
    require(info["comparisons"] == info["catalog_items"] * (LAST - FIRST))
    require(
        info["comparisons"]
        >= info["catalog_drops"]
        >= info["watched_drops"]
        >= info["entries"]
    )
    require(set(data["widths"]) == set(map(str, WIDTHS)))
    for w, row in data["widths"].items():
        width = int(w)
        require(set(row) == set(BASE) | {"cases"})
        counts({k: row[k] for k in BASE}, BASE)
        require(row["watches"] * width == info["watched_items"])
        require(row["watch_updates"] == row["watches"] * (LAST - FIRST))
        require(
            row["watch_updates"]
            >= row["with_catalog_drop"]
            >= row["with_watched_drop"]
            >= row["with_entry"]
        )
        require(
            row["with_watched_drop"]
            <= info["watched_drops"]
            <= row["with_watched_drop"] * width
        )
        require(
            row["with_entry"] + row["simultaneous"] <= row["entries"] == info["entries"]
        )
        require(row["entries"] <= row["with_entry"] + (width - 1) * row["simultaneous"])
        require(row["outage_entries"] == data["widths"]["1"]["outage_entries"])
        require(
            row["with_catalog_drop"] * width == data["widths"]["1"]["with_catalog_drop"]
        )
        require(set(row["cases"]) == set(LOSS))
        for case, arms in row["cases"].items():
            require(set(arms) == set(ARMS))
            for arm, stats in arms.items():
                check_scores(stats, info, row, width, case, arm)
            broad, selected, exact, two = (arms[key] for key in ARMS)
            require(broad["wakes"] >= selected["wakes"] >= exact["wakes"])
            for key in ("useful", "timely"):
                require(broad[key] == selected[key] == exact[key] <= two[key])
                if case != "independent10":
                    require(exact[key] == two[key])


def validate(doc):
    require(set(doc) == {"credit", "plan_sha256", "months", "pooled"})
    require(
        doc["plan_sha256"] == PLAN_SHA == hashlib.sha256(PLAN.read_bytes()).hexdigest()
    )
    require(doc["credit"] == CREDIT and doc["months"].keys() == MONTHS.keys())
    for data in doc["months"].values():
        check_panel(data)
    require(doc["pooled"] == combined(list(doc["months"].values())))
    check_panel(doc["pooled"])
    return doc


def read():
    raw = OUT.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == PIN)
    doc = json.loads(raw, object_pairs_hook=unique)
    require(canonical(doc) == raw)
    return validate(doc)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    saved = read()
    if args.replay:
        require(canonical(report()) == canonical(saved))
    for w in WIDTHS:
        row = saved["pooled"]["widths"][str(w)]
        for case in LOSS:
            print(
                w,
                case,
                "entries",
                row["entries"],
                "attempts/timely by policy",
                *(
                    f"{k} {row['cases'][case][k]['attempts']}/{row['cases'][case][k]['timely']}"
                    for k in ARMS
                ),
            )
