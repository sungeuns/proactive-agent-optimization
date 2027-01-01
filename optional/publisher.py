"""Compare Japanese publisher prices with recorded public storefront samples."""

import argparse
import csv
import hashlib
import io
import json
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "results/store-prices-inputs.json"
OUTPUT = ROOT / "results/publisher.json"
SOURCE = ROOT / "artifacts/steam"

# Source order. (Steam app ID, regular yen, sale yen, advertised percentage off).
# See research/publisher-plan.md for publisher releases and inclusion criteria.
NOTICES = {
    "october": [
        (1446780, 3990, 399, 90),
        (1364780, 4990, 1996, 60),
        (2246340, 4990, 3742, 25),
        (2852190, 8990, 6293, 30),
        (3357650, 7990, 6392, 20),
        (3764200, 8990, 6293, 30),
        (2050650, 3990, 997, 75),
        (2634890, 5990, 1916, 68),
        (586200, 2990, 448, 85),
        (1685750, 2990, 986, 67),
        (2400430, 4990, 2495, 50),
        (761600, 1990, 995, 50),
        (3046600, 2990, 1495, 50),
    ],
    "december": [
        (2638890, 8990, 7192, 20),
        (3357650, 7990, 5273, 34),
        (2852190, 8990, 4944, 45),
        (3764200, 8990, 5124, 43),
        (2246340, 4990, 3742, 25),
        (787480, 2990, 747, 75),
        (3500390, 4990, 2994, 40),
        (2183650, 2990, 448, 85),
        (1364780, 4990, 2495, 50),
    ],
}
WINDOWS = {
    "october": (
        "2026-10-02T14:00:00+09:00",
        "2026-10-09T02:00:00+09:00",
        ("10-02_1239", "10-02_2216", "10-08_1333", "10-08_2322"),
    ),
    "december": (
        "2026-12-04T16:03:00+09:00",
        "2026-12-18T03:00:00+09:00",
        ("12-10_2250", "12-11_2335", "12-17_1310", "12-17_2208"),
    ),
}


