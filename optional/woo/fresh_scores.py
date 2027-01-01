"""Reconstruct origin requests, browser reuse, checkout and screen evidence."""

import argparse
import json

from pilot.display_cli import single_timely

from .fresh import CASES, POLL_COUNT, digest
from .fresh_buyer import KEYS
from .fresh_origin import format_of, policy, tag
from .probe import ROOT
from .reader import SKU, candidate, page
from .screen import inspect

RESULTS = ROOT / "results"
REPORT = RESULTS / "woo-fresh.json"


def require(ok, label):
    if not ok:
        raise ValueError(label)


def source_at(row, bodies):
    html, markup = (bodies[row["source"][mode]] for mode in ("html", "markup"))
    price = page(html, False)
    require(
        markup.startswith(html) and page(markup, True) == price, "Paired pages disagree"
    )
    return price


def replay_http(key, row, cache, bodies, zero):
    start, end, seen = row["browser"][key]
    require(row["to"] <= start <= end, "Read before seller response")
    sent = [request for request in row["http"] if request[0] == key]
    source = row["source"][format_of(key)]
    raw = bodies[source].encode()
    current = tag(key, raw, row["modified"])
    if sent:
        require(len(sent) == 1, "Repeated HTTP request")
        _, status, prior, length = sent[0]
        if prior is not None:
            require(key in cache and prior == cache[key][0], "Invalid validator")
        expected = 304 if current and current == prior else 200
        require(status == expected, "Origin did not apply validator")
        if status == 200:
            require(length == len(raw), "Body length mismatch")
            cache[key] = current, source
        else:
            require(length == 0, "Unexpected transfer")
    else:
        require(policy(key) == "reuse" and key in cache, "Unobserved origin request")
        status, length = None, 0
    require(cache[key][1] == seen, "Browser content disagrees with cache history")
    observed = page(bodies[seen], format_of(key) == "markup")
    if row["tick"] >= 0:
        require(observed == row["prices"][key], "Reader and browser disagree")
    return {"ms": end - zero, "price": observed, "status": status, "bytes": length}


