"""Verify the isolated shop traces; compare merchant packets with independent guest carts."""

import argparse
import csv
import io
import json
import sys
from collections import Counter
from hashlib import sha256
from itertools import combinations, pairwise, product

from tools import offerwatch_renew_livecross_replay as replay
from tools import offerwatch_renew_livecross_window as packet

from . import catch_renew_livecross_store_capture as capture
from . import catch_renew_livecross_store_return as extra
from .catch_renew_livecross_store_cases import CAP, CASES, IDS, ZONES

PIN = "06fa137cb8942bac541c0b63cc32ec7a8177477c3ccb0ff09e2a9951779b9578"
SUPPLEMENT = "24d69dba870b92efd858886e1f298b6b697999284cdb207d4321e1e564c82664"
WAKE = [i for i, row in enumerate(CASES, 1) if row[-1]]
METHODS = ("parent", "variant", "identity", "feeOnly", "stockOnly", "seller")
ERRORS = {
    "held": "woocommerce_rest_product_partially_out_of_stock",
    "out": "woocommerce_rest_product_out_of_stock",
}


def need(ok, message):
    if not ok:
        raise ValueError(message)


def same(actual, expected, message):
    def wire(doc):
        return json.dumps(doc, sort_keys=True, separators=(",", ":"), allow_nan=False)

    need(wire(actual) == wire(expected), message)


def read():
    raw = capture.OUT.read_bytes()
    need(sha256(raw).hexdigest() == PIN, "Store evidence changed")
    return json.loads(raw)


def after(op, t):
    need(
        set(op) == {"start", "end", "data"}
        and type(op["start"]) is int
        and type(op["end"]) is int
        and t < op["start"] < op["end"],
        "Unordered operation",
    )
    return op["data"]


def receipt(doc, sku, ids, price, shipping, flag, updated):
    need(
        type(doc["started"]) is int
        and type(doc["finished"]) is int
        and updated <= doc["started"] <= doc["finished"],
        "cart time",
    )
    times = {"started": doc["started"], "finished": doc["finished"]}
    if sku == "OW-Q" and flag in ERRORS:
        same(doc, dict(times, status=400, error=ERRORS[flag]), "cart rejection")
        return None
    fee = int(sku == "OW-Q" and flag == "fee")
    size = IDS[sku] if flag != "swap" else IDS["OW-Q" if sku == "OW-S" else "OW-S"]
    variation = [
        {"raw_attribute": "attribute_size", "attribute": "size", "value": size}
    ]
    same(
        doc,
        dict(
            times,
            status=201,
            sku=sku,
            id=ids[sku],
            variation=variation,
            unit=price,
            shipping=shipping,
            fee=fee,
            total=price + shipping + fee,
        ),
        "cart identity or amount",
    )
    return doc["total"] if doc["variation"][0]["value"] == IDS[sku] else None


def feed(doc, ids, units, flag):
    need(
        set(doc) == {"api", "rates", "seller"}
        and set(doc["api"]) == set(ids)
        and set(doc["seller"]) == set(IDS),
        "product set",
    )
    same(
        doc["rates"], {"04524": 4000 + int(flag == "freight"), "63122": 4001}, "postage"
    )
    option = {}
    for sku, unit in units.items():
        q = sku == "OW-Q"
        option[sku] = ("single" if q else "queen") if flag == "swap" else IDS[sku]
        same(
            doc["api"][sku],
            {
                "id": ids[sku],
                "parent": ids["OW-BED"],
                "sku": sku,
                "type": "variation",
                "unit": unit,
                "variation": "size: " + option[sku],
                "variations": [],
                "is_in_stock": not (q and flag == "out"),
                "is_purchasable": True,
                "is_on_backorder": False,
            },
            "public variation",
        )
        seller = doc["seller"][sku]
        fee = int(q and flag == "fee")
        match = option[sku] == IDS[sku]
        free = int(not (q and flag in ERRORS))
        quote = {
            zip_: unit + s + fee if match and free else None
            for zip_, s in doc["rates"].items()
        }
        same(
            seller,
            {"quote": quote, "match": match, "free": free, "fee": fee},
            "merchant totals",
        )
    parent = doc["api"]["OW-BED"]
    options = sorted(parent["variations"], key=lambda item: item["id"])
    same(
        options,
        sorted(
            [
                {"id": ids[sku], "attributes": [{"name": "size", "value": term}]}
                for sku, term in option.items()
            ],
            key=lambda item: item["id"],
        ),
        "parent options",
    )
    same(
        parent,
        {
            "id": ids["OW-BED"],
            "parent": 0,
            "sku": "OW-BED",
            "type": "variable",
            "unit": min(units.values()),
            "variation": "",
            "variations": parent["variations"],
            "is_purchasable": True,
            "is_in_stock": True,
            "is_on_backorder": False,
        },
        "public parent",
    )


