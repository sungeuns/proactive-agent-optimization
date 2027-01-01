"""Compare WooCommerce method configuration, two projections and anonymous Store API rates."""

import argparse
import json
import socket
import subprocess
import sys
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch
from zipfile import ZipFile

from . import catch_renew_outbid_mapper as base
from .catch_renew_outbid_mapper import ROOT, f, need, replace, rt

PHP = Path(__file__).with_suffix(".php")
OUT = ROOT / "results/measured/catch-renew-twins-export.json"
PIN = "34083f9d26ff4b42ff8ad6760bc80c8e245eb7ba194357ff1faf11cb3f1595ad"
COUNTRIES = {
    "KR": [("04524", ""), ("63122", "")],
    "US": [("10001", "NY"), ("90210", "CA")],
}
PRICES = (99999, 100000, 100001)
FORMULA = "4000 * [qty]"


def plan():
    def paid(cost):
        return ["flat_rate", str(cost), None]

    def free(test="min_amount", minimum=100000):
        return ["free_shipping", str(minimum), test]

    def national(*methods, hide=False):
        return {"country": "KR", "zones": [[None, list(methods)]], "hide": hide}

    def regional(country, small, large):
        zones = [
            [zip_code, [paid(fee), free("min_amount", 100000 + j)]]
            for j, ((zip_code, _), fee) in enumerate(
                zip(COUNTRIES[country], (small, large), strict=True)
            )
        ]
        return {"country": country, "zones": zones, "hide": True}

    return {
        "below": national(paid(999), free()),
        "edge": national(paid(1000), free()),
        "paidFirst": national(paid(4000), free()),
        "freeFirst": national(free(), paid(4000)),
        "hide": national(paid(4000), free(), hide=True),
        "offByOne": national(paid(4001), free(), hide=True),
        "minPlusOne": national(paid(4000), free("min_amount", 100001), hide=True),
        "explicitZero": national(paid(0), free(), hide=True),
        "unconditional": national(free("", 0)),
        "onlyMinimum": national(free()),
        "formula": national(paid(FORMULA), free(), hide=True),
        "empty": national(),
        "coupon": national(paid(4000), free("both"), hide=True),
        "either": national(paid(4000), free("either"), hide=True),
        "paidOnly": national(paid(4000)),
        "alsoFree": national(paid(4000), free("", 0), hide=True),
        "krPost": regional("KR", 500, 700),
        "usPost": regional("US", 500, 700),
        "usLarge": regional("US", 4000, 4001),
    }


def sources():
    names = (
        "optional/woo/runtime.py",
        "optional/woo/patch.php",
        "optional/woo/bootstrap.php",
        "optional/woo/feed_export.py",
        "optional/catch_renew_outbid_mapper.py",
        str(PHP.relative_to(ROOT)),
    )
    return (
        {name: sha256((ROOT / name).read_bytes()).hexdigest() for name in names}
        | rt.PACKAGES
        | {f.PLUGIN.name: f.SHA256}
    )


def measure(labels):
    need(
        Path.cwd() == Path("/lab")
        and socket.if_nameindex() == [(1, "lo")]
        and not Path("/home").exists()
    )
    root = rt.HERE
    data = {"sources": sources(), "shops": {}}
    with TemporaryDirectory() as tmp, patch.object(rt, "HERE", Path(tmp)):
        need(sha256(f.PLUGIN.read_bytes()).hexdigest() == f.SHA256)
        with ZipFile(f.PLUGIN) as z:
            z.extractall(tmp)
        marker = "if ($role==='store_return')"
        route = "if ($role==='twins') require __DIR__.'/trial.php';\n"
        (rt.HERE / "bootstrap.php").write_text(
            replace((root / "bootstrap.php").read_text(), marker, route + marker)
        )
        (rt.HERE / "trial.php").write_bytes(PHP.read_bytes())
        for label in labels:
            setup = plan()[label]
            country = setup["country"]
            print(label, file=sys.stderr, flush=True)
            with rt.store() as run:
                versions = run("versions")
                need(run("twins", op="setup", amounts=PRICES, **setup) == [3])
                records = run("twins", op="map", country=country)
                carts = [
                    run(
                        "twins",
                        op="cart",
                        country=country,
                        zip=zipcode,
                        state=state,
                        price=price,
                    )
                    for zipcode, state in COUNTRIES[country][: len(setup["zones"])]
                    for price in PRICES
                ]
                data["shops"][label] = {
                    "versions": {
                        k: versions[k] for k in ("wordpress", "woocommerce", "php")
                    },
                    "setup": setup,
                    "mapping": records,
                    "carts": carts,
                    "end": run("twins", op="end"),
                }
    return data


