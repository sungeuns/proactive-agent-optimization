"""Round-trip the proposed merchant CSV correction through a new WooCommerce import."""

import argparse
import csv
import io
import json

from tools.woo_dates import HEADER, review

from .dates import REPORT as SOURCE
from .dates import ZONES

REPORT = SOURCE.with_name("woo-repair.json")
# The expected instants below were specified independently of the converter.
NEW = {
    "leap": [
        "2032-02-29T00:30:00+05:45",
        "2032-02-29T02:30:00+05:45",
        "2032-02-28T18:45:00Z",
        "2032-02-28T20:45:00Z",
    ],
    "west": [
        "2030-01-01T21:15-03:45",
        "2030-01-01T23:15-03:45",
        "2030-01-02T01:00:00Z",
        "2030-01-02T03:00:00Z",
    ],
    "newyear": [
        "2031-01-01T00:30+14:00",
        "2031-01-01T02:30+14:00",
        "2030-12-31T10:30:00Z",
        "2030-12-31T12:30:00Z",
    ],
    "fold": [
        "2030-11-03T01:15:00-04:00",
        "2030-11-03T01:45:00-05:00",
        "2030-11-03T05:15:00Z",
        "2030-11-03T06:45:00Z",
    ],
    "spring": [
        "2030-03-10T01:30:00-05:00",
        "2030-03-10T03:30:00-04:00",
        "2030-03-10T06:30:00Z",
        "2030-03-10T07:30:00Z",
    ],
    "seconds": [
        "2030-04-20T05:45:01+0545",
        "2030-04-20T05:45:02+0545",
        "2030-04-20T00:00:01Z",
        "2030-04-20T00:00:02Z",
    ],
}


def design(original):
    return {
        key: [row["from"], row["to"], row["expected_from"], row["expected_to"]]
        for key, row in original.items()
    } | NEW


def corrected(zone, pairs):
    raw = io.StringIO()
    writer = csv.writer(raw)
    writer.writerow(HEADER)
    for label, pair in pairs.items():
        writer.writerow([label, *pair[:2]])
    summary, text = review(raw.getvalue().encode(), zone)
    rows = list(csv.reader(io.StringIO(text)))
    if tuple(rows[0]) != HEADER or len(rows) != len(pairs) + 1:
        raise RuntimeError("Incomplete date conversion")
    fixed = {"fixed_" + key: [a, b, *pairs[key][2:]] for key, a, b in rows[1:]}
    return summary, fixed


def measure():
    from .runtime import store

    stores = json.loads(SOURCE.read_bytes())["stores"]
    results = {}
    for zone in ZONES:
        original = stores[zone]["cases"]
        pairs = design(original)
        summary, adjusted = corrected(zone, pairs)
        with store(zone) as run:
            report = run("dates", extra=NEW | adjusted)
        cases = report["cases"]
        if report["imported"] != 2 * len(pairs) or any(
            cases[k] != r for k, r in original.items()
        ):
            raise RuntimeError("Earlier imports do not reproduce")
        results[zone] = {"conversion": summary}
        for group, examples in (("original", original), ("new", NEW)):
            results[zone][group] = {
                "cases": len(examples),
                "before": sum(cases[k]["matches"] for k in examples),
                "after": sum(cases["fixed_" + k]["matches"] for k in examples),
                "regressions": sum(
                    cases[k]["matches"] and not cases["fixed_" + k]["matches"]
                    for k in examples
                ),
            }
        results[zone]["pairs"] = cases
        print(zone, results[zone]["original"], results[zone]["new"], flush=True)
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--save", action="store_true")
    args = parser.parse_args()
    output = json.dumps(measure(), sort_keys=True, indent=2) + "\n"
    if args.save:
        REPORT.write_text(output, encoding="utf8")
    elif REPORT.read_text(encoding="utf8") != output:
        raise SystemExit("Date repair outcome changed")
