"""Factorial crossover. Zero indexing in records; public KRW unit prices."""

import json
from itertools import permutations, product

SKUS = tuple("OW-" + x for x in "ABCDEFGH")
ZONE = "04524"
GROUPS = tuple(product(("html", "json"), (False, True), (False, True)))
MAIN = {"".join(map(str, p)): p for p in permutations((2, 4, 6))}
SCENES = {
    **MAIN,
    "tie": (6, 6, 6),
    "held": (6, 4, 2),
    "fee": (6, 6, 4),
    "direct": (6, 4, 2),
}


def arm(i, j, reverse):
    return GROUPS[((i + j) if not reverse else (7 - i - j)) % 8]


def policy(scene):
    return [
        {
            "sku": k,
            "goal": "return"
            if k == "OW-E" or (k == "OW-B" and scene != "direct")
            else "save",
            "cap": 100000,
            "minimum": 1000,
        }
        for k in SKUS
    ]


def stages(scene):
    prices = [
        [96, 96, 96, 95, 96, 96, 96, 96],
        [96, 96 if scene == "direct" else 97, 96, 97, 96, 96, 96, 96],
        [
            95,
            95 if scene == "direct" else 96,
            95,
            95,
            95,
            95 if scene == "fee" else 96,
            95,
            97,
        ],
    ]
    for i, p in enumerate(prices):
        final = i == 2
        ends = (*SCENES[scene], 6, 6, 2, 6, 6) if final else (30,) * 8
        yield {
            "prices": dict(zip(SKUS, [x * 1000 for x in p], strict=True)),
            "ends": dict(zip(SKUS, ends, strict=True)),
            "rates": {"04524": 4000, "63122": 4001},
            "reserve": "OW-C" if final and scene == "held" else None,
            "out": None,
            "extra": "OW-F" if final and scene == "fee" else "",
        }


def document(product, fmt, timed):
    offer = product["offer"].copy()
    if fmt == "json":
        if not timed:
            del offer["validThrough"]
        return json.dumps(offer, separators=(",", ":"), ensure_ascii=False)
    iso = offer["validThrough"]
    return product["html"] + (f' <time datetime="{iso}">{iso}</time>' if timed else "")


def read(page, fmt, timed):
    from tools.offerwatch_renew_clock import parse_price

    ends = {}
    items = []
    size = 0
    for k, p in page["catalog"].items():
        raw = document(p, fmt, timed)
        unit, end = parse_price(raw, fmt)
        size += len(raw.encode())
        if unit != p["unit"] or end != (p["until"] if timed else None):
            raise ValueError("Unmatched native price")
        items.append({"sku": k, "price": unit + 4000, "available": True})
        ends[k] = end
    return (
        {"shop": "demo", "zone": ZONE, "at": page["ready"], "items": items},
        ends,
        size,
    )
