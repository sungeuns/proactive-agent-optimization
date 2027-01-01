"""Isolated WooCommerce feed comparison. No live contacts or real accounts."""

import json
import re
import sys
import tempfile
import time
import zipfile
from collections import Counter, defaultdict
from datetime import datetime
from itertools import combinations
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_quotepulse_plugin as lab

ROOT = lab.ROOT
FIXTURE = Path(__file__).with_suffix(".php")
STAGE = ROOT / "artifacts/ow-feedbridge-mapping"
GLA = ROOT / "artifacts/google-listings-and-ads.3.14.0.zip"
GLA_SHA = "45760235aae84dfbc37cd82858c7678f339cf954cb84fc3389f32062888f74de"
OUT = ROOT / "results/measured/catch-renew-feedbridge-mapping.json"
FUTURE = [
    int(datetime.fromisoformat(x).timestamp())
    for x in ("2032-01-02T01:02:17+00:00", "2032-01-02T03:04:59+00:00")
]
RULES = {
    "off": [0, 2, 10],
    "ten": [1, 2, 10],
    "three": [1, 2, 3],
    "otherQty": [1, 3, 10],
    "restore": [1, 2, 10],
    "remove": [0, 2, 10],
}


def need(flag):
    if not flag:
        raise ValueError("FeedBridge mapper observation mismatch")


def capture(reverse):
    from .woo import runtime

    need(lab.sha(GLA.read_bytes()) == GLA_SHA)
    original = runtime.unpack

    def unpack(dest):
        original(dest)
        with zipfile.ZipFile(GLA) as z:
            need(
                all(
                    k.startswith("google-listings-and-ads/")
                    and ".." not in Path(k).parts
                    for k in z.namelist()
                )
            )
            z.extractall(dest)

    rows = []
    with (
        patch.object(lab, "FIXTURE", FIXTURE),
        patch.object(runtime, "unpack", unpack),
        lab.shop() as run,
    ):
        need(run("configure", True))

        def observe(name):
            before = time.time_ns() // 1000000
            row = run("read", int(reverse))
            after = time.time_ns() // 1000000
            rows.append({"name": name, "before": before, "after": after, **row})
            print(
                reverse,
                name,
                row["guest"]["cart"]["total"],
                row["rule"],
                len(row["coupons"]),
                file=sys.stderr,
                flush=True,
            )

        for name, params in RULES.items():
            run("write", params)
            observe(name)
        need(run("schedule", FUTURE))
        observe("future")
        start = int(time.time()) + 6
        need(run("schedule", [start, start + 4]))
        observe("prior")
        time.sleep(max(0, start + 0.1 - time.time()))
        observe("during")
        time.sleep(max(0, start + 5.1 - time.time()))
        observe("after")
        run("write", RULES["off"])
        need(run("native", FUTURE))
        observe("native")
        need(run("native", None))
        observe("clear")
        need(run("coupon", FUTURE[1]))
        observe("coupon")
    return {"reverse": reverse, "start": start, "rows": rows}


def collect():
    return {
        "gla": GLA_SHA,
        "flycart": lab.ZIP,
        "fixture": lab.sha(FIXTURE.read_bytes()),
        "trials": [capture(flag) for flag in (False, True)],
    }


def measure():
    STAGE.mkdir(exist_ok=True)
    data = collect()
    with tempfile.NamedTemporaryFile(
        "w", prefix="run-", suffix=".json", dir=STAGE, delete=False
    ) as out:
        json.dump(data, out, sort_keys=True, indent=2)
        out.write("\n")
    print(Path(out.name).name, file=sys.stderr)
    return data


def table_total(guest, *, match_quantity=True):
    """Only the lab's exact public quantity-table rendering is supported."""
    text = guest["surface"]
    need(text == guest["table"] and guest["units"] == [96000, 97000])
    if not text:
        return 289000
    match = re.fullmatch(
        r"Title Range Discount QuotePulse local ([23]) ([0-9]+)% &#8361;([0-9,]+)", text
    )
    need(match is not None)
    qty, pct, price = match.groups()
    unit = 96000 - 960 * int(pct)
    need(price == f"{unit:,}")
    return 2 * (unit if qty == "2" or not match_quantity else 96000) + 97000


