"""Compare the local Google for WooCommerce promotion mapper with exact guest carts."""

import argparse
import json
import zipfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

from tools.sale_times import require, unique

from . import allowance as a
from . import bookmark as b
from . import recheck_coupon as rc
from .woo.feed_export import PLUGIN, SHA256, VERSION

ROOT = b.runtime.ROOT
PHP = Path(__file__).with_suffix(".php")
PLAN = ROOT / "research/roster-native-plan.ko.md"
OUT = ROOT / "results/measured/roster-native.json"
HOOK = """
if ($role==='roster_read' || $role==='roster_change') {
    $GLOBALS['wp_filter']['wp_loaded'][PHP_INT_MAX][]=[
        'function'=>static function() use ($role,$input) {
            require_once _LAB_PHP_;
            if ($role==='roster_change') roster_change($input['stage']);
            ow_reply(roster_snapshot());
        },'accepted_args'=>0];
}
""".replace("_LAB_PHP_", json.dumps(str(PHP)))


@contextmanager
def shop(extra_hook=""):
    """Keep the verified mapper outside WordPress and merchant accounts disconnected."""
    unpack = b.runtime.unpack

    def prepare(dest):
        unpack(dest)
        with PLUGIN.open("rb") as fp:
            require(sha256(fp.read()).hexdigest() == SHA256)
            fp.seek(0)
            with zipfile.ZipFile(fp) as z:
                z.extractall(dest)

    with (
        patch.object(b.runtime, "unpack", prepare),
        patch.object(a, "BOOT", a.BOOT + HOOK + extra_hook),
        b.shop(allowance=True) as store,
    ):
        yield store


PIN = "00b06322661cad2c0501e74226df654f0fe1d00ae671b0b4e9bb1856ba138b63"
STAGES = [
    "both",
    "all",
    "last",
    "deny",
    "mixed",
    "overlap",
    "plus",
    "unlisted",
    "email",
    "cap",
    "spent",
    "person",
    "draft",
    "expired",
    "unset",
    "withdrawn",
    "restored",
]


def sources():
    return {
        str(p.relative_to(ROOT)): sha256(p.read_bytes()).hexdigest()
        for p in [
            PLAN,
            PHP,
            rc.PHP,
            ROOT / "optional/woo/fixture.php",
            ROOT / "optional/woo/rest.php",
            ROOT / "optional/url_woo.php",
        ]
    }


def measure():
    d = {"sources": sources(), "plugin": VERSION, "sha256": SHA256, "states": {}}
    with shop() as (ask, req), ThreadPoolExecutor(max_workers=4) as pool:
        idx = a.setup(ask, req)
        d["versions"] = ask("versions")
        d["terms"] = ask("terms", cost=15000, threshold=94200, before_coupon=False)
        items = list(idx["rows"].values())

        def cart(item):
            return rc.project(b.guest(ask, item["id"]), item["sku"])

        for stage in STAGES:
            r = ask("roster_change", stage=stage)
            offers = r.pop("offers")
            if stage == "both":
                d["offers"] = offers
            require(offers == d["offers"])
            r["approved"] = stage != "withdrawn"
            r["carts"] = list(pool.map(cart, items))
            d["states"][stage] = r
            print(
                stage,
                r["support"],
                r["same"],
                r["outside"],
                [i for i, v in enumerate(r["mapped"], 1) if v],
                [i for i, v in enumerate(r["carts"], 1) if v],
                flush=True,
            )
        d["orders"] = ask("orders")["count"]
    return d


AT = datetime.fromisoformat("2026-12-27T15:15:06+00:00")
CREATED = "2026-12-01T10:02:03Z"
EXPIRES = "2030-01-02T10:02:03Z"
PRODUCTS = list(range(20, 32))
OFFERS = {
    f"L-BULK{i:03d}": {
        "offerId": f"gla_{pid}",
        "contentLanguage": "en",
        "feedLabel": "KR",
    }
    for i, pid in enumerate(PRODUCTS, 1)
}
SOURCE = {
    "published": True,
    "kind": "fixed_cart",
    "amount": "10000",
    "free": False,
    "individual": True,
    "limited": False,
    "spent": False,
    "perUser": False,
    "email": False,
    "other": False,
    "created": CREATED,
    "expires": EXPIRES,
}


def native(name):
    include, exclude = {
        "all": ([], []),
        "last": ([31], []),
        "deny": ([], [25, 26]),
        "mixed": ([25, 31], [26]),
        "overlap": ([25, 31], [25]),
        "plus": (None, None),
        "unlisted": (None, None),
    }.get(name, ([25, 31], []))
    changes = {
        "email": {"email": True},
        "cap": {"limited": True},
        "spent": {"limited": True, "spent": True},
        "person": {"perUser": True},
        "draft": {"published": False},
        "expired": {"expires": "2026-12-02T10:02:03Z"},
        "unset": {"expires": None},
    }
    return SOURCE | {"include": include, "exclude": exclude} | changes.get(name, {})


