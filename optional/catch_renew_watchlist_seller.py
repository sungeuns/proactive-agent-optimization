"""Offline checks for the Watchlist seller measurements. No PHP or store needed."""

import json
from hashlib import sha256
from unittest.mock import patch

from . import catch_renew_watchlist_seller_live as lab

OUT = lab.ROOT / "results/catch-renew-watchlist-seller.json"
TRACE = OUT.parent / "measured" / OUT.name
PIN = "2a516a4ebf58337e55f06cb64faff136de5b610a1ef766be790e0c3265728101"
EMPTY = {
    "unconfigured",
    "empty",
    "text",
    "flag",
    "duplicate",
    "zero",
    "high",
    "map",
    "overflow",
    "unknown",
    "priceFilter",
    "currencyFilter",
    "feeFilter",
    "tax",
    "coupons",
    "repeatedSku",
}
VIRTUAL = {
    "backorder",
    "hidden",
    "draft",
    "private",
    "protected",
    "taxable",
    "badSku",
    "fraction",
    "tooLarge",
    "rateFilter",
    "shippingOff",
    "legacy",
    "pickup",
    "formula",
    "zeroCost",
    "fractionalCost",
    "overflowCost",
    "shippingTax",
    "classCost",
    "noClassCost",
    "blankTitle",
    "free",
    "postcode",
    "country",
    "default",
    "extra",
}
GRID = {f"grid{cost}": cost for cost in range(500, 10501, 500)}
need = lab.need


def same(actual, expected):
    need(json.dumps(actual, sort_keys=True) == json.dumps(expected, sort_keys=True))


def replay(doc):
    """Recreate the sequence of requested changes with the original two time anchors."""
    events = iter(doc["events"].items())

    def run(role, **kwargs):
        if role == "versions":
            return doc["version"]
        if kwargs["op"] == "seed":
            return doc["ids"]
        if kwargs["op"] == "activate":
            return {"digest": sha256(lab.PLUGIN.read_bytes()).hexdigest()}
        key, row = next(events, (None, None))
        need(key is not None)
        same(row["input"], kwargs)
        return row

    with patch.object(lab, "time") as clock, patch.object(lab, "stamp"):
        clock.time.side_effect = [doc["future"] - 7200, doc["start"] - 3]
        same(lab.measure(run), doc)
        need(next(events, None) is None)


def item(ids, index, *, price=120000, fee=5000, available=True, dates=None):
    terms = [95000, *dates] if dates else [None] * 3
    return [
        ids[index - 1],
        f"WL-{index:03d}",
        120000,
        price,
        0 if index == 2 else fee,
        available,
        *terms,
    ]


def expected(doc, key):
    ids = doc["ids"]
    start, end, future = doc["start"], doc["end"], doc["future"]
    if key in EMPTY:
        return []
    if key == "limit":
        return [item(ids, i) for i in range(1, 101)]
    if key in ("one", "query"):
        return [item(ids, 1)]
    virtual = item(ids, 2, available=key != "stockFilter")
    if key in VIRTUAL:
        return [virtual]
    dates = {
        "reserved": (future, future + 240),
        "shortened": (future, future + 120),
        "postponed": (future + 60, future + 240),
    }.get(key)
    if key in ("planned", "pending", "started", "live", "last"):
        dates = (start, end)
    grid = key in GRID or key in {"gridStart", "gridReset"}
    if grid:
        dates = (start, future)
    fee = GRID.get(key, 5000)
    if key in {"raise", "raiseNative"}:
        fee = 8000
    if key in {"drop", "dropNative"}:
        fee = 3000
    discounted = grid or key in (
        "noDates",
        "pending",
        "started",
        "live",
        "last",
        "edge",
    )
    return [
        item(
            ids,
            1,
            price=95000 if discounted else 120000,
            fee=fee,
            available=key not in {"sold", "stockFilter"},
            dates=dates,
        ),
        virtual,
    ]


def compare(events, fixed=5000):
    """Equal-weight boundary grid, one hypothetical decision per fee and ceiling."""
    counts = {"decisions": 0, "aboveBudget": 0, "missed": 0}
    for key in GRID:
        event = events[key]
        row = event["body"]["items"][0]
        actual = 95000 + event["nativeFee"]
        prediction = row[3] + (row[4] if fixed is None else fixed)
        for cap in range(95500, 105001, 500):
            counts["decisions"] += 1
            counts["aboveBudget"] += int(prediction <= cap < actual)
            counts["missed"] += int(actual <= cap < prediction)
    return counts


def verify(doc):
    replay(doc)
    ids = doc["ids"]
    need(len(ids) == 100 and ids == sorted(set(ids)))
    need(all(type(x) is int and 0 < x <= 2147483647 for x in ids))
    need(doc["version"]["woocommerce"] == "11.4.1")
    events = doc["events"]
    earlier = 0
    comparisons = 0
    schedules = 0
    for key, event in events.items():
        need(earlier <= event["at"] <= event["done"])
        earlier = event["done"]
        same(event["customerTableQueries"], 0)
        if key == "beforeActivation":
            need(event["status"] == 404 and event["body"] is None)
            continue
        need(
            event["status"] == 200 and event["cache"] == "private, no-store, max-age=0"
        )
        body = event["body"]
        need(
            type(body["at"]) is int
            and event["at"] // 1000 <= body["at"] <= event["done"] // 1000
        )
        rows = expected(doc, key)
        same(body, {"v": 1, "at": body["at"], "items": rows})
        if event["input"]["op"] == "rate":
            same(event["nativeFee"], rows[0][4])
            comparisons += 1
        if not rows or rows[0][0] != ids[0]:
            continue
        row = rows[0]
        info = event["record"]
        same(info["price"], str(row[3]))
        same(info["cost"], str(row[4]))
        same(info["isInStock"], row[5])
        if row[6] is not None:
            same([info["sale"], info["from"], info["to"]], [str(row[6]), *row[7:]])
            need(row[7] < row[8] and body["at"] < row[8])
            schedules += 1
    start, end = doc["start"], doc["end"]
    need(events["planned"]["done"] < start * 1000)
    clocks = {
        "pending": start,
        "started": start + 1,
        "last": end - 1,
        "edge": end,
        "lag": end + 1,
    }
    prices = {}
    for key, second in clocks.items():
        e = events[key]
        need(second * 1000 <= e["at"] <= e["done"] < (second + 1) * 1000)
        stored = e["record"]["stored"]
        same(stored, "120000" if key == "pending" else "95000")
        prices[key] = [int(stored), e["body"]["items"][0][3]]
    need(events["ended"]["record"]["stored"] == "120000")
    same(events["sold"]["record"]["stock"], "outofstock")
    same(events["restocked"]["record"]["stock"], "instock")
    return {
        "observed": {
            "requests": len(events),
            "noRows": len(EMPTY),
            "virtualOnly": len(VIRTUAL),
            "maxProducts": len(ids),
            "withDates": schedules,
            "nativeFeeChecks": comparisons,
            "storedAndPublicKRW": prices,
        },
        "modeledBudgetGrid": {
            "fixed5000": compare(events),
            "watchlist": compare(events, None),
        },
    }


def study():
    raw = TRACE.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    return {"traceSha256": PIN, **verify(json.loads(raw))}


def check():
    result = study()
    same(result, json.loads(OUT.read_bytes()))
    return result


if __name__ == "__main__":
    print("Watchlist seller", check())
