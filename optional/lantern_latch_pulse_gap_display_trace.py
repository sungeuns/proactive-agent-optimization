"""Strict CSV replay of the paired Xvfb observations. No new shop or display."""

import argparse
import json
import shutil
import subprocess

from tools.sale_times import require, unique

from . import lantern_latch_pulse_gap_display_shop as shop
from .lantern_forecast_trial import canonical
from .lantern_latch_pulse_http import ROOT, digest

STEM = "lantern-latch-pulse-gap-display-trace"
PLAN = ROOT / "research" / f"{STEM}-plan.ko.md"
FILE = ROOT / "results/measured" / f"{STEM}.json"
JS = ROOT / "tools/lantern_latch_pulse_gap_display.cjs"
PLAN_SHA = "f78121ea9ab672aff0b564e657e112fad8f0e4f46877afee273ade6fa3f6eae3"
PIN = "c5696033d8f5efbbbb0875c591aeea586b692d8168ed50db312f31b2c3c8d2f0"
CASES = (
    "ordinary",
    "extension",
    "deeper",
    "double_drop",
    "restart",
    "both",
    "at_cap",
    "mixed",
)
COMPARISONS = {
    "current": ("current_html", "band_json"),
    "format": ("band_html", "band_json"),
}
MINIMUM = (1, 420, 3000)
HEADERS = (
    "item,limit_krw,until_ms,revoke_ms,last_rev",
    "item,rev,at_ms,total_krw,in_stock",
    "arm,event,item,rev,from_ms,to_ms,total_krw",
)


def screen(row, arm, name, zero):
    """Blank-bounded spans only, with duration robust to sampled boundaries."""
    panel = row["screens"][name]
    samples = panel["samples"]
    require(samples[0][1] == samples[-1][1] == "blank")
    require(all(label != "unknown" for _, label, _ in samples))
    start = samples[0][2] - zero
    stop = samples[-1][0] - zero
    lines = [f"{arm},covered,,,{start},{stop},"]
    cards = panel["first"][1]["cards"]
    visible = [i for i, (_, label, _) in enumerate(samples) if label != "blank"]
    if not cards:
        require(not visible and not panel["notify"])
        return lines
    (receipt,) = panel["notify"]
    require(visible and visible == list(range(visible[0], visible[-1] + 1)))
    i, j = visible[0], visible[-1]
    require(all(samples[k][1] == receipt["key"] for k in visible))
    first, last = samples[i][2] - zero, samples[j][0] - zero
    maximum = samples[j + 1][2] - samples[i - 1][0]
    require(all((last - first >= ms) == (maximum >= ms) for ms in MINIMUM))
    pixels = dict(pair.split("=") for pair in samples[i][1].split(","))
    require(len(pixels) == len(cards))
    for sku, total, revision in cards:
        pending = row["sync"][name]["first"][1]["pending"][sku]
        require(
            revision == pending["origin"]
            and int(pixels[sku]) == total == pending["total"]
        )
        lines.append(f"{arm},accepted,{sku},{revision},{receipt['at'] - zero},,")
        lines.append(f"{arm},visible,{sku},{revision},{first},{last},{pixels[sku]}")
    return lines


def _convert(row, comparison):
    watch, prices, log = ([header] for header in HEADERS)
    stages = [k for k in ("initial", "middle", "final") if k in row]
    zero = max(v["end"] for v in row["init"].values())
    until = row["final"][1]["until"] - zero
    require(row["initial"][1]["at"] <= zero < row[stages[1]][0])
    for sku in shop.SKUS:
        watch.append(f"{sku},{shop.run.CAPS[sku]},{until},,{len(stages)}")
        for rev, key in enumerate(stages, 1):
            edit = row[key][1]
            cart = row[key + "_carts"][sku][1]
            unit, fee, stock = edit["items"][sku]
            require(cart["stock"] is stock and unit + fee == cart["total"])
            t = edit["at"] - zero if rev > 1 else 0
            prices.append(f"{sku},{rev},{t},{cart['total']},{int(stock)}")
    for arm, name in zip("AB", COMPARISONS[comparison], strict=True):
        log.extend(screen(row, arm, name, zero))
    return tuple("\n".join(lines) + "\n" for lines in (watch, prices, log))


