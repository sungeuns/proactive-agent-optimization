"""Replay the complete private pixel captures and actual cart-confirmed closures."""

import json
from unittest.mock import patch

from tools.sale_times import require, unique

from . import lantern_latch_pulse_gap_display_full_run as run
from . import lantern_latch_pulse_gap_display_trace as trace
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import digest

shop = trace.shop
COMPARISONS = trace.COMPARISONS | {"history": ("event_html", "band_json")}
FILE = run.FILE
PIN = "69a4a88f6230d679cc8941c1cac68b0a8db825029c487d6ab1d38b42262e17fc"


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    require(digest(raw) == PIN and canonical(doc) == raw)
    return doc


def inspect(doc):
    # The short independent samples and actual Woo calls use the previous harness.
    signature = run.sources()
    with patch.multiple(shop.run, CASES=run.CASES, sources=lambda: signature):
        original = shop.grade(doc)
    exact([r["case"] for r in doc["cases"]], trace.CASES)
    frames = last = gap = 0
    visible = []
    for row in doc["cases"]:
        start = max(x[2] for x in row["finish"].values())
        rise, ready = shop.base.edit(
            row["rise"], start, run.base.H, run.base.NORMAL, "new"
        )
        deadline = row["final"][1]["until"]
        closing, stop = shop.base.carts(
            row["rise_carts"], rise, ready, min(deadline, rise["until"])
        )
        require(all(v > shop.s.CAP for v in closing.values()))
        live = {sku: c[1]["total"] for sku, c in row["carts"].items()}
        exact(sorted(row["monitors"]), sorted(run.ARMS))
        for name, panel in row["screens"].items():
            monitor = row["monitors"][name]
            samples = monitor["samples"]
            exact(monitor["screen"], panel["screen"])
            shop.s.clock(last, samples[0][0], samples[0][2], row["initial"][0])
            shop.s.clock(stop, samples[-1][0], samples[-1][2])
            spans, interval, unknown = shop.s.periods(
                samples, panel["first"][0], panel["retry"][0], live
            )
            require(not unknown)
            frames += len(samples)
            gap = max(gap, interval)
            observed = original["cases"][row["case"]][name]
            require(sum(map(len, spans.values())) == observed["appearances"])
            for pairs in spans.values():
                for span in pairs:
                    require(
                        not span["wrong"] and span["cleared"] < rise["at"] < deadline
                    )
                    visible.append(span["ms"])
        last = max(panel["samples"][-1][2] for panel in row["monitors"].values())
    return {
        "cases": len(doc["cases"]),
        "frames": frames,
        "max_gap_ms": gap,
        "carts": original["carts"] + len(doc["cases"]) * 2,
        "notifications": original["notifications"],
        "visible_ms": [min(visible), max(visible)],
    }


def _convert(row, comparison):
    watch, prices, log = ([header] for header in trace.HEADERS)
    zero = max(v["end"] for v in row["init"].values())
    until = max(v["samples"][-1][2] for v in row["monitors"].values()) - zero
    stages = [k for k in ("initial", "middle", "final", "rise") if k in row]
    for sku in shop.SKUS:
        watch.append(f"{sku},{shop.run.CAPS[sku]},{until},,{len(stages)}")
        for rev, key in enumerate(stages, 1):
            cart = row[key + "_carts"][sku][1]
            at = row[key][1]["at"] - zero if rev > 1 else 0
            prices.append(f"{sku},{rev},{at},{cart['total']},{int(cart['stock'])}")
    for arm, name in zip("AB", COMPARISONS[comparison], strict=True):
        panel = row["screens"][name]
        # Discard samples before registration, never extend measured coverage.
        samples = [v for v in row["monitors"][name]["samples"] if v[0] >= zero]
        require(
            samples[0][2] < row[stages[1]][0] and samples[-1][0] > row["rise"][1]["at"]
        )
        measured = row | {"screens": {name: panel | {"samples": samples}}}
        log.extend(trace.screen(measured, arm, name, zero))
    return tuple("\n".join(lines) + "\n" for lines in (watch, prices, log))


def inputs(doc, comparison="current", case="both"):
    """CSV triple for one whole observed trial, using both actual price edits."""
    require(comparison in COMPARISONS and case in trace.CASES)
    require(digest(canonical(doc)) == PIN)
    inspect(doc)
    return _convert(doc["cases"][trace.CASES.index(case)], comparison)


def grade(doc):
    summary = inspect(doc)
    queue = [
        (*_convert(row, key), ms)
        for key in COMPARISONS
        for ms in trace.MINIMUM
        for row in doc["cases"]
    ]
    replies = trace.compare(queue)
    require(len(replies) == len(queue))
    stream = iter(replies)
    comparisons = {}
    for name in COMPARISONS:
        group = comparisons[name] = {}
        for ms in trace.MINIMUM:
            results = [next(stream) for _ in trace.CASES]
            require(all(r["minimum_ms"] == ms for r in results))
            for row, result in zip(doc["cases"], results, strict=True):
                # Cross-check every CSV verdict against the independent guest
                # totals and accepted cards confirmed by the two pixel samplers.
                boards = [
                    {
                        sku: cart[1]["total"]
                        for sku, cart in row[stage + "_carts"].items()
                    }
                    for stage in ("initial", "middle", "final")
                    if stage in row
                ]
                expected = len(shop.s.pending(boards))
                require(result["episodes"] == expected)
                for side, arm in zip("AB", COMPARISONS[name], strict=True):
                    count = len(row["screens"][arm]["first"][1]["cards"])
                    outcome = result["arms"][side]
                    require(outcome["visible"] == outcome["accepted"] == count)
                    require(outcome["flags"]["duplicate"] == outcome["unknown"] == 0)
                    require(outcome["hits"] == (count if ms <= 420 else 0))
                require(
                    all(
                        a["outside"] == 0 and a["after_revoke"] == 0
                        for a in result["arms"].values()
                    )
                )
            group[str(ms)] = trace.total(results)
            group[str(ms)]["pairs"] = {
                k: sum(r["pairs"][k] for r in results) for k in results[0]["pairs"]
            }
    return summary | {"calls": len(queue), "comparisons": comparisons}


if __name__ == "__main__":
    print(json.dumps(grade(read()), sort_keys=True))
