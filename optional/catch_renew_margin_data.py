"""How much of a one-check budget does a stale promotion consume? Offline only."""

import argparse
import io
import json
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from datetime import date
from multiprocessing import get_context

from . import catch_renew_clock_data as data

ROOT = data.ROOT
OUT = ROOT / "results/catch-renew-margin-data.json"
PLAN = ROOT / "research/catch-renew-margin-data-plan.ko.md"
PLAN_PIN = "0e6225fd73412b92a17b057bce501d8ce372d45f1bd60c1919e217d0ff7f9609"
PIN = "5a92afb926989aaef86e03b51f46a9b3b016025b991d64e6170cc12b6c8816e6"
SAMPLES = {
    "city": ("city_oct", "city_new", "city_dec"),
    "bareket": ("bareket",),
    "goodpharm": ("good_new", "goodpharm"),
    "netiv": ("netivhased", "netiv_new"),
}
ARMS = {"first": None, "dated": 0, "plus1": 1, "plus3": 3}
CASES = {
    "one": (1, False, False),
    "now": (0, False, False),
    "three": (3, False, False),
    "inclusive": (1, True, False),
    "cheaper": (1, False, True),
}


def need(ok):
    if not ok:
        raise ValueError("Inconsistent margin history evidence")


class InMemory:
    """Let the original reader verify each unpacked CSV without touching disk."""

    def __init__(self, path):
        from tools.offerwatch_local_archive import BASE, VAULT, verify

        key = path.relative_to(BASE).as_posix()
        buf = io.BytesIO()
        verify(BASE / VAULT / (key + ".pack"), key, buf)
        self.raw = buf.getvalue()

    def read_bytes(self):
        return self.raw

    def open(self, **kwargs):
        return io.TextIOWrapper(io.BytesIO(self.raw), **kwargs)


def feeds():
    manifest = data.metadata()
    files = data.prior.files()
    result = {}
    for chain, parts in SAMPLES.items():
        jobs = []
        for name in parts:
            entries = manifest[name]["days"]
            paths = (
                [p for _, p, _ in files[name]]
                if name in files
                else [
                    ROOT
                    / "artifacts/clock-sample"
                    / f"{data.prior.LABELS[name]}-{row[0]}.csv"
                    for row in entries
                ]
            )
            jobs.append((name, list(zip(paths, entries, strict=True))))
        result[chain] = jobs
    return result


def load(parts):
    series = []
    for path, row in parts:
        stores, products = data.prior.snapshot(
            path if path.exists() else InMemory(path), {"day": row[1], "sha256": row[2]}
        )
        series.append((row[1], stores, products))
    return series


def collect(series, inclusive=False):
    """Each branch has its own clock. Only the chain's first issue creates watches."""
    dates = defaultdict(list)
    watches = defaultdict(dict)
    for i, (day, stores, products) in enumerate(series):
        stamp = date.fromisoformat(day).toordinal()
        for shop in stores:
            need(not dates[shop] or dates[shop][-1] < stamp)
            dates[shop].append(stamp)
        keys = products.keys() & watches.keys() if i else products
        for key in keys:
            rows = [r for r in products[key] if inclusive or day < r[3]]
            if len(rows) == 1:
                price, _, start, end = rows[0]
                cutoff = date.fromisoformat(end).toordinal() + int(inclusive)
                watches[key][len(dates[key[:2]]) - 1] = (
                    price,
                    date.fromisoformat(start).toordinal(),
                    cutoff,
                )
    return dates, watches


def eligible(days, records, cheaper):
    cap = records[0][0] - int(cheaper)
    return {
        i: (start, end)
        for i, (price, start, end) in records.items()
        if i > 0 and price <= cap and start > days[0]
    }


def trial(days, records, offers, lag):
    """One query buys the current issue, including a changed or replacement offer."""
    choices = {}
    possible = False
    for i, (_, cutoff) in sorted(offers.items()):
        j = i + lag
        if j >= len(days):
            break
        possible |= j in offers
        for arm, margin in ARMS.items():
            if arm not in choices and (margin is None or days[j] + margin < cutoff):
                choices[arm] = j
        if possible and len(choices) == len(ARMS):
            break
    if not choices:
        return {}
    first = choices["first"]
    root = first - lag
    summary = {
        "delivered": 1,
        "reachable": int(possible),
        "expired": int(days[first] >= offers[root][1]),
        "gap_gt_7": int(days[first] - days[root] > 7),
        "gap_gt_1": int(days[first] - days[root] > 1),
    }
    for arm, check in choices.items():
        found = check in offers
        gain = found and first not in offers
        summary[arm] = {
            "checks": 1,
            "hits": int(found),
            "unresolved": int(check not in records),
            "gain": int(gain),
            "later_start": int(gain and offers[check][0] > offers[root][0]),
            "deferred_hit": int(found and first in offers and check > first),
            "retained": int(found and first in offers),
        }
    return summary


def tally(fields):
    return Counter(dict.fromkeys(fields.split(), 0))