def replay(labels=None):
    # Keep the exact namespace and read-only bindings used in the flat-rate experiment.
    def trial(cmd, **kwargs):
        need(cmd[-2:] == ["optional.catch_renew_outbid_mapper", "--inside"])
        kwargs["timeout"] = 550
        return subprocess.check_output(
            [
                *cmd[:-2],
                "optional.catch_renew_twins_export",
                "--inside",
                *(labels or []),
            ],
            **kwargs,
        )

    adapter = SimpleNamespace(DEVNULL=subprocess.DEVNULL, check_output=trial)
    with patch.object(base, "subprocess", adapter):
        return base.replay()


def won(money):
    need(money["currencyCode"] == "KRW")
    value = money["amountMicros"]
    need(isinstance(value, str) and value.isascii() and value.isdigit())
    amount, fraction = divmod(int(value), 1_000_000)
    need(not fraction)
    return amount


def rules(shop):
    """Decode only the two shapes exercised in this experiment."""
    country = shop["setup"]["country"]
    result = []
    for service in shop["mapping"]["services"]:
        need(service["active"] is True and service["deliveryCountries"] == [country])
        need(service["currencyCode"] == "KRW" and service["shipmentType"] == "DELIVERY")
        minimum = (
            won(service["minimumOrderValue"]) if "minimumOrderValue" in service else 0
        )
        (group,) = service["rateGroups"]
        need(not group.get("applicableShippingLabels"))
        if "singleValue" in group:
            need("mainTable" not in group)
            result.append((None, minimum, won(group["singleValue"]["flatRate"])))
        else:
            table = group["mainTable"]
            names = table["rowHeaders"]["postalCodeGroupNames"]
            need(len(names) == len(set(names)))
            for area, row in zip(names, table["rows"], strict=True):
                (cell,) = row["cells"]
                result.append((area, minimum, won(cell["flatRate"])))
    return result


def estimate(shop, cart):
    """Cheapest applicable projected rate. None is an abstention, never a waiver."""
    return min(
        (
            fee
            for area, minimum, fee in rules(shop)
            if area in (None, cart["zip"]) and cart["price"] >= minimum
        ),
        default=None,
    )


def native(methods, price, hide):
    # Independent quantity-one, no-coupon control using the original options.
    rates = []
    for kind, cost, mode in methods:
        if kind == "flat_rate":
            rates.append([kind, 4000 if cost == FORMULA else int(cost)])
        elif mode == "" or (mode in {"min_amount", "either"} and price >= int(cost)):
            rates.append([kind, 0])
    if hide and ["free_shipping", 0] in rates:
        rates = [["free_shipping", 0]]
    return [row + [index == 0] for index, row in enumerate(rates)]


def source_hint(mapping, code, price):
    """Experimental one-unit guest default using pre-conversion fields only."""
    matches = [
        zone["stored"]
        for zone in mapping["zones"]
        if not zone["postal"] or code in zone["postal"]
    ]
    if len(matches) != 1 or mapping["hide"] not in ("yes", "no"):
        return None
    available = []
    for kind, amount, mode in matches[0]:
        if not amount.isascii() or not amount.isdigit():
            return None
        if kind == "flat_rate" and mode is None:
            available.append(int(amount))
        elif kind == "free_shipping" and mode in ("", "min_amount"):
            if not mode or price >= int(amount):
                if mapping["hide"] == "yes":
                    available.insert(0, 0)
                else:
                    available.append(0)
        else:
            return None
    return available[0] if available else None


