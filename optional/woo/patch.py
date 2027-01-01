"""Update the original WooCommerce drafts by SKU through the three-column importer."""

import argparse
import csv
import io
import json

from tools.woo_dates import HEADER, review

from .dates import REPORT as BASELINE
from .dates import ZONES

REPORT = BASELINE.with_name("woo-patch.json")
UNKNOWN = "OW-DATE-UNKNOWN"
BOUNDED = "OW-DATE-DATE_ONLY"


def project(zone, rows):
    stream = io.StringIO(newline="")
    writer = csv.writer(stream)
    writer.writerow(HEADER)
    writer.writerows(rows)
    return review(stream.getvalue().encode(), zone)[1]


def projection(zone, cases):
    return project(
        zone,
        (
            ("OW-DATE-" + name.upper(), row["from"], row["to"])
            for name, row in cases.items()
        ),
    )


def check_update(result, expected_skus, skipped=0):
    counts = result["counts"]
    before, after = result["before"], result["after"]
    if set(before) != expected_skus or set(after) != expected_skus:
        raise ValueError("Incomplete observation")
    ids = sorted(row["terms"]["id"] for row in before.values() if row is not None)
    if (
        sorted(result["updated_ids"]) != ids
        or len(set(ids)) != len(expected_skus) - skipped
        or counts
        != {
            "updated": len(ids),
            "imported": 0,
            "imported_variations": 0,
            "skipped": skipped,
            "failed": 0,
            "warnings": 0,
        }
    ):
        raise ValueError("Unexpected update targets or counts")


def describe(original, first, repeat, probe):
    names = {"OW-DATE-" + key.upper(): key for key in original}
    check_update(first, set(names))
    check_update(repeat, set(names))
    check_update(probe, {BOUNDED, UNKNOWN}, skipped=1)
    if first["after"] != repeat["before"] or (
        repeat["after"][BOUNDED] != probe["before"][BOUNDED]
    ):
        raise ValueError("Fresh process disagrees with previous read")
    rows = {}
    for sku, key in names.items():
        baseline = original[key]
        before, after = first["before"][sku], first["after"][sku]
        if before["dates"] != [baseline["stored_from"], baseline["stored_to"]]:
            raise ValueError("Original dates changed before update")
        terms = before["terms"]
        if set(terms) != set(after["terms"]):
            raise ValueError("Incomplete comparison of product terms")
        rows[key] = {
            "before": before["dates"],
            "after": after["dates"],
            "terms": terms,
            "changes": {
                k: value for k, value in after["terms"].items() if terms[k] != value
            },
            "repeat_unchanged": after == repeat["after"][sku],
        }
    return {
        "first": first["counts"],
        "repeat": repeat["counts"],
        "cases": rows,
        "blank_end_and_unknown_sku": probe,
    }


def summarize(stores, baseline):
    totals = {
        "rows": 0,
        "matched_before": 0,
        "matched_after": 0,
        "repaired": 0,
        "regressions": 0,
        "terms_unchanged": 0,
        "repeat_unchanged": 0,
    }
    for zone in ZONES:
        cases = stores[zone]["cases"]
        controls = baseline[zone]["cases"]
        if set(cases) != set(controls):
            raise ValueError("Missing or unexpected SKU")
        for key, row in cases.items():
            control = controls[key]
            expected = [control["expected_from"], control["expected_to"]]
            before, after = row["before"] == expected, row["after"] == expected
            totals["rows"] += 1
            totals["matched_before"] += before
            totals["matched_after"] += after
            totals["repaired"] += not before and after
            totals["regressions"] += before and not after
            totals["terms_unchanged"] += not row["changes"]
            totals["repeat_unchanged"] += row["repeat_unchanged"]
    return totals


def measure():
    from .runtime import store

    original = json.loads(BASELINE.read_bytes())
    stores = {}
    for zone in ZONES:
        baseline = original["stores"][zone]
        cases = baseline["cases"]
        text = projection(zone, cases)
        blank = project(
            zone, [(s, "2030-01-02 01:00:00", "") for s in (BOUNDED, UNKNOWN)]
        )
        with store(zone) as request:
            if request("dates") != baseline:
                raise ValueError("Original store panel did not reproduce")
            request("patch", prepare_inventory=True)
            first = request("patch", csv=text)
            repeat = request("patch", csv=text)
            probe = request("patch", csv=blank)
        stores[zone] = describe(cases, first, repeat, probe)
    return {
        "wordpress": original["wordpress"],
        "woocommerce": original["woocommerce"],
        "stores": stores,
        "summary": summarize(stores, original["stores"]),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--save", action="store_true")
    args = parser.parse_args()
    report = measure()
    print(report["summary"])
    output = json.dumps(report, sort_keys=True, indent=2) + "\n"
    if args.save:
        REPORT.write_text(output, encoding="utf8")
    elif REPORT.read_text(encoding="utf8") != output:
        raise SystemExit("WooCommerce SKU update results differ")
