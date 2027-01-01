"""Offline verification and policy replay for two small, controlled Woo experiments."""

import argparse
import csv
import hashlib
import io
import json
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
CSV_DIR = ROOT / "examples/renew-shelfstart/woo"
STEM = "catch-renew-shelfstart-woo"
WORLD = ("plain", "reserved", "fee")
PHASE = ("before", "inside", "current")
SKU = tuple("OW-" + c for c in "ABCDEFGH")
ZONE = ("04524", "63122")
IDS = dict(zip(SKU, range(10, 18), strict=True))
CAP = 100_000
VERSIONS = {
    "wordpress": "7.2",
    "woocommerce": "11.4.1",
    "php": "8.5.4",
    "database": "11.8.6",
    "timezone": "Asia/Seoul",
    "db_schema": "11.4.1",
}
ARCHIVES = {
    "-retry": "bda93ac2d35ab3b50ce94f9c9d34e8dbc681c152e19e7254599ec89877946f5f",
    "": "03260471654160265433c0fa42373e894a6b7f526d3e31965fd0621cf02d2812",
}
PLANS = {
    "": "f4372d5c8f1ad387c5391c3e81fe0d3053cd45299439bd50e7c599cfc33fe4a7",
    "-retry": "416bd9bfd4ee4dd42ae6e7b51e16741069d0f6003e78f350f994680a3b72dc6e",
}
HEADERS = [
    "ID",
    "Type",
    "SKU",
    "Published",
    "Visibility in catalog",
    "Date sale price starts",
    "Date sale price ends",
    "Tax status",
    "In stock?",
    "Stock",
    "Backorders allowed?",
    "Sale price",
    "Regular price",
    "Shipping class",
    "Parent",
]
HELD = "woocommerce_rest_product_partially_out_of_stock"
OUT = "woocommerce_rest_product_out_of_stock"


def check(condition, msg):
    if not condition:
        raise ValueError(msg)


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def same(actual, expected, msg):
    # Python equality alone accepts True for 1, which would corrupt a stock count.
    check(
        json.dumps(actual, sort_keys=True) == json.dumps(expected, sort_keys=True), msg
    )


def read(suffix=""):
    plan = ROOT / "research" / f"{STEM}{suffix}-plan.ko.md"
    path = ROOT / "results/measured" / f"{STEM}{suffix}.json"
    raw = path.read_bytes()
    check(
        digest(raw) == ARCHIVES[suffix] and digest(plan.read_bytes()) == PLANS[suffix],
        "archive or plan changed",
    )
    return json.loads(raw)


def catalog(path=CSV_DIR):
    tables = []
    for name in PHASE:
        raw = (path / (name + ".csv")).read_bytes()
        headers, *rows = csv.reader(
            io.StringIO(raw.decode("utf-8-sig"), newline=""), strict=True
        )
        check(
            raw.startswith(b"\xef\xbb\xbf") and headers == HEADERS and len(rows) == 8,
            "Woo CSV shape",
        )
        items = {}
        for sku, row in zip(SKU, rows, strict=True):
            ident = IDS[sku]
            stock = int(name != "inside" or sku != "OW-H")
            price = int(row[11])
            check(95000 <= price <= 97000, "out of trial range")
            same(
                row,
                [
                    str(ident),
                    "simple",
                    sku,
                    "1",
                    "visible",
                    "",
                    "",
                    "none",
                    str(stock),
                    str(stock),
                    "0",
                    str(price),
                    "120000",
                    "",
                    "",
                ],
                "CSV product",
            )
            items[sku] = [ident, price, bool(stock), True]
        tables.append(({"sha256": digest(raw), "bytes": len(raw)}, items))
    return tables


def validate_doc(doc, retry=False):
    for key, name in (
        ("php", "catch_renew_shelfstart_woo.php"),
        ("bootstrap", "woo/bootstrap.php"),
    ):
        check(digest((HERE / name).read_bytes()) == doc[key], "shop harness changed")
    check(len(doc["runs"]) == 2, "two installs")
    for i, run in enumerate(doc["runs"]):
        same(run["versions"], VERSIONS, "versions")
        same(run["ids"], IDS, "product identities")
        same(run["end"], [0, 0, 0], "store cleanup")
        key, names = ("paths", tuple(PATHS)) if retry else ("worlds", WORLD)
        check(tuple(run[key]) == names[:: -1 if i else 1], "treatment order")


