"""Replay a frozen calendar on local SteamCozy snapshots. No live store queries."""

import argparse
import csv
import hashlib
import json
from collections import Counter
from datetime import datetime
from fractions import Fraction
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "results/store-prices-inputs.json"
REPORT = ROOT / "results/store-prices.json"
REGIONS = {
    "us": "USD",
    "de": "EUR",
    "gb": "GBP",
    "au": "AUD",
    "ca": "CAD",
    "jp": "JPY",
    "br": "BRL",
    "cn": "CNY",
}
MARKETS = tuple(REGIONS)
INDEX = {k: i for i, k in enumerate(MARKETS)}
HEADER = ["appid", "cc", "currency", "initial", "final", "discount_pct", "is_free"]
EVENTS = {
    "autumn": ("2026-10-01T17:00:00Z", "2026-10-08T17:00:00Z"),
    "black_friday": ("2026-11-26T18:00:00Z", "2026-11-30T18:00:00Z"),
    "winter": ("2026-12-17T18:00:00Z", "2027-01-04T18:00:00Z"),
}


def validate_files(source):
    files = source["files"]
    if len(files) != 27 or len({r["path"] for r in files}) != 27:
        raise ValueError("Expected three distinct nine-scan panels")
    prev = ""
    for i, r in enumerate(files):
        a, b = r["start"], r["end"]
        t = datetime.strptime(a, "%Y-%m-%dT%H:%M:%S%z")
        end_time = datetime.strptime(b, "%Y-%m-%dT%H:%M:%S%z")
        fmt = "%Y-%m-%dT%H:%M:%SZ"
        if a != t.strftime(fmt) or b != end_time.strftime(fmt):
            raise ValueError("Expected UTC timestamps")
        if not prev < a < b or r["path"] != t.strftime("data/%Y-%m/%Y-%m-%d_%H%M.csv"):
            raise ValueError("Overlapping or inconsistent scan times")
        name = list(EVENTS)[i // 9]
        start, end = EVENTS[name]
        j = i % 9
        if j < 4:
            ok = b < start
        elif j == 8 and name != "winter":
            ok = a >= end
        else:
            ok = a >= start and b < end
        if not ok:
            raise ValueError("Scan crosses an event boundary")
        prev = b
    return files


def read_rows(rows, badges=None):
    """Use a compact app × region integer key. Invalid repeats cannot restore a price."""
    if next(rows, None) != HEADER:
        raise ValueError("Unexpected price schema")
    prices = {}
    counts = Counter()
    for app, region, cur, _, final, pct, free in rows:
        counts["rows"] += 1
        if (
            not app.isascii()
            or not app.isdigit()
            or int(app) <= 0
            or region not in REGIONS
        ):
            raise ValueError("Invalid app or region")
        key = int(app) * 8 + INDEX[region]
        valid = (
            free == "0"
            and cur == REGIONS[region]
            and final.isascii()
            and final.isdigit()
            and int(final) > 0
        )
        value = int(final) if valid else None
        if value is None:
            counts["unsupported"] += 1
        if badges is not None:
            label = (
                int(pct)
                if pct.isascii() and pct.isdigit() and int(pct) <= 100
                else None
            )
            if key in badges and badges[key] != label:
                label = None
            badges[key] = label
        if key in prices:
            counts["repeat"] += 1
            if prices[key] != value:
                value = None
                counts["conflict"] += 1
        prices[key] = value
    valid = {k: v for k, v in prices.items() if v is not None}
    counts["valid_pairs"] = len(valid)
    return valid, dict(counts)


def scan(folder, r, badges=None):
    path = folder / Path(r["path"]).name
    if hashlib.sha256(path.read_bytes()).hexdigest() != r["sha256"]:
        raise ValueError("Unexpected snapshot hash")
    with path.open(encoding="utf8", newline="") as f:
        return read_rows(csv.reader(f), badges)


def qualifies(before, after, cut=20):
    return after is not None and 100 * after <= (100 - cut) * before


def retention(base, first, chosen, next_scan, cut):
    result = dict.fromkeys(("missing", "same", "other_deal", "lost"), 0)
    for k in chosen:
        price = next_scan.get(k)
        if price is None:
            result["missing"] += 1
        elif price == first[k]:
            result["same"] += 1
        elif qualifies(base[k], price, cut):
            result["other_deal"] += 1
        else:
            result["lost"] += 1
    return result


def opportunities(scans, name, cut):
    prev, earlier, _, base, first, second, third, late, after = scans
    eligible = {k for k, v in base.items() if qualifies(v, first.get(k), cut)}
    typical = {k for k, v in prev.items() if qualifies(v, earlier.get(k), cut)}
    matched = base.keys() & prev.keys()

    def panel(keys, samples, ok):
        n = len(keys)
        hit = len(keys & ok)
        miss = sum(k not in samples for k in keys)
        return {
            "initial": n,
            "qualifying": hit,
            "unknown": miss,
            "possible": hit + miss,
        }

    result = {
        "earlier": panel(prev.keys(), earlier, typical),
        "event": panel(base.keys(), first, eligible),
        "matched_earlier": panel(matched, earlier, typical),
        "matched_event": panel(matched, first, eligible),
        "retention": {
            "second": retention(base, first, eligible, second, cut),
            "third": retention(base, first, eligible, third, cut),
            "late": retention(base, first, eligible, late, cut),
            ("later" if name == "winter" else "after"): retention(
                base, first, eligible, after, cut
            ),
        },
    }
    if cut == 20:
        result["regions"] = {}
        for i, region in enumerate(MARKETS):
            keys = {k for k in base if k % 8 == i}
            result["regions"][region] = panel(keys, first, eligible)
    return result


def remember(best, scans):
    for book in scans:
        for k, p in book.items():
            if k not in best or p < best[k]:
                best[k] = p


def outcome(baseline, observed, follow):
    if observed is None:
        return "unknown_read"
    if not qualifies(baseline, observed):
        return "above"
    if follow is None:
        return "unknown_follow"
    if follow == observed:
        return "exact"
    return "different"


def aggregate(selected, labels, paid):
    counts = dict.fromkeys(
        ("exact", "unknown_read", "unknown_follow", "different", "above"), 0
    )
    for k in selected:
        counts[labels[k]] += 1
    counts["possible"] = (
        counts["exact"] + counts["unknown_read"] + counts["unknown_follow"]
    )
    counts["qualifying"] = (
        counts["exact"] + counts["unknown_follow"] + counts["different"]
    )
    counts["reads"] = len(selected)
    counts["cost"] = len(selected) + paid
    return counts


def comparisons(chosen, baseline, labels):
    gain = aggregate(chosen - baseline, labels, 0)
    loss = aggregate(baseline - chosen, labels, 0)
    return {
        "new_exact": gain["exact"],
        "displaced_exact": loss["exact"],
        "lower": gain["exact"] - loss["possible"],
        "upper": gain["possible"] - loss["exact"],
    }


def prioritize(base, history, us):
    """Only one post-event market may influence priority at decision time."""
    apps = [k for k in base if k % 8 == 0 and all(k + i in base for i in range(1, 8))]
    keys = [k + i for k in apps for i in range(1, 8)]
    tie = {k: hashlib.sha256(f"price-study-v1/{k}".encode()).digest() for k in keys}
    # A previously higher or absent quote supplies no observed savings.
    score = {k: Fraction(min(history.get(k, base[k]), base[k]), base[k]) for k in keys}
    signaled = {k for k in apps if qualifies(base[k], us.get(k))}
    flags = {k for k in keys if k - k % 8 in signaled}
    orders = {
        "lottery": sorted(keys, key=tie.get),
        "local_history": sorted(keys, key=lambda k: (score[k], tie[k])),
        "signal": sorted(keys, key=lambda k: (k not in flags, tie[k])),
        "signal_history": sorted(
            keys, key=lambda k: (k not in flags, score[k], tie[k])
        ),
    }
    return apps, flags, orders


def targeting(scans, history):
    base, first, second, third = scans[3:7]
    apps, flags, orders = prioritize(
        base, history, {k: v for k, v in first.items() if k % 8 == 0}
    )
    keys = orders["lottery"]
    labels = {k: outcome(base[k], second.get(k), third.get(k)) for k in keys}
    n = len(apps)
    all_set = set(keys)
    results = {
        "products": n,
        "probe_missing": sum(k not in first for k in apps),
        "all": aggregate(keys, labels, 0),
        "flagged": aggregate(flags, labels, n),
        "other": aggregate(all_set - flags, labels, 0),
        "budgets": {},
    }
    for pct in (1, 10, 25):
        cap = len(keys) * pct // 100
        chosen = {key: set(order[:cap]) for key, order in orders.items()}
        paid = {k: n for k in chosen}
        for arm in ("lottery", "local_history"):
            chosen[arm + "_no_probe"] = set(orders[arm][: cap + n])
            paid[arm + "_no_probe"] = 0
        options = {
            arm: aggregate(sel, labels, paid[arm]) for arm, sel in chosen.items()
        }
        delta = {
            arm: comparisons(chosen["signal_history"], sel, labels)
            for arm, sel in chosen.items()
            if arm != "signal_history"
        }
        results["budgets"][str(pct)] = {
            "options": options,
            "signal_history_minus": delta,
        }
    return results


def run(folder):
    manifest = json.loads(MANIFEST.read_bytes())
    files = validate_files(manifest)
    best = {}
    events = {}
    counts = Counter()
    for i, name in enumerate(EVENTS):
        scans = []
        for r in files[i * 9 : i * 9 + 9]:
            data, tally = scan(folder, r)
            scans.append(data)
            counts.update(tally)
        remember(best, scans[:3])
        events[name] = {
            "bounds": list(EVENTS[name]),
            "cuts": {str(t): opportunities(scans, name, t) for t in (10, 20, 50)},
            "targeting": targeting(scans, best),
        }
        remember(best, scans[3:])
    return {
        "revision": manifest["revision"],
        "observations": dict(counts),
        "events": events,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--save", action="store_true")
    mode.add_argument("--check", action="store_true")
    args = parser.parse_args()
    result = run(args.folder)
    output = json.dumps(result, sort_keys=True, indent=2) + "\n"
    if args.save:
        REPORT.write_text(output, encoding="utf8")
    elif args.check:
        if REPORT.read_text(encoding="utf8") != output:
            raise SystemExit("Reproduction differs")
    else:
        print(output, end="")