def interpret(raw):
    kind = raw["case"]
    zero = raw["origin"] * 1000
    first, end = raw["first"] * 1000 - zero, raw["end"] * 1000 - zero
    initial = raw["initial"]
    eligible = kind != "shipping"
    warm = raw["warm"]
    require(
        kind in CASES
        and raw["orders"] == 0
        and 9000 <= first <= 13000
        and end - first == 14000
        and initial[2:] == [140000, 0, 10000]
        and max(r[1] for r in warm["browser"].values())
        <= initial[0]
        <= initial[1]
        <= raw["enrolled"]
        <= raw["ready"]
        <= raw["selected"]
        <= raw["saved"]
        < zero,
        "Invalid enrollment or campaign boundaries",
    )
    expected_total = 90000 if eligible else 104999
    for phase in ("before", "live", "late", "after"):
        audit = raw["audit"][phase]
        live = phase in ("live", "late")
        require(
            audit["from"] <= audit["to"]
            and audit["discount"] == 10000
            and audit["total"] == (expected_total if live else 140000)
            and audit["shipping"] == (15000 if live and not eligible else 0),
            "Unconfirmed cart",
        )
        require(
            first <= audit["from"] and audit["to"] < end
            if live
            else (audit["to"] < first if phase == "before" else end <= audit["from"]),
            "Audit crosses cutoff",
        )
    start_job, end_job = raw["actions"]
    require(
        start_job[0] == "start"
        and end_job[0] == "end"
        and zero + (end if kind == "delayed" else first) + 2000
        <= start_job[1]
        <= start_job[2]
        and zero + end + 4000 <= end_job[1] <= end_job[2],
        "Unexpected action time",
    )
    bodies = raw["bodies"]
    require(
        all(digest(body) == key for key, body in bodies.items()), "Changed rendering"
    )
    lanes = {key: {"rows": []} for key in KEYS}
    cache, receipts, confirmed_at = {}, {}, {}
    previous = 0
    for i, row in zip(range(-1, POLL_COUNT), [warm, *raw["rows"]], strict=True):
        require(
            row["tick"] == i
            and previous <= row["from"] <= row["to"]
            and sorted(row["browser"]) == list(KEYS)
            and all(r[0] in KEYS for r in row["http"]),
            "Missing or out of order browser group",
        )
        if i >= 0:
            require(row["from"] >= zero + 1000 * i, "Early poll")
        previous = max(r[1] for r in row["browser"].values())
        current = source_at(row, bodies)
        wanted = set()
        for key, lane in lanes.items():
            entry = replay_http(key, row, cache, bodies, zero)
            entry.update(source=current, cart=None)
            if i == -1:
                entry["cart"] = initial[2]
            elif key not in receipts and candidate(entry["price"]):
                wanted.add(key)
                before, after, total, shipping, discount = row["carts"][key]
                require(
                    previous <= before <= after
                    and discount == 10000
                    and total in (expected_total, 140000)
                    and shipping == (15000 if total == 104999 else 0),
                    "Invalid cart confirmation",
                )
                # A request that straddles a change may observe either state.
                if zero + first <= before and after < zero + end:
                    require(total == expected_total, "Wrong in-sale total")
                elif after < zero + first or before >= zero + end:
                    require(total == 140000, "Wrong regular total")
                entry["cart"] = total
            lane["rows"].append(entry)
        if i >= 0:
            require(wanted == set(row["carts"]), "Unverified candidate")
            for key, receipt in row["receipts"].items():
                require(
                    key in wanted
                    and receipt["sku"] == SKU
                    and receipt["total"] == 90000
                    and receipt["total"] == row["carts"][key][2]
                    and row["carts"][key][1] // 1000
                    <= receipt["received"]
                    < row["carts"][key][0] // 1000 + 3,
                    "Unconfirmed or duplicate receipt",
                )
                receipts[key] = receipt
                confirmed_at[key] = row["carts"][key][1]
    for key, lane in lanes.items():
        trace = raw["screens"][key]
        score = inspect(trace["samples"], start=first, end=end, eligible=eligible)
        require(score == trace["score"], "Screen summary differs from frames")
        observed = single_timely(score, end)
        outcome = score["outcome"] if observed != "unknown" else "unknown"
        if outcome in ("early", "late", "duplicate", "incorrect", "unauthorized"):
            outcome = "wrong"
        at = score["brackets"][0]["by"] if score["brackets"] else None
        sent = trace["requested_ms"]
        require(
            (sent is not None) == (key in receipts)
            and (at is None or sent is not None and sent <= at),
            "Receipt and display disagree",
        )
        if sent is not None:
            require(
                zero + sent >= confirmed_at[key]
                and (zero + sent) // 1000 >= receipts[key]["received"],
                "Premature notification",
            )
        if outcome == "hit":
            require(
                eligible
                and observed == "hit"
                and score["confirmed"]
                and first <= at < end,
                "Invalid display",
            )
        lane.update(
            outcome=outcome,
            first=at,
            requests=sum(r["status"] is not None for r in lane["rows"]),
            bytes=sum(r["bytes"] for r in lane["rows"]),
        )
    return {"start": first, "end": end, "eligible": eligible, "lanes": lanes}


def load():
    stores = {}
    for case in CASES:
        raw = json.loads((RESULTS / f"woo-fresh-{case}.json").read_bytes())
        require(raw["case"] == case, "Store mislabeled")
        stores[case] = interpret(raw)
    return stores


def score(stores):
    output = {}
    for case, store in stores.items():
        output[case] = {}
        for key, lane in store["lanes"].items():
            values = lane["rows"]
            prefix = next(
                (i + 1 for i, r in enumerate(values) if r["cart"] == 90000), None
            )
            output[case][key] = {
                "reads_through_qualifying_cart": prefix,
                "body_bytes_through_qualifying_cart": sum(
                    r["bytes"] for r in values[:prefix]
                )
                if prefix
                else None,
                "format": format_of(key),
                "policy": policy(key),
                "status": lane["outcome"],
                "first_ms_after_start": None
                if lane["first"] is None
                else lane["first"] - store["start"],
                "requests": lane["requests"],
                "body_bytes": lane["bytes"],
                "not_modified": sum(r["status"] == 304 for r in values),
                "stale": sum(r["price"] != r["source"] for r in values),
                "cart_checks": sum(r["cart"] is not None for r in values[1:]),
            }
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    result = score(load())
    if args.check:
        require(result == json.loads(REPORT.read_bytes()), "Score mismatch")
    else:
        print(json.dumps(result, indent=2))