def inspect(session, reverse):
    need(set(session) == {"versions", "setup", "rows", "end"}, "session")
    versions = session["versions"]
    same(
        [versions[k] for k in ("wordpress", "woocommerce", "db_schema", "timezone")],
        ["7.2", "11.4.1", "11.4.1", "Asia/Seoul"],
        "Woo version",
    )
    ids = after(session["setup"], 0)
    need(
        set(ids) == {"OW-BED", *IDS}
        and len(set(ids.values())) == 3
        and all(type(x) is int and x > 0 for x in ids.values()),
        "product IDs",
    )
    need((ids["OW-Q"] > ids["OW-S"]) == reverse, "option order")
    keys = [f"{zone}-{sku}" for zone, sku in product(ZONES, IDS)]
    if reverse:
        keys.reverse()
    tick = session["setup"]["end"]
    prev = 0
    totals = Counter()
    for i, (row, (q, s, flag, _)) in enumerate(
        zip(session["rows"], CASES, strict=True), 1
    ):
        same(row["revision"], i, "revision")
        need(set(row) == {"revision", "change", "read", "carts"}, "record")
        units = {"OW-Q": q, "OW-S": s}
        change = after(row["change"], tick)
        need(type(change["at"]) is int and change["at"] > prev, "merchant time")
        same(
            change,
            {"counts": [1, 1, int(flag == "held")], "at": change["at"]},
            "reservation",
        )
        catalog = after(row["read"], row["change"]["end"])
        feed(catalog, ids, units, flag)
        same(list(row["carts"]), keys, "cart order")
        for key, op in row["carts"].items():
            zone, sku = key.split("-", 1)
            r = after(op, row["read"]["end"])
            actual = receipt(
                r, sku, ids, units[sku], catalog["rates"][zone], flag, change["at"]
            )
            same(actual, catalog["seller"][sku]["quote"][zone], "cart mismatch")
            totals[r.get("error", "available" if actual else "changed")] += 1
        tick = max(job["end"] for job in row["carts"].values())
        prev = max(job["data"]["finished"] for job in row["carts"].values())
    same(after(session["end"], tick), [0, 0, 0], "store cleanup")
    return dict(totals)


def price(row, zone, method, sku="OW-Q"):
    if method == "cart":
        guest = row["carts"][f"{zone}-{sku}"]["data"]
        if (
            guest["status"] == 201
            and guest["sku"] == sku
            and guest["variation"][0]["value"] == IDS[sku]
        ):
            return guest["total"]
        return None
    public = row["read"]["data"]
    if method == "seller":
        return public["seller"][sku]["quote"][zone]
    need(method in METHODS, "method")
    item = public["api"]["OW-BED" if method == "parent" else sku]
    if not item["is_in_stock"] or not item["is_purchasable"] or item["is_on_backorder"]:
        return None
    if (
        method in ("identity", "feeOnly", "stockOnly")
        and item["variation"] != "size: " + IDS[sku]
    ):
        return None
    extra_fields = public["seller"][sku]
    if method == "stockOnly" and extra_fields["free"] < 1:
        return None
    return (
        item["unit"]
        + public["rates"][zone]
        + (extra_fields["fee"] if method == "feeOnly" else 0)
    )


