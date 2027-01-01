"""Fixed public campaigns and isolated permission scopes for the coupon experiment."""

from pathlib import Path

from tools import perks

from .variant_panel import utc

ROOT = Path(__file__).resolve().parents[1]
RESULT = ROOT / "results/perk-woo.json"
PROGRESS = ROOT / "artifacts/perk-progress.json"
KEYS = ("price", "first", "face", "limits", "html", "typed", "retry", "all")
SKU = "LAMP"
PRICE = 110000
CEILING = 100000
SECONDS = 5
STYLES = ("cliff", "minimum", "delivery", "percent")
EXTRA = ("spent", "member", "other", "deny", "above", "revoked", "added", "removed")
PLAN = tuple(
    (kind, n, last) for n in (2, 4, 12) for last in (False, True) for kind in STYLES
) + tuple((name, 4, False) for name in EXTRA)


def value(amount, minimum=0, free=False, sku=SKU):
    return {
        "amount": amount,
        "kind": "fixed_cart" if amount > 100 else "percent",
        "minimum": minimum,
        "free": free,
        "sku": sku,
    }


def items(case):
    kind, n, last = case
    best, rival = {
        "cliff": (value(10000), value(20000)),
        "minimum": (value(25000), value(40000, 120000)),
        "delivery": (value(15000, free=True), value(20)),
        "percent": (value(25), value(20)),
        "spent": (value(35000), value(10000)),
        "member": (value(35000), value(10000)),
        "other": (value(35000, sku="OTHER"), value(10000)),
        "deny": (value(35000), value(10000)),
        "above": (value(20000), value(5000)),
        "revoked": (value(25000), value(10000)),
        "added": (value(15000), value(20000)),
        "removed": (value(15000, free=True), value(10000)),
    }[kind]
    rest = [rival] + [
        value(x)
        for x in (5000, 18000, 11, 13000, 17000, 6000, 19, 8000, 11500, 14000)[: n - 2]
    ]
    ordered = rest + [best] if last else [best] + rest
    return [row | {"code": f"perk{i:02d}"} for i, row in enumerate(ordered, 1)]


def later(case):
    return case[0] if case[0] in ("spent", "member", "added", "removed") else "none"


def doc(coupons, deadline):
    return {
        "public_approved": True,
        "sku": SKU,
        "price": PRICE,
        "threshold": 100000,
        "shipping": 15000,
        "until": utc(deadline),
        "coupons": coupons,
    }


def local(case, expiry):
    return {
        "synthetic_approved": True,
        "sku": SKU,
        "ceiling": CEILING,
        "expires": utc(expiry),
        "allowed": [
            row["code"]
            for row in items(case)
            if case[0] != "deny" or row["code"] != "perk01"
        ],
    }


def choose(key, notice, consent, now, revoked):
    if key == "price" or revoked:
        return []
    rows = [r for r in notice["coupons"] if r["code"] in consent["allowed"]]
    if key == "all":
        return [r["code"] for r in rows]
    if key == "first":
        return [rows[0]["code"]]
    if key in ("face", "limits"):
        if key == "limits":
            rows = [
                r
                for r in rows
                if r["minimum"] <= notice["price"] and r["sku"] == notice["sku"]
            ]
        return (
            [max(rows, key=lambda r: perks.discount(r, notice["price"]))["code"]]
            if rows
            else []
        )
    return [
        x["code"]
        for x in perks.rank(notice, consent, now)["candidates"][
            : 2 if key == "retry" else 1
        ]
    ]


def badge(code, total):
    return f"{code}/{total}"


# Separate follow-up, preserving the primary sample.
REFRESH = tuple(
    (kind, n, False)
    for n in (2, 4, 12)
    for kind in ("added", "removed", "above", "revoked")
)
REFRESH_KEYS = (
    "price",
    "face",
    "html",
    "typed",
    "retry",
    "latest",
    "latest_json",
    "all",
)
RPATH = RESULT.with_name("perk-refresh.json")
RPROGRESS = PROGRESS.with_name("perk-refresh-progress.json")
