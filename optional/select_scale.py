"""Aggregate-only fee sharing bounds. No service, personal cart or network access."""

import argparse
import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path

from . import parcel_history as history

ROOT = Path(__file__).resolve().parents[1] / "results"
REPORT = ROOT / "select-scale.json"
ORDER_DIGEST = "a2377d41eaef3746af26f862229e4219665ac5326ece55417506e88d18967983"
INPUTS = {
    "packing-select": "32ff67c6ddbb8dc6f37ab6ef1d6d7b5d4b10cab5ab56699b1448ffa957090b30",
    "packing-fields": "2232e17305bb96a00dddb31f8035bf813c68c7ee03bf2237ef34575c8bb9e1e6",
    "parcel-history-rank": "303658ccb629ff0a04943f2fe03ec5ff05935c5f6f1a2a8fe07e1ed6449b6286",
}
PERCENT = (0, 5, 10, 20, 30)
WINDOWS = ("hour", "day", "week", "month")


def check(ok):
    if not ok:
        raise ValueError("Inconsistent fee sharing inputs")


def source(name):
    raw = (ROOT / (name + ".json")).read_bytes()
    check(hashlib.sha256(raw).hexdigest() == INPUTS[name])
    return json.loads(raw)


def packing_costs(select, fields):
    """Four independent snapshots. Only the product body may be reused."""
    check(set(select) == set(fields["on"]) == {"free", "first", "two", "all"})
    counts = Counter()
    for case, values in select.items():
        bare, panel = values["ordinary"], values["packing"]
        observed = fields["on"][case]
        affordable = min(observed["actual"]) <= 100000
        check(bare["body"][0] == panel["body"][0])
        check(panel["shown"] == observed["packing"]["shown"])
        check(affordable == bool(panel["shown"]))
        counts["bare"] += bare["body"][0]
        counts["enriched"] += observed["packing"]["body"][0]
        counts["ordinary"] += sum(bare["body"][1:])
        counts["ordinary_http"] += len(bare["body"]) - 1
        counts["select"] += sum(panel["body"][1:])
        counts["select_http"] += len(panel["body"]) - 1
        if not affordable:
            counts["saved"] += sum(panel["body"][1:])
            counts["saved_http"] += len(panel["body"]) - 1
    return dict(counts)


def transport(cost, n, k):
    """n devices on a common public cache, k consenting to the panel."""
    check(type(n) is type(k) is int and 0 <= k <= n and n >= 1)
    bare, enriched = cost["bare"], cost["enriched"]
    private = k * cost["select"] + (n - k) * cost["ordinary"]
    calls = k * cost["select_http"] + (n - k) * cost["ordinary_http"]
    result = {}
    # Do not share personalised responses. Client counts bill each delivery,
    # origin counts only cache fills. These overlap and should never be added.
    for name, fills, origin, clients, saved in (
        ("private", 1, bare, n * bare, 0),
        ("one_public", 1, enriched, n * enriched, k),
        (
            "two_variants",
            int(k > 0) + int(k < n),
            int(k > 0) * enriched + int(k < n) * bare,
            k * enriched + (n - k) * bare,
            k,
        ),
    ):
        cart = private - saved * cost["saved"]
        cart_http = calls - saved * cost["saved_http"]
        result[name] = {
            "origin_bytes": origin + cart,
            "client_bytes": clients + cart,
            "origin_http": 4 * fills + cart_http,
            "client_http": 4 * n + cart_http,
            "private_http": cart_http,
        }
    return result


def triads(t):
    """Six hypothetical agents per recorded same-shop bundle, one per order."""
    n, hits, groups = t["trials"], t["eligible"], t["bundles"]
    methods = t["methods"]
    plausible = methods["price"][3]
    over = methods["all"][4]
    check(n == groups * 6 and hits <= plausible <= n)
    check(methods["all"][0] == methods["exact"][0] == hits)
    distinct = {
        "sequential": 3 * over + 4 * hits,
        "personal": 2 * plausible + 2 * hits,
        "perfect": 4 * hits,
        "history": methods["nearest"][-1] - n,
    }
    # Copies replicate all six preference orders. Same odds, no independent users inferred.
    fills = {}
    for copies in (1, 2, 10):
        fills[str(6 * copies)] = {k: groups + copies * v for k, v in distinct.items()}
    return {
        "agents": n,
        "plausible": plausible,
        "eligible": hits,
        "prior_best_lower_miss": methods["nearest"][:3],
        "private_http": distinct,
        "origin_http_by_fanout": fills,
    }


def period(at, window):
    if window == "hour":
        return (at.date(), at.hour)
    if window == "day":
        return at.date()
    if window == "week":
        return at.isocalendar()[:2]
    check(window == "month")
    return (at.year, at.month)