def table(session, zone):
    need(zone in ZONES, "zone")
    buf = io.StringIO(newline="")
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(["revision", "watched", "other", "wake"])
    for row in session["rows"]:
        i = row["revision"]
        writer.writerow(
            [i, *(price(row, zone, "seller", sku) for sku in IDS), int(i in WAKE)]
        )
    return buf.getvalue().encode("ascii")


def live(values, start, end, cap=CAP):
    """Independent oracle. Walk backward from the current amount to the nearest break."""
    need(1 <= start < end <= len(values), "interval")
    current = values[end - 1]
    if current is None or current > cap:
        return None
    for prior in range(end - 1, start - 1, -1):
        value = values[prior - 1]
        if value is None:
            return None
        if value > cap:
            return prior + 1, current
    return None


def first(values, start, end):
    for i in range(start, end):
        if (
            values[i - 1] is not None
            and values[i - 1] > CAP
            and values[i] is not None
            and values[i] <= CAP
        ):
            return i + 1, values[i]
    return None


def endpoint(values, start, end):
    prev, total = values[start - 1], values[end - 1]
    return prev is not None and prev > CAP and total is not None and total <= CAP


def loss(truth, decision):
    if truth is None:
        return "spurious" if decision else "quiet"
    if not decision:
        return "missed"
    if truth[0] != decision[0]:
        return "wrongEntry"
    if truth[1] != decision[1]:
        return "wrongPrice"
    return "exact"


def refusal(fn, *args, **kwargs):
    try:
        fn(*args, **kwargs)
    except ValueError:
        return
    raise ValueError("unexpected packet acceptance")


def packets(session, zone):
    rows = [
        [
            row["revision"],
            row["change"]["data"]["at"],
            [price(row, zone, "seller", k) for k in IDS],
        ]
        for row in session["rows"]
    ]
    market = {
        "shop": "woo",
        "zone": zone,
        "block": "bed1",
        "codes": list(IDS),
        "until": rows[-1][1] + 60000,
    }
    incoming = rows[:1]
    raw_bytes = 0
    for a, b in pairwise(WAKE):
        chunk = rows[a - 1 : b]
        now = chunk[-1][1]
        raw = packet.seal(market, chunk, now=now)
        raw_bytes += len(raw)
        decoded = packet.restore(market, incoming[-1], raw, now=now)
        same(decoded, chunk[1:], "window round trip")
        incoming.extend(decoded)
        refusal(packet.restore, market, incoming[-1], raw, now=now)
        bad = [a, chunk[0][1], [1, 1]]
        refusal(packet.restore, market, bad, raw, now=now)
        refusal(packet.restore, market, chunk[0], raw, now=now + 3000)
        refusal(packet.restore, {**market, "zone": "99999"}, chunk[0], raw, now=now)
        refusal(packet.seal, market, [chunk[0], bad, *chunk[1:]], now=now)
        if b - a >= 2:
            refusal(packet.seal, market, [chunk[0], *chunk[2:]], now=now)
    same(incoming, rows, "packet reconstruction")
    return [row[2][0] for row in incoming], raw_bytes


def transitions(values, truth):
    schedule = pairwise(WAKE)
    results = {"adjacent": Counter(), "endpoints": Counter()}
    for a, b in schedule:
        hit = bool(live(truth, a, b))
        ends = endpoint(values, a, b)
        for policy, shown in (("adjacent", ends and a + 1 == b), ("endpoints", ends)):
            if shown:
                results[policy]["hits" if hit else "false"] += 1
            elif hit:
                results[policy]["missed"] += 1
    return {
        k: {name: counts[name] for name in ("hits", "missed", "false")}
        for k, counts in results.items()
    }