def counts(values, truth):
    def entries(seq):
        return {i for i in range(1, len(seq)) if seq[i - 1] > 280000 >= seq[i]}

    actual = entries(truth)
    seen = entries(values)
    zipped = list(zip(truth, values, strict=True))
    exact = {i for i in seen & actual if values[i] == truth[i]}
    return {
        "equal": sum(a == b for a, b in zipped),
        "falseLow": sum(b <= 280000 < a for a, b in zipped),
        "falseHigh": sum(a <= 280000 < b for a, b in zipped),
        "trueEntries": len(actual),
        "exactEntries": len(exact),
        "extraEntries": len(seen - exact),
    }


def summarize(rows):
    """Count indistinguishable inputs on Flycart states, excluding controls."""
    classes = defaultdict(list)
    actual = []
    feed = []
    table = []
    blind = []
    checks = []
    current = []
    previous_surface = None
    for row in rows:
        products = [row["products"][sku]["input"] for sku in ("OW-Q", "OW-S")]
        key = json.dumps([products, row["coupons"]], sort_keys=True)
        basket = row["guest"]["cart"]["total"]
        classes[key].append(basket)
        actual.append(basket)
        x, y = [int(p["productAttributes"]["price"]["amountMicros"]) for p in products]
        feed.append((2 * x + y) // 1000000)
        table.append(table_total(row["guest"]))
        blind.append(table_total(row["guest"], match_quantity=False))
        if previous_surface != row["guest"]["surface"]:
            checks.append(row["name"])
            previous_surface = row["guest"]["surface"]
            latest = basket
        current.append(latest)
    pairs = [pair for group in classes.values() for pair in combinations(group, 2)]
    return {
        "states": len(actual),
        "distinctInputs": len(classes),
        "distinctTotals": len(set(actual)),
        "pairsWithSameInputs": len(pairs),
        "differentTotals": sum(a != b for a, b in pairs),
        "differentEligibility": sum((a <= 280000) != (b <= 280000) for a, b in pairs),
        "maxExactWithoutContext": sum(
            max(Counter(g).values()) for g in classes.values()
        ),
        "maxEligibilityWithoutContext": sum(
            max(Counter(x <= 280000 for x in g).values()) for g in classes.values()
        ),
        "unitArithmetic": counts(feed, actual),
        "quantityTable": counts(table, actual),
        "ignoringQuantity": counts(blind, actual),
        "onTableChange": {"cartReads": checks, **counts(current, actual)},
    }


PIN = "2d63ec461b3b37de7b91b90f52deb4f71c85fe2892e8db7df58e76e28f71b73f"
ORDER = [*RULES, "future", "prior", "during", "after", "native", "clear", "coupon"]


def frozen():
    raw = OUT.read_bytes()
    need(lab.sha(raw) == PIN)
    return json.loads(raw)


def expected_price(rate):
    return {"currencyCode": "KRW", "amountMicros": str(rate * 1000000)}


def validate_inputs(row, base):
    native = row["name"] == "native"
    need(row["sameAfterCart"] is True)
    need(set(row["products"]) == {"OW-Q", "OW-S"})
    for i, sku in enumerate(("OW-Q", "OW-S")):
        data = row["products"][sku]
        price = 96000 + i * 1000
        on_sale = native and i == 0
        need(
            data["native"]
            == {
                "price": price,
                "sale": "86400" if on_sale else "",
                "from": FUTURE[0] if on_sale else None,
                "to": FUTURE[1] if on_sale else None,
            }
        )
        body = data["input"]
        need(
            body["offerId"] == f"gla_{10 + i}"
            and body["feedLabel"] == "KR"
            and body["contentLanguage"] == "en"
        )
        attrs = body["productAttributes"]
        need(
            attrs["availability"] == "IN_STOCK"
            and attrs["price"] == expected_price(price)
        )
        need(attrs["shipping"] == [{"country": "KR", "price": expected_price(0)}])
        changes = (
            {
                "salePrice": expected_price(86400),
                "salePriceEffectiveDate": {
                    "startTime": "2032-01-02T10:02:17+09:00",
                    "endTime": "2032-01-02T12:04:59+09:00",
                },
            }
            if on_sale
            else {}
        )
        initial = base[sku]["input"]
        need(
            {"salePrice", "salePriceEffectiveDate"}.isdisjoint(
                initial["productAttributes"]
            )
        )
        # Compare the complete attribute map, not a chosen price subset.
        need(
            body
            == {
                **initial,
                "productAttributes": {**initial["productAttributes"], **changes},
            }
        )
    need(
        row["coupons"]
        == (
            [
                {
                    "attributes": {
                        "couponValueType": "PERCENT_OFF",
                        "itemIdInclusion": ["gla_10"],
                        "percentOff": "10",
                        "productApplicability": "SPECIFIC_PRODUCTS",
                    },
                    "native": {
                        "amount": "10.00",
                        "discount_type": "percent",
                        "id": 12,
                        "product_ids": [10],
                    },
                }
            ]
            if row["name"] == "coupon"
            else []
        )
    )


def validate_trial(trial, reverse):
    need(trial["reverse"] is reverse)
    rows = trial["rows"]
    need([r["name"] for r in rows] == ORDER)
    anchor = trial["start"]
    last = 0
    for row in rows:
        name = row["name"]
        need(row["versions"] == ["7.2", "11.4.1", "2.6.18", "8.5.4"])
        need(last < row["before"] < row["after"] < FUTURE[0] * 1000)
        last = row["after"]
        enabled, qty, pct = RULES.get(name, RULES["off"])
        raw = [enabled, None, None]
        if name == "future":
            raw = [1, *[x + 32400 for x in FUTURE]]
        if name in ("prior", "during", "after"):
            raw = [1, anchor + 32400, anchor + 32404]
            if name == "prior":
                need(row["after"] < anchor * 1000)
            elif name == "during":
                need(
                    anchor * 1000 <= row["before"]
                    and row["after"] < (anchor + 5) * 1000
                )
                enabled = 1
            else:
                need(row["before"] >= (anchor + 5) * 1000)
        need(row["rule"] == raw)
        validate_inputs(row, rows[0]["products"])
        expected = 96000 - 960 * pct if enabled and qty == 2 else 96000
        total = expected * 2 + 97000
        guest = row["guest"]
        need(guest["html"] == rows[0]["guest"]["html"])
        need(
            guest["surface"]
            == (
                f"Title Range Discount QuotePulse local {qty} {pct}% &#8361;{96000 - 960 * pct:,}"
                if enabled
                else ""
            )
        )
        need(table_total(guest) == total)
        need(
            guest["cart"]
            == {
                "lines": [[2, expected, expected * 2], [1, 97000, 97000]],
                "steps": [97000 if reverse else expected * 2, total],
                "raw": [[6, expected * 1000000], [6, 97000000000]],
                "total": total,
            }
        )
    return summarize(rows[:10])


def replay(data):
    need(data["gla"] == GLA_SHA and data["flycart"] == lab.ZIP)
    need(data["fixture"] == lab.sha(FIXTURE.read_bytes()))
    first, second = data["trials"]
    result = validate_trial(first, False)
    need(result == validate_trial(second, True))
    for a, b in zip(first["rows"], second["rows"], strict=True):
        need(a["products"] == b["products"] and a["coupons"] == b["coupons"])
        need(a["guest"]["cart"]["lines"] == b["guest"]["cart"]["lines"])
    return {
        "installations": 2,
        "readsPerInstallation": len(ORDER),
        "flycartPerInstallation": result,
    }


def main(args):
    if not args:
        data = frozen()
    elif args == ["--live"]:
        data = measure()
    else:
        raise SystemExit(
            "usage: python3 -B -S -m optional.catch_renew_feedbridge_mapping [--live]"
        )
    print(json.dumps(replay(data), sort_keys=True))


if __name__ == "__main__":
    main(sys.argv[1:])