def snapshot(raw, wanted=()):
    """Return only valid, unambiguous JPY rows from the requested region."""
    fields = ["appid", "cc", "currency", "initial", "final", "discount_pct", "is_free"]
    rows = csv.reader(io.StringIO(raw.decode("utf-8")), strict=True)
    if next(rows, None) != fields:
        raise ValueError("Unexpected storefront schema")
    quotes = dict.fromkeys(wanted)
    seen = set()
    for row in rows:
        if len(row) != len(fields):
            raise ValueError("Unexpected storefront row width")
        key, region, code, base, total, pct, free = row
        if region != "jp":
            continue
        if not (key.isascii() and key.isdigit() and len(key) <= 16 and key[0] != "0"):
            raise ValueError("Unusable app ID")
        app = int(key)
        if app in seen:
            quotes[app] = None
            continue
        seen.add(app)
        quotes[app] = None
        if (
            free != "0"
            or code != "JPY"
            or not all(
                value.isascii() and value.isdigit() and len(value) <= 16
                for value in (base, total, pct)
            )
        ):
            continue
        regular, paid, discount = int(base), int(total), int(pct)
        if not 0 < paid <= regular or regular % 100 or paid % 100 or discount > 100:
            continue
        quotes[app] = (regular // 100, paid // 100, discount)
    return quotes


def window(file, record, publication, cutoff, after):
    """Reject a file whose entire capture interval is not on the intended side."""
    start, end = (
        datetime.fromisoformat(record[k].replace("Z", "+00:00"))
        for k in ("start", "end")
    )
    expected = datetime.strptime(file, "%Y-%m-%d_%H%M.csv").replace(tzinfo=timezone.utc)
    if (
        start != expected
        or start > end
        or not (start >= cutoff if after else publication <= start and end < cutoff)
    ):
        raise ValueError("Unusable snapshot window")


def compare(notice, quotes):
    metrics = dict.fromkeys(
        (
            "unknown",
            "same_regular",
            "same_sale",
            "same_pct",
            "same_all",
            "at_advertised_regular",
            "above_advertised_sale",
            "below_advertised_sale",
        ),
        0,
    )
    for app, base, total, pct in notice:
        q = quotes[app]
        if q is None:
            metrics["unknown"] += 1
            continue
        metrics["same_regular"] += q[0] == base
        metrics["same_sale"] += q[1] == total
        metrics["same_pct"] += q[2] == pct
        metrics["same_all"] += q == (base, total, pct)
        metrics["at_advertised_regular"] += q[1] == base
        metrics["above_advertised_sale"] += q[1] > total
        metrics["below_advertised_sale"] += q[1] < total
    return metrics


def rounding(notice):
    """Each SKU is one case, even if observed at multiple times."""
    results = {}
    for name, bias in (("floor", 0), ("half_up", 50), ("ceiling", 99)):
        counts = dict.fromkeys(
            ("exact", "miss_at_sale", "false_hit_at_one_yen_less"), 0
        )
        for _, base, total, pct in notice:
            estimate = (base * (100 - pct) + bias) // 100
            counts["exact"] += estimate == total
            counts["miss_at_sale"] += estimate > total
            counts["false_hit_at_one_yen_less"] += estimate <= total - 1
        results[name] = counts
    return results


def transfer(first, second):
    """Challenge the three policies on discounted quotes outside the notices."""
    exclude = {row[0] for rows in NOTICES.values() for row in rows}
    current = []
    changes = dict.fromkeys(("higher", "lower", "same", "unknown"), 0)
    for app, q in first.items():
        if app in exclude or q is None:
            continue
        base, total, pct = q
        if total >= base or not 0 < pct < 100:
            continue
        current.append((app, *q))
        other = second.get(app)
        if other is None:
            group = "unknown"
        elif other[1] > total:
            group = "higher"
        elif other[1] < total:
            group = "lower"
        else:
            group = "same"
        changes[group] += 1
    return {
        "discounted": len(current),
        "percent_only": rounding(current),
        "next_sample": changes,
    }


def audit(key, manifest, folder):
    notice = NOTICES[key]
    ids = [row[0] for row in notice]
    start, end, clocks = WINDOWS[key]
    publication, cutoff = map(datetime.fromisoformat, (start, end))
    captures = {}
    for i, clock in enumerate(clocks):
        file = f"2026-{clock}.csv"
        matches = [
            r for r in manifest["files"] if r["path"] == f"data/{file[:7]}/{file}"
        ]
        if len(matches) != 1:
            raise ValueError("Missing or duplicated snapshot")
        record = matches[0]
        window(file, record, publication, cutoff, i == 3)
        raw = (folder / file).read_bytes()
        if hashlib.sha256(raw).hexdigest() != record["sha256"]:
            raise ValueError("Unrecognized snapshot hash")
        captures[clock] = snapshot(raw, ids)
    exact = 0
    post = {"return_to_regular": [], "unchanged": [], "unknown": [], "other": []}
    for app, *amounts in notice:
        if all(captures[t][app] == tuple(amounts) for t in clocks[:3]):
            exact += 1
        later = captures[clocks[-1]][app]
        if later is None:
            group = "unknown"
        elif later[1] == amounts[1]:
            group = "unchanged"
        elif later[1] == amounts[0]:
            group = "return_to_regular"
        else:
            group = "other"
        post[group].append(app)
    return {
        "publication": start,
        "exclusive_end": end,
        "items": len(ids),
        "all_in_window_samples_exact": exact,
        "in_window": {t: compare(notice, captures[t]) for t in clocks[:3]},
        "after_window": {clocks[-1]: compare(notice, captures[clocks[-1]])},
        "after_window_sale_comparison": post,
        "percent_only": rounding(notice),
        "other_japanese_quotes": transfer(captures[clocks[0]], captures[clocks[1]]),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=SOURCE)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    manifest = json.loads(MANIFEST.read_bytes())
    result = {
        "revision": manifest["revision"],
        "unique_apps": len({row[0] for rows in NOTICES.values() for row in rows}),
        "events": {key: audit(key, manifest, args.source) for key in NOTICES},
    }
    body = json.dumps(result, indent=2, sort_keys=True) + "\n"
    if args.check:
        if OUTPUT.read_bytes() != body.encode():
            raise SystemExit("Stored publisher comparison differs")
        print("Publisher report verified")
    else:
        print(body, end="")


if __name__ == "__main__":
    main()
