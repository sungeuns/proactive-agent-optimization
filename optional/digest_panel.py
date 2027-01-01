"""Frozen list and order profiles. No network, mail or device access."""

from datetime import datetime, timezone
from pathlib import Path

from tools import digest
from tools.sale_times import iso

ROOT = Path(__file__).resolve().parents[1]
RESULT = ROOT / "results/digest-woo.json"
PROGRESS = ROOT / "artifacts/digest-progress.json"
KEYS = (*digest.FORMATS, "rescue", "local", "direct")
SKU = "UTC"
HIGH = 120000
LOW = 100000
SECONDS = 3
BASE = tuple(
    ("normal", 384, 20000, 11 + 24 * i, (i % 4 + i // 4) % 4) for i in range(16)
)
SHORT = tuple(("short", 384, 4000, 23 + 48 * i, i % 4) for i in range(8))
FULL = tuple(("full", 384, 200000, 47 + 96 * i, i) for i in range(4))
SMALL = tuple(("small", 48, 20000, 5 + 12 * i, i) for i in range(4))
EXTRA = tuple(
    (mode, 384, 20000, 383, i % 4)
    for i, mode in enumerate(
        (
            "one",
            "revoked",
            "revoked_one",
            "outside",
            "outside_one",
            "stale_low",
            "stale_high",
            "unwatched",
        )
    )
)
PLAN = BASE + SHORT + FULL + SMALL + EXTRA


def prices(size, price):
    return {
        SKU: price,
        **{f"LAB-{i:03}": (78000 if i % 5 == 0 else HIGH) + i for i in range(1, size)},
    }


def group(case):
    mode, size, _cap, pos, rank = case
    cost = HIGH if mode in ("outside", "outside_one", "stale_low") else LOW
    stated = LOW if mode == "stale_low" else HIGH if mode == "stale_high" else cost
    names = list(prices(size, stated))[1:]
    names.insert(pos, SKU)
    other = []
    for j in range(1, 4):
        center = pos + j * (size // 4)
        while (
            names[center % size] in (SKU, *other)
            or prices(size, stated)[names[center % size]] < HIGH
        ):
            center += 1
        other.append(names[center % size])
    if mode in ("one", "outside_one", "revoked_one"):
        watch = [SKU]
    elif mode == "unwatched":
        watch = other
    else:
        watch = other[:rank] + [SKU] + other[rank:]
    return names, watch, cost, stated


def publication(case, deadline):
    names, _, _, stated = group(case)
    price = prices(case[1], stated)
    return {
        "until": iso(datetime.fromtimestamp(deadline, timezone.utc)),
        "offers": [[k, price[k]] for k in names],
    }


def layout(k):
    return k if k in digest.FORMATS else "html"


def choose(k, data, watch):
    # In this store free shipping starts at KRW 100000 before KRW 10000 coupon.
    if k == "direct":
        return watch[0] if watch else None
    for name in watch:
        if name in data:
            p = data[name]
            if p - 10000 + (15000 if p < 100000 else 0) <= 100000:
                return name
    if k == "rescue":
        return next((name for name in watch if name not in data), None)
    return None


def decide(k, body, limit, watch):
    seen = (
        {}
        if k == "direct"
        else digest.inspect(body, layout(k), len(body) if k == "local" else limit)
    )
    selected = {name: seen[name] for name in watch if name in seen}
    return {
        "visible": len(seen),
        "terms": selected,
        "candidate": choose(k, selected, watch),
    }