def inputs(doc, comparison="current", case="both"):
    """Three separate CSV texts for one real trial from shop.read()."""
    require(comparison in COMPARISONS and case in CASES)
    require(digest(canonical(doc)) == shop.PIN)
    shop.grade(doc)
    return _convert(doc["cases"][CASES.index(case)], comparison)


def compare(batch):
    """One Node process runs compare() independently for every trial and minimum."""
    node = shutil.which("node")
    require(node and JS.resolve() == JS)
    code = """
const grader = require(process.argv[1]);
const rows = JSON.parse(require('node:fs').readFileSync(0,'utf8'));
process.stdout.write(JSON.stringify(rows.map(args=>grader.compare(...args))));
"""
    proc = subprocess.run(
        [node, "-e", code, str(JS)],
        input=canonical(batch),
        capture_output=True,
        env={},
        timeout=15,
        check=True,
    )
    require(not proc.stderr)
    return json.loads(proc.stdout, object_pairs_hook=unique)


def total(results):
    require(len(results) == len(CASES))
    for result in results:
        require(
            result["status"] == "graded"
            and not any(result[k] for k in ("sent", "scheduled", "may_display"))
        )
    report = {"episodes": sum(r["episodes"] for r in results)}
    for side in "AB":
        arms = [r["arms"][side] for r in results]
        counts = {
            key: sum(a[key] for a in arms)
            for key in ("accepted", "visible", "hits", "unknown", "failed")
        }
        counts.update(
            {
                flag: sum(a["flags"][flag] for a in arms)
                for flag in ("gap", "open", "brief")
            }
        )
        require(
            counts["hits"] + counts["unknown"] + counts["failed"] == report["episodes"]
        )
        report[side] = counts
    report["unresolved"] = sum(r["pairs"]["unresolved"] for r in results)
    return report


def measure():
    require(digest(PLAN.read_bytes()) == PLAN_SHA)
    doc = shop.read()
    inspection = shop.grade(doc)
    require(tuple(v["case"] for v in doc["cases"][: len(CASES)]) == CASES)
    files = {
        key: [_convert(row, key) for row in doc["cases"][: len(CASES)]]
        for key in COMPARISONS
    }
    queue = [
        (*texts, ms) for batch in files.values() for ms in MINIMUM for texts in batch
    ]
    replies = compare(queue)
    require(len(replies) == len(queue))
    iterator = iter(replies)
    report = {}
    for comparison, names in COMPARISONS.items():
        group = report[comparison] = {}
        for ms in MINIMUM:
            results = [next(iterator) for _ in CASES]
            for case, result in zip(CASES, results, strict=True):
                require(result["minimum_ms"] == ms)
                for arm, name in zip("AB", names, strict=True):
                    reference = inspection["cases"][case][name]
                    require(reference["eligible"] == result["episodes"])
                    require(reference["appearances"] == result["arms"][arm]["visible"])
            group[str(ms)] = total(results)
    return {
        "sources": {
            "plan": PLAN_SHA,
            "shop": shop.PIN,
            "csv": digest(canonical(files)),
        },
        "cases": len(CASES),
        "excluded_controls": len(doc["cases"]) - len(CASES),
        "calls": len(queue),
        "comparisons": report,
        "sent": False,
    }


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    require(raw == canonical(doc) and digest(raw) == PIN)
    return doc


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--measure", action="store_true")
    group.add_argument(
        "--replay",
        action="store_true",
        help="Recheck the saved observations (also the default).",
    )
    args = parser.parse_args()
    result = measure()
    if args.measure:
        with FILE.open("xb") as stream:
            stream.write(canonical(result))
        print(digest(FILE.read_bytes()))
    else:
        require(canonical(read()) == canonical(result))
    print(result["calls"], "CSV checks", result["comparisons"]["current"]["420"])