def expected_parser(methods):
    """Regression fingerprint for 3.14.0 only. Never use to recover the original fee."""
    rows = []
    for kind, cost, mode in methods:
        if kind == "flat_rate":
            if cost.isdigit():
                rows.append([int(format(int(cost), ",").split(",")[0]), None])
        elif mode != "both":
            rows.append([0, int(cost) if mode else None])
    return rows


def verify_map(mapping, setup):
    country = setup["country"]
    postal = country == "US"
    need(mapping["regions"] == (2 if postal else 0))
    need(mapping["hide"] == ("yes" if setup["hide"] else "no"))
    need(mapping["productShipping"] == {"shipping": [{"country": country}]})
    destinations = []
    by_area = {}
    for (code, methods), zone in zip(setup["zones"], mapping["zones"], strict=True):
        parsed = expected_parser(methods)
        need(
            zone
            == {"postal": [code] if code else [], "stored": methods, "parsed": parsed}
        )
        if methods:
            region = {"@type": "DefinedRegion", "addressCountry": country}
            if code:
                region["postalCode"] = [code]
            destinations.append(
                {"@type": "OfferShippingDetails", "shippingDestination": [region]}
            )
        # In these fixtures KR postcode zones collapse to the last national entry.
        area = code if postal else None
        fallback = max(
            (fee for fee, minimum in parsed if minimum is None), default=None
        )
        by_area[area] = [] if fallback is None else [(area, 0, fallback)]
        if fallback:
            by_area[area].extend(
                (area, minimum, fee) for fee, minimum in parsed if minimum
            )
    need(mapping["publicDetails"] == (destinations or None))
    return sorted(rule for rows in by_area.values() for rule in rows)


def validate(data):
    need(data["sources"] == sources() and set(data["shops"]) == set(plan()))
    stats = {
        "carts": 0,
        "quoted": 0,
        "projected": 0,
        "selectedMatch": 0,
        "cheapestMatch": 0,
        "changed": 0,
        "source": 0,
        "sourceMatch": 0,
        "shared": 0,
        "sharedProjectionMatch": 0,
    }
    for label, setup in plan().items():
        shop = data["shops"][label]
        need(shop["end"] == [0] and shop["setup"] == setup)
        need(
            shop["versions"]
            == {"wordpress": "7.2", "woocommerce": "11.4.1", "php": "8.5.4"}
        )
        need(sorted(rules(shop)) == verify_map(shop["mapping"], setup))
        cases = [
            (code or COUNTRIES[setup["country"]][0][0], methods, price)
            for code, methods in setup["zones"]
            for price in PRICES
        ]
        for (code, methods, price), cart in zip(cases, shop["carts"], strict=True):
            rates = native(methods, price, setup["hide"])
            selected = rates[0][1] if rates else None
            changed = ["free_shipping", 0, False] in rates
            need(
                cart
                == {
                    "price": price,
                    "zip": code,
                    "status": 201,
                    "rates": rates,
                    "selected": selected,
                    "needsShipping": bool(methods),
                    "matched": True,
                    "total": price + (selected or 0),
                    "afterSelection": price if changed else None,
                    "errors": 0,
                }
            )
            projected = estimate(shop, cart)
            hint = source_hint(shop["mapping"], code, price)
            if hint is not None:
                stats["source"] += 1
                stats["sourceMatch"] += hint == cart["selected"]
                if projected is not None:
                    stats["shared"] += 1
                    stats["sharedProjectionMatch"] += projected == cart["selected"]
            stats["carts"] += 1
            stats["changed"] += changed
            stats["quoted"] += selected is not None
            if projected is not None:
                need(rates)
                stats["projected"] += 1
                stats["selectedMatch"] += selected == projected
                stats["cheapestMatch"] += projected == min(r[1] for r in rates)
    return stats


def read():
    raw = OUT.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    return json.loads(raw)


def main():
    if sys.argv[1:2] == ["--inside"]:
        print(json.dumps(measure(sys.argv[2:] or plan())))
        return
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--replay", action="store_true")
    args = cli.parse_args()
    data = read()
    counts = validate(data)
    if args.replay:
        need(replay() == data)
    print(len(data["shops"]), "WooCommerce stores", counts)


if __name__ == "__main__":
    main()
