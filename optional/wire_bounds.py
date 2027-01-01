"""Post-hoc timer envelopes and paired outcomes on the eleven isolated Gateway runs."""

import argparse
import hashlib
import json
import statistics
from itertools import combinations

from tools import agenda
from tools.sale_times import require

from . import wire_check as audit
from .shift_bound import best, deadline

OUT = audit.RESULT.with_name("wire-bounds.json")
MODES = audit.lab.MODES


def timer(rows, raw, mode):
    windows = {}
    for name, row in rows.items():
        if not row["eligible"]:
            continue
        data = raw[name]
        origin = data["epoch"]
        grant = audit.lab.grant(origin, mode)
        lane = data["lanes"][mode]
        first, second = lane["checks"]
        anchor = first["at"]
        ready = anchor + grant["interval"] * 1000
        scheduled = origin + row["start"] * 1000
        saved = origin + row["saved_ms"]
        latest = deadline(
            lane["begin"]["next"], scheduled, scheduled + 10000, grant["until"] * 1000
        )
        require(first["public"][0][1] <= ready <= scheduled <= saved <= latest)
        windows[name] = {
            "ready": ready - anchor,
            "scheduled": scheduled - anchor,
            "saved": saved - anchor,
            "latest": latest - anchor,
            "due_to_public_end": second["public"][0][1] - first["next"],
        }
    values = list(windows.values())
    observed = max(r["due_to_public_end"] for r in values)

    def spans(key="saved", allowance=0):
        # Allow each case a different waiting time before a free, instantaneous quote.
        return [(max(r["ready"], r[key] - allowance), r["latest"]) for r in values]

    fixed = spans()
    need = max(r["scheduled"] for r in values) - min(r["latest"] for r in values)
    require(need > observed >= 0)
    return {
        "windows_ms": windows,
        "best": best(fixed),
        "whole_seconds": best(fixed, 1000),
        "at_seconds": {
            str(sec): [
                k for k, w in windows.items() if w["saved"] <= sec * 1000 <= w["latest"]
            ]
            for sec in (10, 14)
        },
        "ideal_on_time": best(spans("scheduled")),
        "observed_delay_max_ms": observed,
        "ideal_variable": {
            str(d): best(spans("scheduled", d))
            for d in (observed, 1000, need - 1, need)
        },
        "minimum_variable_delay_for_all_ms": need,
    }


def pair(rows, left, right):
    # Positive differences mean the right-hand side reached the screen earlier.
    result = {k: [] for k in ("both", "left", "right", "neither")}
    delta = {}
    ratios = []
    for name, row in rows.items():
        if not row["eligible"]:
            continue
        a, b = (row["methods"][m] for m in (left, right))
        group = (
            ("both" if b["hit"] else "left")
            if a["hit"]
            else ("right" if b["hit"] else "neither")
        )
        result[group].append(name)
        if group == "both":
            delta[name] = a["first_ms"] - b["first_ms"]
            delays = [r["first_ms"] - row["saved_ms"] for r in (a, b)]
            require(min(delays) > 0)
            ratios.append(delays[0] / delays[1])
    result["delta_ms"] = delta
    result["median_delta_ms"] = statistics.median(delta.values()) if delta else None
    result["median_speed_ratio"] = (
        round(statistics.median(ratios), 4) if ratios else None
    )
    result["tenfold_either"] = sum(x >= 10 or x <= 0.1 for x in ratios)
    return result


def summary(rows, mode):
    all_rows = [r["methods"][mode] for r in rows.values()]
    hits = [name for name, r in rows.items() if r["methods"][mode]["hit"]]
    require(all(rows[k]["eligible"] for k in hits))
    saved = [rows[k]["methods"][mode]["first_ms"] - rows[k]["saved_ms"] for k in hits]
    events = [r["dispatch_ms"] - r["due_ms"] for r in all_rows]
    latency = [r["second_ms"] - r["dispatch_ms"] for r in all_rows]
    return {
        "hits": hits,
        "miss": {
            name: r["methods"][mode]["state"]
            for name, r in rows.items()
            if r["eligible"] and name not in hits
        },
        "controls": {
            name: r["methods"][mode]["state"]
            for name, r in rows.items()
            if not r["eligible"]
        },
        "due_to_dispatch_median_ms": statistics.median(events),
        "dispatch_to_read_median_ms": statistics.median(latency),
        "save_to_screen_median_ms": statistics.median(saved),
        "http": sum(r["http"] for r in all_rows),
        "bytes": sum(r["bytes"] for r in all_rows),
        "carts": sum(r["carts"] for r in all_rows),
        "visible_ms": sum(r["visible_ms"] for r in all_rows),
    }


def report():
    source = audit.report()
    require(source == json.loads(audit.RESULT.read_bytes()))
    rows = source["cases"]
    raw = {k: audit.record(k) for k in rows}
    require(len(rows) == 11 and source["eligible"] == 9 and agenda.MINIMUM == 3400)
    negative = [k for k, r in rows.items() if not r["eligible"]]
    require(set(negative) == {"above", "cancel"})
    methods = {mode: summary(rows, mode) for mode in MODES}
    pairs = {a + "/" + b: pair(rows, a, b) for a, b in combinations(MODES, 2)}
    gains = {}
    for m, r in methods.items():
        same = methods["save"]
        factor = {
            "hits": len(same["hits"]) / len(r["hits"]),
            "visible": same["visible_ms"] / r["visible_ms"],
            "hits_per_http": r["http"]
            * len(same["hits"])
            / (same["http"] * len(r["hits"])),
            "hits_per_byte": r["bytes"]
            * len(same["hits"])
            / (same["bytes"] * len(r["hits"])),
        }
        gains[m] = {k: round(v, 4) for k, v in factor.items()}
    payloads = [p for r in rows.values() for p in r["history"]]
    # One public read at signup and another before the three-request cart.
    require(all(r["http"] == 2 * len(rows) + 3 * r["carts"] for r in methods.values()))
    minimum_http = len(rows) + 4 * source["eligible"]
    files = [audit.RESULT] + [audit.lab.RAW / ("wire-" + k + ".json") for k in rows]
    return {
        "sha256": {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in files},
        "eligible": source["eligible"],
        "negative": negative,
        "methods": methods,
        "pairs": pairs,
        "fixed": {m: timer(rows, raw, m) for m in ("html", "regular")},
        "save_relative_to": gains,
        "minimum_http_for_all_hits": minimum_http,
        "webhook_attempts": len(payloads),
        "webhook_payload_bytes": sum(p["bytes"] for p in payloads),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    data = report()
    if args.write:
        OUT.write_text(json.dumps(data, indent=2) + "\n")
    require(data == json.loads(OUT.read_bytes()))
    print(data["save_relative_to"])