def all_intervals(values):
    """Exploratory sensitivity to the choice of wake and one lost interior revision."""
    both = Counter()
    drops = {"cut": Counter(), "bridge": Counter()}
    for start, end in combinations(range(1, len(values) + 1), 2):
        truth = live(values, start, end)
        ends = endpoint(values, start, end)
        both["windows"] += 1
        both["eligible"] += int(bool(truth))
        both["false"] += int(not truth and ends)
        both["missed"] += int(bool(truth) and not ends)
        for i in range(start, end - 1):
            cut = values[:i] + [None] + values[i + 1 :]
            drops["cut"][loss(truth, live(cut, start, end))] += 1
            skipped = values[:i] + values[i + 1 :]
            result = live(skipped, start, end - 1)
            if result:
                # Convert back from compacted positions to publisher revision numbers.
                result = (result[0] + int(result[0] > i), result[1])
            drops["bridge"][loss(truth, result)] += 1
    return {"pairs": dict(both), "drop": {k: dict(v) for k, v in drops.items()}}


def analyze(session, zone, extended=True):
    rows = session["rows"]
    truth = [price(row, zone, "cart") for row in rows]
    histories = {k: [price(row, zone, k) for row in rows] for k in METHODS}
    decoded, size = packets(session, zone)
    same(decoded, truth, "packet versus cart")
    same(replay.parse(table(session, zone)), (truth, WAKE), "CSV")
    observed = replay.compare(table(session, zone), CAP)
    detection = transitions(decoded, truth)
    for k, v in detection.items():
        same(observed["methods"][k], v, "event-only replay")
    events = []
    costs = {k: Counter() for k in (*METHODS, "first", "cartVeto")}
    for (a, b), window in zip(pairwise(WAKE), observed["windows"], strict=True):
        expected = live(truth, a, b)
        same(
            [window["start"], window["end"], window["entry"], window["current"]],
            [a, b, expected[0] if expected else None, truth[b - 1]],
            "CSV replay",
        )
        if expected:
            events.append([b, *expected])
        for method, values in histories.items():
            costs[method][loss(expected, live(values, a, b))] += 1
        candidate = live(histories["identity"], a, b)
        if candidate and candidate[1] != truth[b - 1]:
            candidate = None
        costs["cartVeto"][loss(expected, candidate)] += 1
        costs["first"][loss(expected, first(decoded, a, b))] += 1
    exact = len(events)
    same(
        observed["methods"]["history"],
        {"hits": exact, "missed": 0, "false": 0},
        "cart events",
    )
    result = {
        "wakes": len(WAKE),
        "events": events,
        "detection": detection,
        "priceMismatches": {
            k: sum(a != b for a, b in zip(truth, v, strict=True))
            for k, v in histories.items()
        },
        "methods": {k: dict(v) for k, v in costs.items()},
        "archiveBytes": size,
    }
    if extended:
        result["explore"] = all_intervals(truth)
    return result