def min_pages(rows, width=10):
    """One seller and window. At most one price version per SKU per page."""
    check(type(width) is int and width >= 1)
    versions = Counter(sku for sku, _price in rows)
    return max(max(versions.values(), default=0), (len(rows) + width - 1) // width)


def bound(n, hits, extra, pages):
    """Keep every valid opportunity. extra is the unavoidable mixed-group spill."""
    check(all(type(i) is int for i in (n, hits, extra, pages)))
    check(0 <= hits <= n and 0 <= extra <= n - hits and 1 <= pages <= n)
    check(not extra or hits)
    private = 2 * n + 2 * hits
    oracle = 4 * hits
    common = oracle + 2 * extra
    return {
        "panel": pages + private,
        "perfect": pages + oracle,
        "common": pages + common,
        "direct_panel": n + private,
        "direct_common": n + common,
        "max_public_for_10x": (private - 10 * common) // 9
        if private >= 10 * common
        else None,
    }


def aggregate(sales, window):
    groups = defaultdict(lambda: defaultdict(list))
    for s in sales:
        groups[period(s.at, window), s.key[0]][s.key[1], s.price].append(s.freight)
    pages = sum(min_pages(g) for g in groups.values())
    rows = sum(len(g) for g in groups.values())
    data = {}
    for pct in PERCENT:
        counts = Counter(
            eligible=0, mixed=0, excess=0, missed_if_strict=0, least_mistakes=0
        )
        for group in groups.values():
            for (_, price), fees in group.items():
                inside = sum(f * 100 <= price * pct for f in fees)
                counts["eligible"] += inside
                if 0 < inside < len(fees):
                    outside = len(fees) - inside
                    counts["mixed"] += 1
                    counts["excess"] += outside
                    counts["missed_if_strict"] += inside
                    counts["least_mistakes"] += min(inside, outside)
        data[str(pct)] = dict(counts) | {
            "http": bound(len(sales), counts["eligible"], counts["excess"], pages)
        }
    return {
        "orders": len(sales),
        "seller_windows": len(groups),
        "price_rows": rows,
        "pages10": pages,
        "caps_pct": data,
    }


def empirical(path):
    sales, audit = history.join(*(history.rows(path, name) for name in history.SHA))
    matched = [s for s in sales if s.total == s.payment]
    check(len(matched) == audit["payment_equal"] == 86611)
    views = {w: aggregate(matched, w) for w in WINDOWS}
    for year in (False, True):
        sample = [s for s in matched if (s.at.year >= 2018) == year]
        views["month_2018" if year else "month_earlier"] = aggregate(sample, "month")
    return views


def calculate(views):
    cost = packing_costs(source("packing-select"), source("packing-fields"))
    rank = source("parcel-history-rank")["panels"]["quarter"]["cap"]
    return {
        "aggregate_sha256": INPUTS,
        "olist_sha256": history.SHA,
        "woo_four_cases": cost,
        "woo_100_agents_by_optins": {
            str(k): transport(cost, 100, k)
            for k in (0, 1, 2, 3, 10, 16, 17, 50, 99, 100)
        },
        "same_seller_triples": {k: triads(t) for k, t in rank.items()},
        "same_seller_orders": views,
    }


def verify(report):
    views = report["same_seller_orders"]
    check(set(views) == set(WINDOWS) | {"month_2018", "month_earlier"})
    check(views["day"]["orders"] == 86611)
    for window, v in views.items():
        n = v["orders"]
        check(0 < v["seller_windows"] <= v["pages10"] <= v["price_rows"] <= n)
        check(v["price_rows"] <= 10 * v["pages10"])
        check(set(v["caps_pct"]) == set(map(str, PERCENT)))
        prior = 0
        for pct in PERCENT:
            k = str(pct)
            row = v["caps_pct"][k]
            h, e, mixed = row["eligible"], row["excess"], row["missed_if_strict"]
            check(prior <= h <= n and mixed <= h)
            check(0 <= row["mixed"] <= row["least_mistakes"] <= min(mixed, e))
            check(row["http"] == bound(n, h, e, v["pages10"]))
            if window in WINDOWS:
                check(n == 86611 and h == views["day"]["caps_pct"][k]["eligible"])
            prior = h
    for key in ("orders", "seller_windows", "pages10", "price_rows"):
        check(
            views["month"][key]
            == views["month_2018"][key] + views["month_earlier"][key]
        )
    for k, row in views["month"]["caps_pct"].items():
        for field in row.keys() - {"http"}:
            check(
                row[field]
                == sum(
                    views[name]["caps_pct"][k][field]
                    for name in ("month_2018", "month_earlier")
                )
            )
    check(hashlib.sha256(render(views)).hexdigest() == ORDER_DIGEST)
    check(render(report) == render(calculate(views)))


def render(data):
    return (json.dumps(data, indent=2, sort_keys=True) + "\n").encode()


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--input", type=Path, help="Local Olist archive or three CSVs")
    cli.add_argument("--write", action="store_true")
    args = cli.parse_args()
    if args.write and not args.input:
        cli.error("--write requires --input")
    if args.input:
        report = calculate(empirical(args.input))
        verify(report)
        if args.write:
            REPORT.write_bytes(render(report))
        check(REPORT.read_bytes() == render(report))
    raw = REPORT.read_bytes()
    report = json.loads(raw)
    verify(report)
    check(render(report) == raw)
    print("Fee sharing replay OK", report["same_seller_orders"]["day"]["orders"])


if __name__ == "__main__":
    main()
