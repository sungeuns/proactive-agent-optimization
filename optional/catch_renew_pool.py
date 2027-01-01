"""Reproduce HTTP bytes, candidate IDs and phase sensitivity for public price polling."""

import json
import sys
from collections import Counter
from hashlib import sha256
from itertools import product

from tools import offerwatch_renew_pool as agent

from . import catch_renew_pool_capture as lab
from . import catch_renew_pool_http as http

PIN = "0a3fa8a4972216916fa9d69b892c47f21f6e7ab0c7c6d144d8646762c0cc7a85"
OUT = lab.RAW.with_name("catch-renew-pool.json")
MODES = ("first", "repeat")
COSTS = (0, 100, 250, 500)
require = http.require


def watches(p):
    """One hundred local interests, including lower limits and stale consent."""
    return [
        {
            "id": f"{p['sku']}.{i:02}",
            "sku": p["sku"],
            "cap": 99_999 if 60 <= i < 70 else 105_000 if 70 <= i < 80 else 100_000,
            "since": p["start"] + 1 if i >= 90 else 0,
            "end": p["start"] - 1 if 80 <= i < 90 else 15_000,
        }
        for i in range(http.N)
    ]


def truth(offers):
    return {
        w["id"]: p
        for p in offers
        for w in watches(p)
        if p["available"]
        and p["price"] <= w["cap"] < p["before"]
        and w["since"] <= p["start"] < w["end"]
    }


def short(p):
    return p["until"] - p["start"] <= 1000


def candidate_at(p, scene, step, phase=0):
    # Independent schedule oracle. Every product has a baseline before the sale.
    t = p["start"] + (phase - p["start"]) % step
    while http.blocked(scene, t):
        t += step
    return t if t < min(p["until"], http.DURATION) else None


def phases(offers, scene, step):
    """Count distinct SKU sales once per run, without treating clones as trials."""
    by_sku = {p["sku"]: p for p in truth(offers).values()}
    counts = {str(delay): [] for delay in COSTS}
    for phase in range(step):
        found = [
            (p, candidate_at(p, scene, step, phase))
            for p in by_sku.values()
            if short(p)
        ]
        for delay in COSTS:
            counts[str(delay)].append(
                sum(t is not None and t + delay < p["until"] for p, t in found)
            )
    return {
        k: {
            "min": min(v),
            "max": max(v),
            "sum": sum(v),
            "phases": step,
            "shortSales": len(found),
        }
        for k, v in counts.items()
    }


def trial(raw, offers):
    scene, fmt, route = raw["scenario"], raw["format"], raw["route"]
    groups = {p["sku"]: watches(p) for p in offers}
    groups["prices"] = [w for group in groups.values() for w in group]
    states = {}
    hits = {}
    expected = truth(offers)

    def receive(at, key, public):
        states[key], found = agent.consume(public, groups[key], states.get(key, {}), at)
        for who in found:
            require(who not in hits)
            hits[who] = at

    r = http.run(lab.events(offers), scene, fmt, route, account=receive)
    require(r | {"mode": raw["mode"]} == raw)
    step = http.FAST if route == "fast" else http.INTERVAL
    schedule = {
        who: t
        for who, p in expected.items()
        if (t := candidate_at(p, scene, step)) is not None
    }
    require(hits == schedule)
    multiplier = (
        1 if route == "direct" else http.N if route == "sku" else len(groups["prices"])
    )
    costs = {
        name: r[name] for name in ("gets", "bodyBytes", "wireBytes", "fullFallbacks")
    }
    metrics = costs | {
        "downstreamBytes": r["bodyBytes"] * multiplier,
        "eligible": len(expected),
        "hits": len(hits),
        "shortEligible": sum(map(short, expected.values())),
        "shortHits": sum(short(expected[k]) for k in hits),
        "incorrect": len(hits.keys() - expected.keys()),
        "missed503": r["codes"]["503"],
    }
    return metrics, sorted({(expected[k]["sku"], t) for k, t in hits.items()})


def audit():
    data = lab.RAW.read_bytes()
    require(sha256(data).hexdigest() == PIN)
    result = json.loads(data)
    require(result["inputs"] == lab.inputs())
    return result["traces"]


def compute():
    routes = list(product(http.SCENARIOS, http.FORMATS, http.ROUTES))
    totals = {key: Counter() for key in routes}
    detail = []
    records = iter(audit())
    for mode in MODES:
        offers = lab.offers(mode)
        checks = {}
        sensitivity = {}
        for args in routes if mode == "first" else reversed(routes):
            row = next(records)
            scene, _fmt, route = args
            require(
                (row["mode"], row["scenario"], row["format"], row["route"])
                == (mode, *args)
            )
            metrics, seen = trial(row, offers)
            totals[args].update(metrics)
            step = http.FAST if route == "fast" else http.INTERVAL
            name = f"{scene}-{step}"
            require(checks.setdefault(name, seen) == seen)
            if name not in sensitivity:
                sensitivity[name] = phases(offers, scene, step)
        detail.append(
            {
                "mode": mode,
                "offers": offers,
                "salesFound": checks,
                "shortByDelayMs": sensitivity,
            }
        )
    require(next(records, None) is None)
    rows = [
        {"scenario": key[0], "format": key[1], "route": key[2], **stats}
        for key, stats in totals.items()
    ]
    summary = {
        "products": len(http.SKU),
        "watchers": len(http.SKU) * http.N,
        "trials": len(MODES),
        "intervalMs": http.INTERVAL,
        "fastMs": http.FAST,
        "rows": rows,
    }
    return {
        "httpSha256": PIN,
        "agentSha256": sha256(
            (lab.ROOT / "tools/offerwatch_renew_pool.py").read_bytes()
        ).hexdigest(),
        "summary": summary,
        "trials": detail,
    }


def main():
    data = compute()
    raw = (json.dumps(data, indent=2, ensure_ascii=False) + "\n").encode()
    if sys.argv[1:] == ["--write"]:
        with OUT.open("xb") as f:
            f.write(raw)
    require(OUT.read_bytes() == raw)
    print(
        "Price pool replay",
        sum(r["gets"] for r in data["summary"]["rows"]),
        sha256(raw).hexdigest(),
    )


if __name__ == "__main__":
    main()
