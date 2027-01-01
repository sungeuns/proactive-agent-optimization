"""One synthetic approval and three different sizes. No I/O."""

from datetime import datetime, timezone
from pathlib import Path

from tools import variants
from tools.sale_times import iso

ROOT = Path(__file__).resolve().parents[1]
RESULT = ROOT / "results/variant-woo.json"
PROGRESS = ROOT / "artifacts/variant-progress.json"
S, Q, K = "BED-SINGLE", "BED-QUEEN", "BED-KING"
KEYS = ("first", "html", "linked", "stored", "terms", "structured", "prefer", "pair")
CLOSED = {"fee": 15000, "minimum": 100000, "before_coupon": False}
PLAN = tuple(
    ("normal", q * 1000, k * 1000, before)
    for a, b in [
        (96, 100),
        (94, 100),
        (105, 110),
        (99, 110),
        (95, 110),
        (100, 105),
        (120, 109),
        (111, 112),
    ]
    for q, k in ((a, b), (b, a))
    for before in (False, True)
) + (
    ("only_queen", 96000, 100000, True),
    ("sold", 100000, 105000, True),
    ("stale_stock", 100000, 105000, True),
    ("stale_price", 96000, 100000, True),
    ("stale_rule", 96000, 100000, True),
    ("revoked", 94000, 100000, True),
    ("tie", 95000, 110000, True),
    ("single", 120000, 120000, False),
)
SECONDS = 4


def utc(n):
    return iso(datetime.fromtimestamp(n, timezone.utc))


def approval(case, expires):
    group = case[0]
    keys = [Q] if group == "only_queen" else [K, Q] if group == "tie" else [Q, K]
    return {
        "synthetic_approved": True,
        "group": "BED",
        "allowed": keys,
        "sizes": {k: k[4:] for k in keys},
        "ceiling": 100000,
        "coupon": 10000,
        "preference": "total",
        "expires": utc(expires),
    }


def catalog(case):
    mode, q, k, _ = case
    return [
        {
            "sku": sku,
            "size": sku[4:],
            "price": p,
            "stock": sku != Q or mode not in ("sold", "stale_stock"),
        }
        for sku, p in zip((S, Q, K), (80000, q, k), strict=True)
    ]


def notice(mode, items, terms, deadline):
    rows = [dict(v) for v in items]
    if mode == "stale_stock":
        rows[1]["stock"] = True
    if mode == "stale_price":
        rows[1]["price"], rows[2]["price"] = 100000, 120000
    return {
        "group": "BED",
        "revision": 2,
        "items": rows,
        "terms": CLOSED if mode == "stale_rule" else terms,
        "until": utc(deadline),
    }


def public(doc, k):
    show = k in ("terms", "structured", "prefer")
    return variants.render(
        doc if show else doc | {"terms": None}, k in ("linked", "structured")
    )


def choices(k, local, doc):
    if k == "first":
        return local["allowed"][:1]
    if k == "pair":
        return local["allowed"]
    if k == "stored":
        doc = doc | {"terms": CLOSED}
    if k == "prefer":
        local = local | {"preference": "priority"}
    return variants.candidates(local, doc)[:1]


def label(sku, amount):
    return f"{sku}/{amount}"
