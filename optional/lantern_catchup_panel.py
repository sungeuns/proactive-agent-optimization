"""Offline replay of price cuts observable in published promotion panels."""

import argparse
import json
import re
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path
from typing import NamedTuple

from . import lantern_folio_scale as folio
from . import shift_history as archive

OUT = archive.OUT.with_name("lantern-catchup-panel.json")
PLAN = archive.PLAN.with_name("lantern-catchup-panel-plan.ko.md")
PIN = "5abed4ab5e18d0a08738c221cde28e8415126160bb565de74541f5c91a3110db"
AGES = (1, 2, 3, 5, 7)
STATES = "EPBLRACH"
VERSIONS = {
    "city_new": ("citymarketshops", tuple(range(736, 747))),
    "netiv_new": (
        "netivhased",
        (736, 738, 739, 741, 742, 745, 746, 755, 757, 758, 759, 760, 761, 762),
    ),
    "city_oct": ("citymarketshops", tuple(range(675, 697))),
    "city_dec": ("citymarketshops", tuple(range(749, 763))),
}


def require(ok):
    if not ok:
        raise ValueError("Inconsistent promotion price panel")


class Units(dict):
    """The archive parser separately removes all ambiguous promotion identities."""

    def add(self, row):
        k = row["chainid"], row["storeid"], row["promotionid"]
        if k in self:
            return
        if "groups" in row:
            self[k] = folio.lines(row)
        else:
            self[k] = flat(row)


def flat(row):
    if (
        row.get("clubid") != "0"
        or row["additionalrestrictions"] != "''"
        or row["minpurchaseamount"] not in ("''", "0", "0.00")
        or row["isweightedpromo"] not in ("''", "0")
    ):
        return {}
    rates = defaultdict(set)
    for (sku, _, _, minimum, _, weighted), price in archive.a.h.prices(
        row["promotionitems"]
    ).items():
        amount = price * 100
        if (
            sku.strip("0")
            and re.fullmatch(r"1(?:\.0+)?", minimum)
            and weighted in ("", "0")
            and amount == int(amount)
        ):
            rates[sku].add(int(amount))
    return rates


class Snapshot(NamedTuple):
    day: date
    stores: set
    rates: dict


def parse(path):
    units = Units()
    day, offers, audit = archive.read(path, units)
    rates = defaultdict(lambda: defaultdict(set))
    for key, offer in offers.items():
        if offer.start <= day < offer.end:
            for sku, amounts in units[key].items():
                for cents in amounts:
                    rates[key[:2], sku][cents].add((key[2], offer))
    state = Snapshot(day, {k[:2] for k in offers}, dict(rates))
    return {
        k: audit[k] for k in ("sha256", "bytes", "days", "day", "blocked", "valid")
    }, state


def observe(panel, key, price, before, terms):
    if key[0] not in panel.stores:
        return "B"
    if key not in panel.rates:
        return "A"
    rates = panel.rates[key]
    if len(rates) != 1:
        return "C"
    current = next(iter(rates))
    if current == price:
        return "E" if terms & rates[price] else "P"
    if current < price:
        return "L"
    return "R" if current < before else "H"


def describe(panels, stop=None):
    by_day = {}
    for panel in panels:
        by_day[panel.day] = panel
    series = [by_day[d] for d in sorted(by_day)]
    changes = defaultdict(Counter)
    days = []
    for t, obs in enumerate(series):
        matched = 0
        reduced = set()
        if t and (stop is None or t < stop):
            prev = series[t - 1]
            for key, new in obs.rates.items():
                old = prev.rates.get(key, {})
                if len(new) != 1 or len(old) != 1:
                    continue
                matched += 1
                after, before = next(iter(new)), next(iter(old))
                if after >= before:
                    continue
                reduced.add(key)
                trail = "".join(
                    observe(day, key, after, before, new[after])
                    for day in series[t + 1 : t + 8]
                )
                remaining = max((offer.end - obs.day).days for _, offer in new[after])
                changes[key[1]][t, trail, remaining] += 1
        days.append(
            {
                "date": str(obs.day),
                "branches": len(obs.stores),
                "valid": sum(len(v) == 1 for v in obs.rates.values()),
                "conflict": sum(len(v) > 1 for v in obs.rates.values()),
                "matched": matched,
                "cuts": len(reduced),
                "stores": len({k[0] for k in reduced}),
                "codes": len({k[1] for k in reduced}),
            }
        )
    return {
        "days": days,
        "products": sorted(
            [
                [t, trace, remaining, n]
                for (t, trace, remaining), n in sorted(entries.items())
            ]
            for entries in changes.values()
        ),
    }


def path_for(root, name, v):
    seller = VERSIONS[name][0]
    folder = "catchup-history"
    if name == "netiv_new" and v >= 755:
        folder = "folio-history"
    elif name == "city_dec":
        folder = "shift-history"
    elif name == "city_oct":
        folder = "rollcall-history" if 690 <= v <= 694 else "chime-history"
    return root / folder / f"{seller}-{v}.csv"


