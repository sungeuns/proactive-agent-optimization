"""Measure the effect of falling below a saved free shipping minimum."""

import os
import socket
import sys
import tempfile
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_outbid_live as base
from .catch_renew_outbid_live import HERE, compact, http, need, runtime, shop

GRID = base.PLANS
MIXED = ("left4", "left5", "right4", "right5", "edge")
CONTROL = ("off", "mismatch", "region", "late", "changed", "stale")
LANES = [
    (f, p, 0)
    for f in ("html", "json")
    for p in ("unit", "free", "one", "rules", "current")
]
render = base.page
paired = base.episode
persist = base.save
calibration = base.calibrate


def calibrate(screens):
    # Allow every screen time to stabilize before a calibration notice clears.
    images = calibration(screens[:3])
    for offset in range(3, len(screens), 3):
        need(calibration(screens[offset : offset + 3]) == images)
    return images


def config(case, reverse):
    threshold = [100000, 100000]
    if case == "edge":
        items = [99999, 100000]
        costs = [4000, 4000]
    elif case in MIXED:
        i = int(case.startswith("right"))
        items = [95000, 95000]
        items[i] = threshold[i] = 99000
        costs = [int(case[-1]) * 1000] * 2
    else:
        a, l, r = map(int, case if case in GRID else "211")
        items = [95000 + 500 * a, 97000 - 500 * a]
        costs = [100000 - p - k * 1000 for p, k in zip(items, (l, r), strict=True)]
    before = [(p, [threshold[j], costs[j]]) for j, p in enumerate([100000, 101000])]
    after = [
        (p, [100000, 5000, True] if not j and case == "changed" else None)
        for j, p in enumerate(items)
    ]
    return (before[::-1], after[::-1]) if reverse else (before, after)


def document(v, fmt):
    m, p = v["minimum"], v["paid"]
    if fmt == "html":
        return f"<p>KR 04524 · {m:,}원 이상 무료배송 · 미만 {p:,}원</p>"

    def band(limits, cost):
        return {
            "@type": "ShippingConditions",
            "shippingDestination": {
                "@type": "DefinedRegion",
                "addressCountry": "KR",
                "postalCode": "04524",
            },
            "orderValue": {"@type": "MonetaryAmount", "currency": "KRW", **limits},
            "shippingRate": {
                "@type": "MonetaryAmount",
                "currency": "KRW",
                "value": cost,
            },
        }

    return compact(
        {
            "@context": "https://schema.org",
            "@type": "ShippingService",
            "shippingConditions": [
                band({"minValue": 0, "maxValue": m - 1}, p),
                band({"minValue": m}, 0),
            ],
        }
    )


def key(v):
    raw = f"{v['sku']}|KR|04524|guest|1|KRW|{v['minimum']}|{v['paid']}"
    return sha256(raw.encode()).hexdigest()[:24]


def expose(policy, reverse, j):
    return policy == "rules" or policy == "one" and j == int(reverse)


def page(fmt, policy, rev, views, case, reverse):
    data = render(
        fmt, "both" if policy == "current" else "unit", rev, views, case, reverse
    )
    if policy == "free":
        data["meta"]["free"] = [v["rate"] == 0 for v in views]
    if policy in ("one", "rules"):
        data["meta"]["keys"] = [
            key(v) if expose(policy, reverse, j) else None for j, v in enumerate(views)
        ]
    return data


def episode(stores, screens, pool, proc, case, rev, reverse):
    opened = [None, None]

    def wrap(j, ask):
        def call(role, **options):
            row = ask(role, **options)
            if role == "shelf" and not options["view"]:
                opened[j] = row
            return row

        return call

    records = []

    def save(path, data):
        if path.name.endswith("-consent") and "tables" not in data:
            fmt, policy, _ = LANES[len(records)]
            tables = [
                document(v, fmt) if expose(policy, reverse, j) else None
                for j, v in enumerate(opened)
            ]
            records.append(tables)
            data = {**data, "tables": tables}
        persist(path, data)

    contexts = [(wrap(j, s[0]), *s[1:]) for j, s in enumerate(stores)]
    with patch.object(base, "save", save):
        result = paired(contexts, screens, pool, proc, case, rev, reverse)
    need(len(records) == len(LANES) and opened == result["enrollment"])
    return result | {"tables": records}


def main(mode):
    need(
        mode in ("first", "repeat", "probe")
        and socket.if_nameindex() == [(1, "lo")]
        and not Path("/home").exists()
        and Path.cwd() == Path("/lab")
    )
    os.umask(0o077)
    root = runtime.HERE
    tag = "if ($role==='store_return')"
    hook = "if ($input['op']==='close')"
    src = (root / "bootstrap.php").read_text()
    shelf = http.SHELF.read_text()
    original = "$s[0]['method_id']==='flat_rate'"
    need(src.count(tag) == shelf.count(hook) == shelf.count(original) == 1)
    shelf = shelf.replace(
        original,
        "$s[0]['method_id']===((int)$s[0]['price']===0?'free_shipping':'flat_rate')",
    )
    ext = (HERE / "catch_renew_twins.php").read_text().removeprefix("<?php")
    with (
        tempfile.TemporaryDirectory() as tmp,
        patch.object(runtime, "HERE", Path(tmp)),
        patch.object(http, "SHELF", Path(tmp) / "cart.php"),
        patch.multiple(
            base,
            config=config,
            page=page,
            episode=episode,
            calibrate=calibrate,
            PLANS=GRID + MIXED,
            CONTROL=CONTROL,
            LANES=LANES,
        ),
    ):
        http.SHELF.write_text(shelf)
        (runtime.HERE / "bootstrap.php").write_text(src.replace(tag, shop.HOOK + tag))
        (runtime.HERE / "shelf.php").write_text(shelf.replace(hook, ext + hook))
        (runtime.HERE / "patch.php").write_bytes((root / "patch.php").read_bytes())
        result = base.run(root, mode)
    print(compact(result))


if __name__ == "__main__":
    main(sys.argv[1])