def score(series, cases=CASES):
    out = {"editions": len(series), "cases": {}}
    for inclusive in (False, True):
        if not any(inc == inclusive for _, inc, _ in cases.values()):
            continue
        dates, watches = collect(series, inclusive)
        for name, (lag, inc, cheaper) in cases.items():
            if inc != inclusive:
                continue
            counts = tally("issued delivered reachable expired gap_gt_1 gap_gt_7")
            arms = {
                arm: tally(
                    "checks hits gain later_start unresolved retained deferred_hit"
                )
                for arm in ARMS
            }
            for key, records in watches.items():
                days = dates[key[:2]]
                offers = eligible(days, records, cheaper)
                if not offers:
                    continue
                counts["issued"] += 1
                item = trial(days, records, offers, lag)
                for arm, values in arms.items():
                    values.update(item.pop(arm, {}))
                counts.update(item)
            for values in arms.values():
                values["loss"] = arms["first"]["hits"] - values["retained"]
            out["cases"][name] = {"watches": len(watches), **counts, **arms}
        del watches, dates
    return out


def study(job):
    name, sources = job
    panels = []
    independent = {}
    for label, entries in sources:
        group = load(entries)
        independent[label] = score(group, {"one": CASES["one"]})
        panels.extend(group)
    return name, score(panels), independent


def compute():
    with ProcessPoolExecutor(max_workers=4, mp_context=get_context("spawn")) as pool:
        studies = list(pool.map(study, feeds().items()))
    joined = {k: j for k, j, _ in studies}
    separate = {k: v for _, _, i in studies for k, v in i.items()}
    return {
        "credit": {
            "source": data.SOURCE,
            "author": "erlichsefi / Open Israeli Supermarkets",
            "license": data.LICENSE,
            "changes": "Aggregate delayed one-check simulation on published unit campaigns, noncommercial research only.",
        },
        "inputs": data.REFERENCE,
        "plan": PLAN_PIN,
        "joined": joined,
        "separate": separate,
        "all": data.roll(joined.values()),
        "by_period": data.roll(separate.values()),
    }


def validate(obj):
    """Check provenance, denominator identities and paired gains without raw data."""
    need(data.prior.digest(PLAN) == PLAN_PIN == obj["plan"])
    source = data.metadata()
    need(obj["inputs"] == data.REFERENCE and obj["credit"]["source"] == data.SOURCE)
    need(obj["credit"]["license"] == data.LICENSE)
    for group, total in (("joined", "all"), ("separate", "by_period")):
        membership = SAMPLES if group == "joined" else {k: (k,) for k in source}
        need(set(obj[group]) == set(membership))
        need(
            obj[total] == data.roll(obj[group].values())
            and obj[total]["editions"] == 102
        )
        for key, parts in membership.items():
            piece = obj[group][key]
            need(piece["editions"] == sum(len(source[p]["days"]) for p in parts))
            need(set(piece["cases"]) == (set(CASES) if group == "joined" else {"one"}))
            for name, stats in piece["cases"].items():
                if name != "inclusive":
                    need(stats["watches"] == source[parts[0]]["counts"]["watch"])
                first = stats["first"]
                need(
                    stats["watches"]
                    >= stats["issued"]
                    >= stats["delivered"]
                    == first["checks"]
                    >= stats["reachable"]
                    >= first["hits"]
                )
                need(stats["delivered"] >= stats["gap_gt_1"] >= stats["gap_gt_7"] >= 0)
                dated = stats["dated"]
                need(0 <= stats["expired"] <= stats["delivered"])
                need(
                    stats["expired"]
                    >= first["checks"]
                    - dated["checks"]
                    + dated["gain"]
                    + dated["deferred_hit"]
                )
                need(
                    stats["expired"]
                    >= dated["gain"] + dated["loss"] + dated["deferred_hit"]
                )
                previous = first["checks"]
                for arm in ARMS:
                    values = stats[arm]
                    need(all(type(v) is int and v >= 0 for v in values.values()))
                    need(
                        previous
                        >= values["checks"]
                        >= values["hits"] + values["unresolved"]
                    )
                    need(
                        stats["reachable"]
                        >= values["hits"]
                        == values["retained"] + values["gain"]
                    )
                    need(first["hits"] == values["retained"] + values["loss"])
                    need(values["gain"] >= values["later_start"])
                    need(values["retained"] >= values["deferred_hit"])
                    previous = values["checks"]
                if name == "now":
                    need(
                        first["hits"] == stats["issued"]
                        and first == stats["dated"]
                        and not stats["expired"]
                    )
                    need(not stats["gap_gt_1"])
    return obj


def read():
    need(data.prior.digest(OUT) == PIN)
    return validate(json.loads(OUT.read_bytes()))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--replay",
        action="store_true",
        help="Verify from all 102 pinned local source files",
    )
    args = parser.parse_args()
    obj = read()
    if args.replay:
        need(validate(compute()) == obj)
    x = obj["all"]["cases"]["one"]
    print("Margin retail verified", x["watches"], {k: x[k]["hits"] for k in ARMS})


if __name__ == "__main__":
    main()
