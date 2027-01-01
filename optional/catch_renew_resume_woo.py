"""Verify the disposable WooCommerce seller export with independent guest carts."""

import argparse
import json
import sys

from tools import offerwatch_renew_gather_updates as updates

from . import catch_renew_resume_woo_capture as capture
from . import catch_renew_shelfstart_woo as wc
from .catch_renew_shelfstart_woo import check, same

PIN = "6437ada54b8b023f65d30da54f122df6143fa3c085b013077dd888d465b95b64"
BAD = (
    "duplicate",
    "zone",
    "sku",
    "id",
    "partial",
    "revision",
    "fee",
    "private",
    "virtual",
    "orders",
    "hidden",
    "end",
)
RACES = ("price", "reserve", "rate")
ZONES = ("04524", "63122")
EXTRAS = tuple(f"EX-{i:02d}" for i in range(1, 25))


def load():
    raw = capture.OUT.read_bytes()
    check(wc.digest(raw) == PIN, "capture changed")
    doc = json.loads(raw, object_pairs_hook=updates.unique)
    same(doc["sources"], capture.sources(), "inputs changed")
    return doc["records"]


def expected(zone, rev, keys, overlap=None):
    shipping = 4000 + int((zone == ZONES[1]) != (rev == 4)) + int(overlap == "rate")
    prices = {}
    for sku in keys:
        price = 97000 if rev == 1 else 96000
        stock = 0 if sku == "OW-H" and rev == 4 else 1
        hold = int(sku == "OW-C" and (rev == 2 or overlap == "reserve"))
        if sku == "OW-B" and rev == 4:
            price = 95000
        if sku == "OW-A" and overlap == "price":
            price = 96001
        if sku in EXTRAS:
            stock = int(sku[3:])
            price = 95000 + stock
        prices[sku] = [price, shipping, 0, stock, hold]
    return prices


def elapsed(x):
    t = x["end"] - x["start"]
    check(type(t) is int and t > 0, "elapsed")
    return t


def printed(x, zone, rev, rows):
    same((x["exit"], x["held"]), (0, False), "success")
    raw = x["csv"].encode()
    observed = updates.catalog(raw)
    same(observed, ("demo", zone, rev, rows), "prices")
    same(list(observed[3]), list(rows), "order")
    elapsed(x)
    return raw


def held(x):
    same(
        [x["exit"], x["held"], x["csv"]], [1, True, ""], "partial or missing rejection"
    )
    elapsed(x)


def compare(batch, one, zone, rev, rows, first):
    check(
        (
            one[-1]["end"] <= batch["start"]
            if first
            else batch["end"] <= one[0]["start"]
        ),
        "order of runs",
    )
    prev = 0
    for (sku, row), p in zip(rows.items(), one, strict=True):
        check(prev <= p["start"], "serial")
        printed(p, zone, rev, {sku: row})
        prev = p["end"]
    return {
        "size": len(rows),
        "serialNs": sum(elapsed(p) for p in one),
        "batchNs": elapsed(batch),
    }


def verify_cart(carts, rows, keys):
    same(list(carts), list(keys), "cart set")
    for k, c in carts.items():
        check(0 < c["started"] <= c["finished"], "guest time")
        u, s, f, q, h = rows[k]
        if q > h:
            oracle = {
                "status": 201,
                "unit": u,
                "shipping": s,
                "fee": f,
                "total": u + s + f,
            }
        else:
            oracle = {"status": 400, "error": wc.HELD if h else wc.OUT}
        same(c, {**oracle, "started": c["started"], "finished": c["finished"]}, "cart")


def assess(record, zone):
    reverse = zone == ZONES[1]
    step = -1 if reverse else 1
    keys = wc.SKU[::step]
    same(record["versions"], wc.VERSIONS, "versions")
    same(record["cli"], "WP-CLI 3.0.1", "CLI")
    same(record["zone"], zone, "region")
    same(record["ids"], wc.IDS, "allow list")
    same(record["close"], [0, 0, 0], "cleanup")
    frames = []
    costs = []
    changes = []
    for i, r in zip(range(1, 5), record["frames"], strict=True):
        same(r["revision"], i, "revision")
        same(r["state"]["counts"], [2, 2, int(i == 2)], "reservation")
        prices = expected(zone, i, keys)
        raw = printed(r["batch"], zone, i, prices)
        verify_cart(r["cart"], prices, keys)
        if i in (2, 3):
            costs.append(
                compare(r["batch"], r["single"], zone, i, prices, (i == 2) != reverse)
            )
        else:
            same(r["single"], None, "control")
        if frames:
            patch = updates.changes(frames[-1], raw)
            head = updates.head(raw, i, i + 1)
            result = updates.merge(frames[-1], patch, head, i)
            same(updates.catalog(result), updates.catalog(raw), "sync")
            changes.append(len(updates.unpack(patch)["changes"]))
        frames.append(raw)
    same(changes, [8, 1, 8], "changed rows")
    try:
        updates.merge(
            frames[0],
            updates.changes(frames[1], frames[2]),
            updates.head(frames[2], 3, 4),
            3,
        )
    except ValueError:
        pass
    else:
        raise ValueError("accepted update without its base")
    same(updates.catalog(frames[2])[3], expected(zone, 3, keys), "fresh table")
    for name, r in zip(RACES, record["races"], strict=True):
        same(r["kind"], name, "test")
        response = r["response"]
        write = r["writer"]
        held(response)
        check(
            write["ready"]
            < response["start"]
            < write["start"]
            < write["finish"]
            < response["end"]
            <= r["retry"]["start"],
            "concurrent write",
        )
        rows = expected(zone, 5, keys, name)
        printed(r["retry"], zone, 5, rows)
        verify_cart(r["cart"], rows, ["OW-A", "OW-C"])
    same(list(record["bad"]), list(BAD), "unsupported")
    for x in record["bad"].values():
        held(x)
    group = record["expanded"]
    ids = group["ids"]
    same(list(ids), wc.SKU + EXTRAS, "extra SKUs")
    check(
        len(set(ids.values())) == 32 and all(ids[k] == v for k, v in wc.IDS.items()),
        "ids",
    )
    rows = expected(zone, 7, list(ids)[::step])
    printed(group["batch"], zone, 7, rows)
    costs.append(compare(group["batch"], group["single"], zone, 7, rows, not reverse))
    return {
        "changes": changes,
        "carts": sum(len(case["cart"]) for case in record["frames"] + record["races"]),
        "denied": len(record["bad"]),
        "overlaps": len(record["races"]),
        "bench": costs,
    }


def compute(records):
    return {zone: assess(case, zone) for case, zone in zip(records, ZONES, strict=True)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--zone", choices=ZONES, default=ZONES[0])
    parser.add_argument("--csv", type=int, choices=range(1, 5))
    args = parser.parse_args()
    records = load()
    doc = compute(records)
    if args.csv:
        frame = records[ZONES.index(args.zone)]["frames"][args.csv - 1]
        sys.stdout.buffer.write(frame["batch"]["csv"].encode())
    else:
        print(json.dumps(doc, separators=(",", ":")))


if __name__ == "__main__":
    main()
