"""Audit a second two-shop replay by demand size, including a full public board."""

import json
import sys
from collections import Counter

from . import catch_renew_wave as wave
from . import catch_renew_wave_scale_capture as capture
from .catch_renew_shelfstart_woo import check, digest, same

PINS = {
    "first": "fe98ac308a1bc1b6b4f521b218c03ef2d27e28abfe0a8579cde51965be120ab0",
    "repeat": "cc89421f5cf522ef9ef3a719f5c5927548d528ae63c05594eaed3a79114fd710",
}
OUT = capture.path("first").with_name("catch-renew-wave-scale.json")


def audit(mode):
    raw = capture.path(mode).read_bytes()
    check(digest(raw) == PINS[mode], "record")
    doc = json.loads(raw)
    same(doc["sources"], capture.sources(), "snapshot")
    same(mode, doc["mode"], "run")
    shop = doc["shop"]
    wave.wc.validate_install(shop)
    stats = iter(shop["metrics"])
    wave.probe(shop["warm"], ("cart", ["OW-A"]), "warm", stats, Counter())
    start = wave.catalog(shop["sale"], "risk", 30)
    last = shop["sale"]["ready"] * wave.MS
    inc = 1 if mode == "first" else -1
    results = {}
    same(list(shop["sweep"]), ["1", "2", "4", "8", "16", "32", "64"][::inc], "demand")
    for size, rows in shop["sweep"].items():
        same(
            list(rows), ["cart", "one", "all", "catalog", "eight"][::inc], "sweep order"
        )
        results[size] = {}
        target = wave.plan.SKUS[: int(size)]
        for arm, requests in rows.items():
            keys = (wave.plan.SKUS if arm == "catalog" else target)[::inc]
            c = Counter()
            answers = {}
            for q, expected in zip(
                requests,
                wave.method_keys(keys, "all" if arm == "catalog" else arm),
                strict=True,
            ):
                check(
                    last <= q["start"] < q["end"] < (start + 30000) * wave.MS,
                    "sweep clock",
                )
                answers.update(wave.probe(q, expected, "risk", stats, c))
                last = q["end"]
            same(answers, {k: wave.truth("risk", k) for k in keys}, "all amounts")
            results[size][arm] = {
                **c,
                "firstNs": requests[0]["end"] - requests[0]["start"],
                "elapsedNs": last - requests[0]["start"],
            }
    check(next(stats, None) is None, "unexpected traffic")
    return results


def compute():
    runs = {k: audit(k) for k in PINS}
    summary = {}
    for size in runs["first"]:
        row = summary[size] = {}
        for method in ("all", "catalog", "eight"):
            row[method] = {}
            for base in ("one", "cart"):
                gaps = [
                    r[size][base]["elapsedNs"] // 10 - r[size][method]["elapsedNs"]
                    for r in runs.values()
                ]
                row[method][base] = {
                    "bothTenfold": min(gaps) >= 0,
                    "minSlackNs": min(gaps),
                }
    return {"runs": runs, "summary": summary}


def main():
    d = compute()
    if sys.argv[1:] == ["--write"]:
        with OUT.open("x") as f:
            json.dump(d, f, indent=2, sort_keys=True)
    same(json.loads(OUT.read_bytes()), d, "scale")
    print(
        "Minimum remaining slack for 10x target (ns)",
        {k: r["all"]["one"]["minSlackNs"] for k, r in d["summary"].items()},
    )


if __name__ == "__main__":
    main()