def validate_frame(row, tables, phase, hold, previous):
    meta, items = tables[phase]
    state, pub, export = row["state"], row["public"], row["export"]
    check(
        all(type(t) is int for t in (state["at"], export["at"], pub["at"]))
        and previous <= state["at"] <= export["at"] <= pub["at"],
        "phase chronology",
    )
    same(export, {**meta, "at": export["at"]}, "export bytes")
    same(pub["items"], items, "products != CSV")
    same(pub["held"], {sku: int(sku == hold) for sku in SKU}, "reservations")
    same(
        pub["rates"],
        {"04524": 4000, "63122": 4000 + int(phase == 1)},
        "regional prices",
    )


def validate_cart(cart, pub, zone, sku, fee=0):
    start, end = cart["started"], cart["finished"]
    check(
        type(start) is int and type(end) is int and pub["at"] <= start <= end,
        "cart chronology",
    )
    _, unit, stock, _ = pub["items"][sku]
    rate = pub["rates"][zone]
    if not stock or pub["held"][sku]:
        result = {"status": 400, "error": HELD if stock else OUT}
    else:
        result = {
            "status": 201,
            "unit": unit,
            "shipping": rate,
            "fee": fee,
            "total": unit + rate + fee,
        }
    same(cart, {"started": start, "finished": end, **result}, "cart outcome")


def validate_first(doc, tables):
    validate_doc(doc)
    previous = 0
    for run in doc["runs"]:
        for name, frames in run["worlds"].items():
            check(tuple(frames) == PHASE, "phase order")
            for i, row in enumerate(frames.values()):
                hold = (None, "OW-C", "OW-D")[i] if name == "reserved" else None
                extra = (None, "OW-B", "OW-A")[i] if name == "fee" else None
                validate_frame(row, tables, i, hold, previous)
                same(row["state"]["counts"], [2, 2, int(bool(hold))], "draft counts")
                check(set(row["carts"]) == set(ZONE), "zones")
                for zone, carts in row["carts"].items():
                    check(set(carts) == set(SKU), "SKU coverage")
                    for sku, cart in carts.items():
                        validate_cart(cart, row["public"], zone, sku, int(sku == extra))
                        previous = max(previous, cart["finished"])


def high(cart):
    return cart["status"] == 201 and cart["total"] > CAP


def low(cart):
    return cart["status"] == 201 and cart["total"] <= CAP


def outcome(actual, selected):
    if selected:
        return "tp" if actual else "fp"
    return "fn" if actual else "tn"


def predict(tables, public, sku, zone):
    # Neither successful carts nor hidden fees may enter the estimates.
    for mode, prior in (
        ("endpoints", (0,)),
        ("last_two", (1,)),
        ("three", (0, 1)),
        ("rates", (0, 1)),
        ("rates_and_held", (0, 1)),
    ):
        price = []
        for i, (_, items) in enumerate(tables):
            _, unit, stock, _ = items[sku]
            blocked = mode == "rates_and_held" and public[i]["held"][sku]
            at = i if mode in ("rates", "rates_and_held") else 2
            rate = public[at]["rates"][zone]
            price.append(unit + rate if stock and not blocked else None)
        yield (
            mode,
            bool(
                price[2] is not None
                and price[2] <= CAP
                and any(price[i] is not None and price[i] > CAP for i in prior)
            ),
        )


def first(doc, tables):
    validate_first(doc, tables)
    counts, truth, guesses = {}, {}, {}
    probes = Counter()
    for rep, run in enumerate(doc["runs"]):
        for name, frames in run["worlds"].items():
            public = [r["public"] for r in frames.values()]
            for zone in ZONE:
                case = f"{rep}/{name}/{zone}"
                truth[case] = []
                for sku in SKU:
                    early, middle, final = [
                        r["carts"][zone][sku] for r in frames.values()
                    ]
                    hit = (high(early) or high(middle)) and low(final)
                    if hit:
                        truth[case].append(sku)
                    # Actual before/current carts, plus optional middle evidence.
                    probe = not high(early) and tables[1][1][sku][2]
                    if probe:
                        probes["prospective"] += 1
                        probes["if_history_already_retained"] += int(low(final))
                    observed = high(early) or (probe and high(middle))
                    check(hit == (observed and low(final)), "skipped eligible cart")
                    for mode, guess in predict(tables, public, sku, zone):
                        rows = guesses.setdefault(mode, {})
                        selection = rows.setdefault(case, [])
                        if guess:
                            selection.append(sku)
                        for key, result in [
                            (mode, guess),
                            (mode + "_recheck", guess and low(final)),
                        ]:
                            c = counts.setdefault(
                                key, Counter({"tp": 0, "fp": 0, "fn": 0, "tn": 0})
                            )
                            c[outcome(hit, result)] += 1
    return {
        "matrix": counts,
        "truth": truth,
        "candidates": guesses,
        "middle_probes": probes,
    }


