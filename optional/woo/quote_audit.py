"""Offline checks and cost inputs from the private HTTP fixture."""

import json
from itertools import product

from .quote_wire import KEYS, OUT, SAMPLES, WAYS, lab, order, require, totals


def check_event(e, route, status, callbacks, compressed, sessions=None):
    require(
        set(e) == {"route", "status", "sessions", *KEYS}, "Unexpected retained fields"
    )
    require(
        all(type(e[k]) is int and e[k] >= 0 for k in set(e) - {"route"}),
        "Invalid metric",
    )
    require(
        (e["route"], e["status"], e["callbacks"]) == (route, status, callbacks),
        "Route or result",
    )
    require(
        e["sql"] >= e["startup_sql"] > 0 and e["elapsed_us"] and e["cpu_us"],
        "Missing cost",
    )
    require(
        e["send_head"] >= 100
        and e["get_head"] >= 100
        and (e["send_body"] > 0) == (route not in ("product", "cart")),
        "HTTP request",
    )
    if callbacks:
        require(
            e["get_body"]
            and e["expanded"]
            and (compressed or e["expanded"] == e["get_body"]),
            "HTTP body",
        )
    else:
        require(e["get_body"] == e["expanded"] == 0, "Unsafe error")
    if sessions is not None:
        require(e["sessions"] == sessions, "Unexpected guest state")


def sequence(mode, status):
    if mode in ("full", "quote"):
        return [("lab-" + mode, 200, 1 if status == "unavailable" else 5)]
    base = [("product", 200, 1)]
    if status == "unavailable":
        return base
    return (
        base
        + [("cart", 200, 1)]
        + (
            [("batch", 207, 4)]
            if mode.endswith("batch")
            else [
                (lab.PATHS[0], 200, 1),
                (lab.PATHS[1], 201, 1),
                (lab.PATHS[2], 400 if status == "coupon_rejected" else 200, 1),
            ]
        )
    )


def verify(data):
    require(
        set(data)
        == {
            "versions",
            "baseline",
            "leak",
            "independent",
            "rows",
            "invalid",
            "orders",
            "requests",
            "sentinel",
            "sessions",
        },
        "Report fields",
    )
    require(
        data["versions"]
        == {
            "database": "11.8.6",
            "db_schema": "11.4.1",
            "php": "8.5.4",
            "timezone": "Asia/Seoul",
            "woocommerce": "11.4.1",
            "wordpress": "7.2",
        },
        "Lab versions",
    )
    require(
        data["orders"] == 0 and data["baseline"] == 1 and data["leak"] == 2, "Control"
    )
    rows = data["rows"]
    calls = 10  # Existing guest open (3), reopen (1), leak control (1), invalid (5).
    handles = 1
    sessions = data["leak"]
    for row, (rep, i) in zip(rows, product(range(2), range(len(SAMPLES))), strict=True):
        require(
            set(row) == {"repeat", "sample", "case", "reference", "runs"}
            and (row["repeat"], row["sample"]) == (rep, i)
            and lab.canonical(row["case"]) == lab.canonical(SAMPLES[i]),
            "Sample changed",
        )
        price, flag, _, coupon = SAMPLES[i]
        ref = row["reference"]
        if coupon in ("save10", "one"):
            lab.check(
                ref,
                price,
                {"minimum": 100000, "fee": 15000, "before_coupon": flag},
                coupon,
            )
            require(
                all(
                    type(ref[k]) is int
                    for k in (
                        "count",
                        "decimals",
                        "total",
                        "shipping",
                        "tax",
                        "discount",
                    )
                )
                and ref["coupon_applied"] is True,
                "False price",
            )
        else:
            require(
                ref
                == {"status": "unavailable" if coupon == "out" else "coupon_rejected"},
                "Not eligible",
            )
        sessions += int(coupon != "out")  # The CLI comparator, not an HTTP arm.
        for v, (compressed, mode) in zip(row["runs"], order(i, rep), strict=True):
            require(
                set(v) == {"mode", "zip", "answer", "calls"}
                and v["mode"] == mode
                and v["zip"] is compressed
                and lab.canonical(v["answer"]) == lab.canonical(ref),
                "Wrong comparison",
            )
            for e, (path, status, callbacks) in zip(
                v["calls"], sequence(mode, ref["status"]), strict=True
            ):
                if path in ("batch", lab.PATHS[0]):
                    sessions += 1
                    handles += 1
                check_event(e, path, status, callbacks, compressed, sessions)
                calls += 1
    require(
        [data["requests"], data["sessions"], data["independent"]]
        == [calls, sessions, handles],
        "Unaccounted traffic",
    )
    require(
        lab.canonical(data["sentinel"]) == lab.canonical([rows[4]["reference"]] * 2),
        "Existing guest affected",
    )
    require(len(data["invalid"]) == 5, "Missing negative control")
    for e in data["invalid"]:
        check_event(e, "lab-quote", 400, 0, False, sessions)
    return rows


def summary(rows, all_cases=False):
    return {
        ("gzip_" if z else "") + way: totals(
            [
                v
                for row in rows
                if all_cases or row["sample"] < 12
                for v in row["runs"]
                if v["zip"] == z and v["mode"] == way
            ]
        )
        for z, way in product((False, True), WAYS)
    }


def costs():
    stats = summary(verify(json.loads(OUT.read_bytes())))
    return {
        k: {"all": m["wire"], "private": m["wire"] - m["fresh_product"], "samples": 24}
        for k, m in stats.items()
    }


if __name__ == "__main__":
    print(json.dumps(costs(), indent=2))