def expected(source):
    """Independent expectation for this one redacted, synthetic mapping."""
    allow, deny = source["include"], source["exclude"]
    if allow is None or deny is None:
        return None
    expiry = source["expires"]
    if expiry is None:
        end = (datetime.fromisoformat(CREATED) + timedelta(days=183)).isoformat()
    else:
        end = (
            datetime.fromisoformat(expiry)
            .astimezone(timezone(timedelta(hours=9)))
            .isoformat()
        )
    attrs = {
        "offerType": "GENERIC_CODE",
        "genericRedemptionCode": "EXAMPLE-ONLY",
        "couponValueType": "MONEY_OFF",
        "longTitle": "10000 KRW off",
        "productApplicability": "SPECIFIC_PRODUCTS"
        if allow or deny
        else "ALL_PRODUCTS",
        "promotionDestinations": ["SHOPPING_ADS", "FREE_LISTINGS"],
        "promotionEffectiveTimePeriod": {
            "startTime": datetime.fromisoformat(CREATED).isoformat(),
            "endTime": end,
        },
        "moneyOffAmount": {"amountMicros": "10000000000", "currencyCode": "KRW"},
    }
    if allow:
        attrs["itemIdInclusion"] = [f"gla_{pid}" for pid in allow]
    if deny:
        attrs["itemIdExclusion"] = [f"gla_{pid}" for pid in deny]
    return {
        "promotionId": "gla_16",
        "contentLanguage": "en",
        "targetCountry": "KR",
        "redemptionChannel": ["ONLINE"],
        "attributes": attrs,
    }


def same(a, b):
    return json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)


def eligible(row, at=AT):
    if (
        row["support"] is not True
        or row["country_supported"] is not True
        or row["outside"] is not False
    ):
        return False
    times = row["promo"]["attributes"]["promotionEffectiveTimePeriod"]
    return (
        datetime.fromisoformat(times["startTime"])
        <= at
        < datetime.fromisoformat(times["endTime"])
    )


def projection(row, offers, at=AT):
    """Only this fixture, no cart data, no omitted controls or implicit permission."""
    try:
        if (
            row["approved"] is not True
            or not same(offers, OFFERS)
            or not eligible(row, at)
        ):
            return None
        s = row["source"]
        include, exclude = s["include"], s["exclude"]
        if not same(s, SOURCE | {"include": include, "exclude": exclude}) or not same(
            row["promo"], expected(s)
        ):
            return None
        for ids in (include, exclude):
            if (
                type(ids) is not list
                or len(set(ids)) != len(ids)
                or not all(type(x) is int and x in PRODUCTS for x in ids)
            ):
                return None
        attrs = row["promo"]["attributes"]
        allow = attrs.get("itemIdInclusion", [])
        deny = attrs.get("itemIdExclusion", [])
        flags = []
        for sku in OFFERS:
            oid = offers[sku]["offerId"]
            flags.append((not allow or oid in allow) and oid not in deny)
        return flags
    except (KeyError, TypeError, ValueError, OverflowError):
        return None


def report(data):
    result = {}
    for mode in ("membership", "supportedTimed", "guarded"):
        counts = {
            "stages": 0,
            "checks": 0,
            "wrong": 0,
            "wrongStages": [],
            "withdrawn": 0,
            "held": [],
            "withinBudget": 0,
        }
        for name, row in data["states"].items():
            mask = row["mapped"]
            if mode == "supportedTimed" and not eligible(row):
                mask = None
            if mode == "guarded":
                mask = projection(row, data["offers"])
            if mask is None:
                counts["held"].append(name)
                continue
            counts["stages"] += 1
            counts["checks"] += len(mask)
            counts["withdrawn"] += int(not row["approved"])
            wrong = sum(
                bool(cart) != v for cart, v in zip(row["carts"], mask, strict=True)
            )
            counts["wrong"] += wrong
            if wrong:
                counts["wrongStages"].append(name)
            if rc.winner(row["carts"]):
                counts["withinBudget"] += 1
        result[mode] = counts
    result["identical"] = [name for name, row in data["states"].items() if row["same"]]
    result["carts"] = sum(len(row["carts"]) for row in data["states"].values())
    return result


def check(data):
    require(data["sources"] == sources() and data["orders"] == 0)
    require((data["plugin"], data["sha256"]) == (VERSION, SHA256))
    require(
        data["versions"]["woocommerce"] == "11.4.1"
        and data["versions"]["wordpress"] == "7.2"
    )
    require(data["terms"] == {"fee": 15000, "minimum": 94200, "before_coupon": False})
    require(same(data["offers"], OFFERS) and list(data["states"]) == STAGES)
    for name, row in data["states"].items():
        source = native(name)
        promo = expected(source)
        require(same(row["source"], source) and same(row["promo"], promo))
        require(
            row["support"] is (name != "email") and row["country_supported"] is True
        )
        require(
            row["outside"] is (promo is None)
            and row["approved"] is (name != "withdrawn")
        )
        require(row["same"] is same(promo, expected(native("both"))))
        applicable = {
            "all": set(PRODUCTS),
            "deny": set(PRODUCTS) - {25, 26},
            "last": {31},
            "overlap": {31},
            "plus": {31},
            "unlisted": set(),
        }.get(name, {25, 31})
        mask = [pid in applicable for pid in PRODUCTS]
        require(same(row["native"], mask) and same(row["mapped"], mask))
        blocked = name in {"email", "spent", "draft", "expired"}
        carts = []
        for i, ok in enumerate(mask):
            net = 90200 + 800 * i
            fee = 0 if net >= 94200 else 15000
            carts.append([10000, fee, net + fee] if ok and not blocked else None)
        require(same(carts, row["carts"]))
        safe = name in {"both", "all", "last", "deny", "mixed", "overlap", "restored"}
        require(same(projection(row, data["offers"]), mask if safe else None))
    return report(data)


def load():
    raw = OUT.read_bytes()
    require(sha256(raw).hexdigest() == PIN)
    d = json.loads(raw, object_pairs_hook=unique)
    check(d)
    return d


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument(
        "--measure",
        action="store_true",
        help="Recreate the offline shop and compare all 204 carts.",
    )
    args = cli.parse_args()
    saved = load()
    if args.measure:
        live = measure()
        check(live)
        require(same(saved, live))
    print(json.dumps(report(saved), indent=2))


if __name__ == "__main__":
    main()