def verify_return(doc):
    need(
        set(doc) == {"session", "sources"} and doc["sources"] == extra.sources(),
        "extension sources",
    )
    shop = doc["session"]
    ids = after(shop["setup"], 0)
    same(list(shop["trials"]), list(extra.SEQUENCE), "supplemental scenes")
    tick = shop["setup"]["end"]
    totals = Counter()
    outcomes = {}
    carts = 0
    observed = 0
    for name, steps in extra.SEQUENCE.items():
        values = []
        for step, row in zip(
            ["high", "same", *steps], shop["trials"][name], strict=True
        ):
            units, flag = extra.terms(step)
            change = after(row["change"], tick)
            same(change["counts"], [1, 1, int(flag == "held")], "extension hold")
            need(change["at"] > observed, "time reversal")
            catalog = after(row["read"], row["change"]["end"])
            feed(catalog, ids, units, flag)
            guest = after(row["cart"], row["read"]["end"])
            price_now = receipt(
                guest,
                "OW-Q",
                ids,
                units["OW-Q"],
                catalog["rates"][extra.ZONE],
                flag,
                change["at"],
            )
            same(
                catalog["seller"]["OW-Q"]["quote"][extra.ZONE],
                price_now,
                "additional cart",
            )
            values.append(price_now)
            tick = row["cart"]["end"]
            observed = guest["finished"]
            carts += 1
        same(values[:2], [101000, 100000], "prior candidate")
        latest = live(values, 1, len(values))
        equal = values[-1] == values[1]
        if not latest:
            result = "none"
        elif latest[0] != 2:
            result = "new"
        elif equal:
            result = "same"
        else:
            need(values[-1] < values[1], "not a continuation")
            result = "lower"
        outcomes[name] = [values, latest, result]
        totals[result] += 1
        if equal:
            totals["equal"] += 1
            totals["equalNotOriginal"] += int(result != "same")
    same(after(shop["end"], tick), [0, 0, 0], "extension cleanup")
    return {"outcomes": outcomes, "totals": dict(totals), "carts": carts}


def combined(zones):
    """Combine regions once. The second installation is a replication control."""
    totals = {
        "windows": len(zones) * (len(WAKE) - 1),
        "eligible": sum(len(row["events"]) for row in zones.values()),
    }
    for key in ("methods", "detection"):
        totals[key] = {}
        for method in zones[ZONES[0]][key]:
            counts = Counter()
            for row in zones.values():
                counts.update(row[key][method])
            totals[key][method] = dict(counts)
    scores = totals["methods"]
    need(
        all(sum(score.values()) == totals["windows"] for score in scores.values()),
        "incomplete outcomes",
    )
    return totals


def audit(doc, return_doc):
    need(
        set(doc) == {"sources", "sessions"} and doc["sources"] == capture.sources(),
        "capture sources",
    )
    first_shop, second_shop = doc["sessions"]
    same(first_shop["versions"], second_shop["versions"], "installations")
    same(first_shop["versions"], return_doc["session"]["versions"], "return versions")
    checks = [inspect(session, bool(i)) for i, session in enumerate(doc["sessions"])]
    same(*checks, "independent cart outcomes")
    zones = {}
    for zone in ZONES:
        same(
            table(first_shop, zone).decode(),
            table(second_shop, zone).decode(),
            "two installations",
        )
        result = analyze(first_shop, zone)
        again = analyze(second_shop, zone, extended=False)
        # Stored release times differ between installations, so compressed lengths can vary.
        again.pop("archiveBytes")
        same(
            again,
            {k: v for k, v in result.items() if k not in ("explore", "archiveBytes")},
            "reversed options",
        )
        zones[zone] = result
    return {
        "cartsEach": checks[0],
        "zones": zones,
        "summary": combined(zones),
        "extension": verify_return(return_doc),
    }


def additional():
    raw = extra.OUT.read_bytes()
    need(sha256(raw).hexdigest() == SUPPLEMENT, "Supplement changed")
    return json.loads(raw)


def compute():
    return audit(read(), additional())


def main():
    p = argparse.ArgumentParser(description=__doc__)
    group = p.add_mutually_exclusive_group()
    group.add_argument(
        "--csv", action="store_true", help="Write verified public totals to stdout"
    )
    group.add_argument(
        "--replay",
        action="store_true",
        help="Collect new disposable lab data, leaving saved results intact",
    )
    p.add_argument("--zone", choices=ZONES, default=ZONES[0])
    args = p.parse_args()
    doc = capture.measure() if args.replay else read()
    result = audit(doc, extra.measure() if args.replay else additional())
    if args.csv:
        sys.stdout.buffer.write(table(doc["sessions"][0], args.zone))
    else:
        print(json.dumps(result, separators=(",", ":")))


if __name__ == "__main__":
    main()