def source(root):
    out = {}
    for name, (_, numbers) in VERSIONS.items():
        files = []
        panels = []
        for v in numbers:
            meta, state = parse(path_for(root, name, v))
            files.append({"version": v, **meta})
            panels.append(state)
        out[name] = {
            "files": files,
            **describe(panels, 7 if name == "netiv_new" else None),
        }
    return out


def score(days, products, indices):
    dates = [date.fromisoformat(d["date"]) for d in days]
    rows = [
        (k, *r)
        for k, entries in enumerate(products)
        for r in entries
        if r[0] in indices
    ]
    by_code = Counter()
    for k, t, trace, remaining, n in rows:
        by_code[k] += n
    cuts = sum(by_code.values())
    horizons = {}
    for age in AGES:
        elapsed = Counter()
        status = Counter()
        early = Counter()
        continuous = returned = 0
        observed_codes = Counter()
        retained_codes = Counter()
        for k, t, trace, remaining, n in rows:
            if age > len(trace) or t + age >= len(days):
                continue
            observed = trace[age - 1]
            span = (dates[t + age] - dates[t]).days
            elapsed[str(span)] += n
            status[observed] += n
            observed_codes[k] += n
            if span < remaining:
                early[observed] += n
            else:
                require(observed != "E")
            if observed == "E":
                retained_codes[k] += n
                if trace[:age] == "E" * age:
                    continuous += n
                if any(s in "AB" for s in trace[: age - 1]):
                    returned += n
        eligible = sum(status.values())
        horizons[str(age)] = {
            "observed": eligible,
            "censored": cuts - eligible,
            "elapsed_days": elapsed,
            "states": status,
            "same_price": status["P"] + status["E"],
            "original_throughout": continuous,
            "original_after_gap": returned,
            "before_original_end": early,
            "ended": eligible - sum(early.values()),
            "products": len(observed_codes),
            "products_all_exact": sum(
                retained_codes[k] == n for k, n in observed_codes.items()
            ),
            "products_any_exact": len(retained_codes),
        }
    return {
        "matched": sum(days[t]["matched"] for t in indices),
        "cuts": cuts,
        "products": len(by_code),
        "largest_product": max(by_code.values(), default=0),
        "store_days": sum(days[t]["stores"] for t in indices),
        "horizons": horizons,
    }


def analyze(name, data):
    days, files, products = data["days"], data["files"], data["products"]
    require(tuple(f["version"] for f in files) == VERSIONS[name][1])
    require(
        all(
            f["day"] == max(f["days"]) and len(f["sha256"]) == 64 and f["bytes"] > 0
            for f in files
        )
    )
    require([d["date"] for d in days] == sorted({f["day"] for f in files}))
    dates = [date.fromisoformat(day["date"]) for day in days]
    cuts = Counter()
    codes = defaultdict(set)
    stop = 7 if name == "netiv_new" else len(days)
    for k, p in enumerate(products):
        require(p)
        for t, trace, remaining, n in p:
            require(0 < t < stop and n > 0 and remaining > 0)
            require(
                len(trace) == min(7, len(days) - t - 1) and set(trace) <= set(STATES)
            )
            cuts[t] += n
            codes[t].add(k)
    for t, d in enumerate(days):
        require(d["codes"] == len(codes[t]) and d["cuts"] == cuts[t])
        require(0 <= d["stores"] <= min(d["branches"], d["cuts"]))
        require(cuts[t] <= d["matched"] <= min(d["valid"], days[t - 1]["valid"]))
        if t == 0 or t >= stop:
            require(not d["matched"])
    adjacent = {t for t in range(1, stop) if (dates[t] - dates[t - 1]).days == 1}
    gapped = set(range(1, stop)) - adjacent
    return {
        "input_bytes": sum(f["bytes"] for f in files),
        "input_rows": sum(sum(f["days"].values()) for f in files),
        "adjacent": score(days[:stop], products, adjacent),
        "gapped": score(days[:stop], products, gapped),
        "extension_by_date": {
            days[t]["date"]: score(days, products, {t})
            for t, n in cuts.items()
            if n and stop < len(days)
        },
        "by_date": {
            days[t]["date"]: score(days[:stop], products, {t})
            for t, n in cuts.items()
            if n
        },
    }


def package(data):
    require(set(data) == set(VERSIONS))
    return {
        "plan_sha256": folio.digest(PLAN),
        "source": data,
        "results": {name: analyze(name, part) for name, part in data.items()},
    }


def verify():
    require(folio.digest(OUT) == PIN)
    doc = json.loads(OUT.read_bytes())
    require(OUT.read_bytes() == folio.canonical(package(doc["source"])))
    return doc


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--replay", type=Path, nargs="?", const=archive.ROOT / "artifacts"
    )
    args = parser.parse_args()
    doc = verify()
    if args.replay:
        require(folio.canonical(package(source(args.replay))) == folio.canonical(doc))
    for name, res in doc["results"].items():
        for period in ("adjacent", "gapped"):
            group = res[period]
            print(name, period, group["matched"], group["cuts"], group["products"])