PATHS = {
    "held_held": ("reserve", "read", "read"),
    "held_free": ("expire", "read", "read"),
    "free_held": ("reserve", "release", "reserve"),
    "free_free": ("reserve", "release", "read"),
}
POLICIES = ("change_only", "early", "late", "bounded", "held_signal")


def validate_retry(doc, tables):
    validate_doc(doc, retry=True)
    check(
        doc["observe"]
        == "5e62d14460cc98efb5c52d01953c7aff67de14f1e0c41d0b0b1451f05f8178b6",
        "retry hook",
    )
    previous = 0
    for run in doc["runs"]:
        for name, rows in run["paths"].items():
            check(len(rows) == 5, "five observations")
            actions = ["read", *PATHS[name], "read"]
            wanted = ["free", "held", *name.split("_"), "free"]
            expiry = 0
            for i, row in enumerate(rows):
                state = row["state"]
                action = state["action"]
                check(action == actions[i], "unexpected stock action")
                if action in ("expire", "reserve"):
                    ttl = 60 if action == "expire" else 1800
                    expiry = state["expiry"]
                    check(ttl - 1 <= expiry - state["db"] <= ttl, "reservation TTL")
                elif action == "release" or i == 4:
                    expiry = 0
                check(
                    state["expiry"] == expiry
                    and abs(state["db"] * 1000 - state["at"]) <= 1100,
                    "DB time or expiry changed",
                )
                same(
                    state["counts"], [2, 2, int(bool(expiry))], "reservation row count"
                )
                held = wanted[i] == "held"
                check(held == (expiry > state["db"]), "unexpected stock path")
                phase = (0, 1, 1, 1, 2)[i]
                validate_frame(row, tables, phase, "OW-C" if held else None, previous)
                validate_cart(row["cart"], row["public"], ZONE[0], "OW-C")
                previous = row["cart"]["finished"]
                check(not held or previous < expiry * 1000, "cart straddled expiry")


def changed(old, new):
    return (
        old["export"]["sha256"] != new["export"]["sha256"]
        or old["public"]["items"] != new["public"]["items"]
        or old["public"]["rates"] != new["public"]["rates"]
    )


def replay(rows, policy):
    """Only inspect carts a policy has chosen to request. Never use path labels."""
    check(policy in POLICIES, "unknown policy")
    first_high = rows[1]["cart"]
    seen = high(rows[0]["cart"]) or high(first_high)
    retryable = first_high.get("error") == HELD
    calls = signals = 0
    for i in (2, 3):
        if seen:
            break
        probe = changed(rows[i - 1], rows[i])
        if retryable and not probe:
            if policy == "held_signal":
                signals += 1
                probe = rows[i]["public"]["held"]["OW-C"] == 0
            else:
                probe = policy == "bounded" or policy == ("early" if i == 2 else "late")
        if probe:
            calls += 1
            seen = high(rows[i]["cart"])
            retryable = rows[i]["cart"].get("error") == HELD
    final_ok = low(rows[4]["cart"])
    return seen and final_ok, calls, signals


def retry(doc, tables):
    validate_retry(doc, tables)
    elapsed = []
    costs = {
        name: Counter(
            {"tp": 0, "fp": 0, "fn": 0, "tn": 0, "retry_carts": 0, "hold_reads": 0}
        )
        for name in POLICIES
    }
    for run in doc["runs"]:
        for name, rows in run["paths"].items():
            ok = any(high(r["cart"]) for r in rows[:-1]) and low(rows[-1]["cart"])
            if name == "held_free":
                elapsed.append(rows[3]["state"]["at"] - rows[1]["state"]["at"])
            for policy, c in costs.items():
                yes, calls, signals = replay(rows, policy)
                c[outcome(ok, yes)] += 1
                c["retry_carts"] += calls
                c["hold_reads"] += signals
    return {"matrix": costs, "expiry_revisit_ms": elapsed}


def report(fresh=None):
    tables = catalog()
    if fresh:
        initial, followup = fresh
        same(catalog(initial), tables, "new capture differs from archived CSVs")
        doc, extra = [
            json.loads((p / "through-1.json").read_bytes()) for p in (initial, followup)
        ]
    else:
        doc, extra = read(), read("-retry")
    return {"first": first(doc, tables), "retry": retry(extra, tables)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--fresh",
        nargs=2,
        type=Path,
        metavar=("FIRST_DIR", "RETRY_DIR"),
        help="Validate a new pair of local captures instead of the archived JSON.",
    )
    print(json.dumps(report(parser.parse_args().fresh), indent=2))


if __name__ == "__main__":
    main()
