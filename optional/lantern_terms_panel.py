"""Compare observable purchase conditions for same-amount offers in two archives."""

import argparse
import itertools
import json
import re
from collections import Counter, defaultdict
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import NamedTuple

from . import lantern_catchup_panel as past
from . import lantern_folio_scale as folio
from . import shift_history as archive

OUT = archive.OUT.with_name("lantern-terms-panel.json")
PLAN = archive.PLAN.with_name("lantern-terms-panel-plan.ko.md")
PIN = "36531c2c6253ebb26ce109408f3ea4a3e615414ed0be42fc8277bf175447e3b4"
VERSIONS = {
    "netiv": ("catchup-history", "netivhased", (736, 738, 739, 741, 742, 745, 746)),
    "good_new": ("terms-panel", "goodpharm", tuple(range(734, 747))),
    "good_dec": ("folio-history", "goodpharm", tuple(range(755, 763))),
}
GROUP = {"groupid", "minpurchaseamount", "discounttype", "promotionitems"}
ITEM = {
    "itemcode",
    "itemtype",
    "rewardtype",
    "minqty",
    "maxqty",
    "discountrate",
    "discountedprice",
    "discountedpricepermida",
    "bisweighted",
}
MANDATORY = {
    "chainid",
    "storeid",
    "promotionupdatetime",
    "promotionstartdatetime",
    "promotionenddatetime",
    "groups",
}
COMMON = {
    "club": ("clubid",),
    "coupon": ("additionaliscoupon",),
    "stack": ("allowmultiplediscounts",),
    "extra": ("additionalrestrictions",),
    "redemption": ("redemptionlimit",),
    "item_count": ("minnoofitemoffered",),
    "gift": ("isgiftitem",),
    "schedule": ("promotiondays", "promotionstarthour", "promotionendhour"),
    "id": ("promotionid",),
    "description": ("promotiondescription",),
    "remarks": ("remarks",),
    "metadata": ("subchainid", "bikoretno", "found_folder"),
}
ROW = MANDATORY.union(*COMMON.values())
FIELDS = (
    *COMMON,
    "rate",
    "per_unit",
    "minimum",
    "maximum",
    "weight",
    "item_type",
    "reward",
    "group_id",
    "spend",
    "discount_type",
)
ACCESS = {
    "club",
    "coupon",
    "minimum",
    "maximum",
    "spend",
    "stack",
    "extra",
    "redemption",
    "item_count",
    "gift",
    "weight",
    "item_type",
    "reward",
    "discount_type",
}
SCHEDULE = {"schedule", "end_earlier", "end_later", "start_earlier", "start_later"}
TIME_END = {"end_earlier", "end_later"}


def require(ok):
    if not ok:
        raise ValueError("Inconsistent same-amount evidence")


class Listing(NamedTuple):
    offer: object
    amount: int
    fields: tuple
    siblings: tuple
    strict: bool


class Rows(dict):
    def add(self, row):
        key = row["chainid"], row["storeid"], row["promotionid"]
        if key not in self:
            self[key] = row.copy()


def numbered(v):
    return Decimal(v) if re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", v) else v


def unpack(row, offer):
    """Only grouped rows with an explicit positive, cent-exact item amount."""
    require(row.keys() == ROW)
    raw = json.loads(row["groups"])
    require(raw.keys() == {"group"})
    group = raw["group"]
    if type(group) is not dict:
        return
    require(
        group.keys() == GROUP and group["promotionitems"].keys() == {"promotionitem"}
    )
    items = group["promotionitems"]["promotionitem"]
    items = items if type(items) is list else [items]
    require(all(line.keys() == ITEM for line in items))
    require(len(items) == len({line["itemcode"] for line in items}))
    siblings = tuple(
        sorted((line["itemcode"], tuple(sorted(line.items()))) for line in items)
    )
    common = tuple(tuple(row[k] for k in columns) for columns in COMMON.values())
    strict = folio.lines(row)
    for line in items:
        code = line["itemcode"]
        if not re.fullmatch(r"[0-9]+", code) or not code.strip("0"):
            continue
        raw = line["discountedprice"]
        if not re.fullmatch(r"[0-9]{1,9}(?:\.[0-9]{1,4})?", raw):
            continue
        price = Decimal(raw) * 100
        if price <= 0 or price != int(price):
            continue
        fields = (
            *common,
            line["discountrate"],
            line["discountedpricepermida"],
            numbered(line["minqty"]),
            numbered(line["maxqty"]),
            line["bisweighted"],
            line["itemtype"],
            line["rewardtype"],
            group["groupid"],
            numbered(group["minpurchaseamount"]),
            group["discounttype"],
        )
        yield (
            code,
            Listing(
                offer, int(price), fields, siblings, int(price) in strict.get(code, ())
            ),
        )


class Panel(NamedTuple):
    day: date
    stores: set
    prices: dict


def parse(path):
    rows = Rows()
    day, offers, audit = archive.read(path, rows)
    prices = defaultdict(list)
    for key, offer in offers.items():
        if offer.start <= day < offer.end:
            for code, item in unpack(rows[key], offer):
                prices[key[:2], code].append(item)
    panel = Panel(day, {k[:2] for k in offers}, dict(prices))
    return panel, {
        k: audit[k] for k in ("sha256", "bytes", "days", "day", "blocked", "valid")
    }


def diff(first, second, code):
    if first.offer == second.offer:
        return "exact"
    changed = {
        f for f, a, b in zip(FIELDS, first.fields, second.fields, strict=True) if a != b
    }
    for field in ("start", "end"):
        a, b = getattr(first.offer, field), getattr(second.offer, field)
        if a != b:
            changed.add(field + ("_earlier" if b < a else "_later"))
    for field in ("club", "coupon"):
        if field in changed:
            i = FIELDS.index(field)
            a, b = first.fields[i], second.fields[i]
            changed.add(
                field + ("_on" if a == ("0",) else "_off" if b == ("0",) else "_other")
            )
    if "minimum" in changed:
        i = FIELDS.index("minimum")
        a, b = first.fields[i], second.fields[i]
        if isinstance(a, Decimal) and isinstance(b, Decimal):
            changed.add("need_more" if a < b else "need_less")
    if first.siblings != second.siblings:

        def other(listing):
            return {k: v for k, v in listing.siblings if k != code}

        old, new = other(first), other(second)
        if old != new:
            changed.add("siblings")
            if old.keys() - new.keys():
                changed.add("removed_item")
            if new.keys() - old.keys():
                changed.add("added_item")
            for k in old.keys() & new.keys():
                if old[k] == new[k]:
                    continue
                for (col, a), (field, b) in zip(old[k], new[k], strict=True):
                    require(col == field)
                    if a != b:
                        changed.add("peer_" + col)
    return "+".join(sorted(changed)) or "representation"


def kind(flag):
    if flag in ("exact", "ambiguous"):
        return flag
    fields = set(flag.split("+"))
    if fields & ACCESS:
        return "rules_and_dates" if fields & SCHEDULE else "rules"
    if fields & SCHEDULE:
        return "dates"
    if "siblings" in fields:
        return "siblings"
    if fields & {"rate", "per_unit"}:
        return "reference"
    if fields <= {"id", "description"}:
        return flag
    return "other"


def compare(before, after):
    stats = Counter()
    masks = Counter()
    end_moves = Counter()
    grouped = defaultdict(set)
    for key, old in before.prices.items():
        new = after.prices.get(key)
        if not new:
            continue
        stats["paired"] += 1
        if len(old) != 1 or len(new) != 1:
            stats["nonunique"] += 1
            continue
        a, b = old[0], new[0]
        if a.amount != b.amount:
            stats["different_amount"] += 1
            continue
        flag = diff(a, b, key[1])
        masks[flag] += 1
        category = kind(flag)
        grouped[category].add(key[1])
        grouped["same_amount"].add(key[1])
        if a.offer != b.offer:
            grouped["changed"].add(key[1])
        if a.offer.end != b.offer.end:
            grouped["end_changed"].add(key[1])
            delta = (b.offer.end - a.offer.end).days
            end_moves[delta, (b.offer.end - after.day).days] += 1
            grouped["end_earlier" if delta < 0 else "end_later"].add(key[1])
        # Raw-column counts provide a separate check of direction and masks.
        stats["same_amount"] += 1
        stats["end_changed"] += int(a.offer.end != b.offer.end)
        stats["start_changed"] += int(a.offer.start != b.offer.start)
        for field in ("club", "coupon", "minimum", "maximum", "spend"):
            i = FIELDS.index(field)
            if a.fields[i] != b.fields[i]:
                stats[field] += 1
                grouped[field + "_changed"].add(key[1])
    return {
        "from": str(before.day),
        "to": str(after.day),
        "counts": stats,
        "masks": masks,
        "products": {k: len(v) for k, v in grouped.items()},
        "end_moves": [
            [delta, left, n] for (delta, left), n in sorted(end_moves.items())
        ],
    }


def narrow(items):
    return [i for i in items if i.strict]


def anchor(before, after):
    base = {}
    for key, items in after.prices.items():
        old = {i.amount for i in narrow(before.prices.get(key, ()))}
        new = narrow(items)
        if len(old) == len({i.amount for i in new}) == 1 and new[0].amount < min(old):
            base[key] = (min(old), new, [])
    return base


def track(base, panel):
    for key, (prev, old, trace) in base.items():
        new = narrow(panel.prices.get(key, ()))
        amounts = {i.amount for i in new}
        if not new:
            flag = "A" if key[0] in panel.stores else "B"
        elif len(amounts) > 1:
            flag = "C"
        elif new[0].amount < old[0].amount:
            flag = "L"
        elif new[0].amount > old[0].amount:
            flag = "R" if new[0].amount < prev else "H"
        elif {i.offer for i in old} & {i.offer for i in new}:
            flag = "exact"
        elif len(new) != 1 or len(old) != 1:
            flag = "ambiguous"
        else:
            flag = diff(old[0], new[0], key[1])
        trace.append(flag)


def collapse(base, origin):
    grouped = defaultdict(Counter)
    for (_, code), (_, items, trace) in base.items():
        days = max((i.offer.end - origin).days for i in items)
        grouped[code][tuple(trace), days] += 1
    return sorted(
        [[list(trace), days, n] for (trace, days), n in sorted(data.items())]
        for data in grouped.values()
    )


def shortened(before, after):
    """Post-hoc probe. Follow only records whose sole change was the end date."""
    result = {}
    for key, old in before.prices.items():
        new = after.prices.get(key, ())
        if len(old) != 1 or len(new) != 1:
            continue
        a, b = old[0], new[0]
        if (
            b.offer.end < a.offer.end
            and a.amount == b.amount
            and diff(a, b, key[1]) == "end_earlier"
        ):
            result[key] = (a, b)
    return result


def after_expiry(cases, panel):
    counted = Counter()
    for key, (a, b) in cases.items():
        if not b.offer.end <= panel.day < a.offer.end:
            continue
        current = panel.prices.get(key, ())
        if key[0] not in panel.stores:
            status = "branch_missing"
        elif not current:
            status = "no_qualifying_line"
        elif len(current) > 1:
            status = "multiple"
        elif current[0].amount != a.amount:
            status = "different_amount"
        elif a.offer == current[0].offer:
            status = "original"
        else:
            status = "same_amount_new_terms"
        counted[status] += 1
    return counted


def series(root, name):
    folder, seller, versions = VERSIONS[name]
    files = []
    transitions = []
    previous = None
    base = None
    checks = {}
    for index, v in enumerate(versions):
        panel, audit = parse(root / folder / f"{seller}-{v}.csv")
        files.append({"version": v, **audit})
        if previous is not None:
            if panel.day == previous.day:
                require(audit["sha256"] == files[-2]["sha256"])
                continue
            require(panel.day > previous.day)
            transitions.append(compare(previous, panel))
            if name == "netiv":
                if index == 1:
                    base = anchor(previous, panel)
                    origin = panel.day
                else:
                    track(base, panel)
                if v == 742:
                    probe = shortened(previous, panel)
                elif v in (745, 746):
                    checks[str(panel.day)] = after_expiry(probe, panel)
        previous = panel
    return {
        "files": files,
        "pairs": transitions,
        "products": collapse(base, origin) if base is not None else [],
        "after_expiry": checks,
    }


def independent(root):
    """Re-scan three raw panels without diff(), masks or the projected Listing."""

    def scan(v):
        source = Rows()
        day, offers, _ = archive.read(
            root / "catchup-history" / f"netivhased-{v}.csv", source
        )
        index = defaultdict(lambda: defaultdict(dict))
        for key, offer in offers.items():
            if offer.start <= day < offer.end:
                row = source[key]
                for code, prices in folio.lines(row).items():
                    for amount in prices:
                        index[key[:2], code][amount][offer] = row
        return index

    def project(raw, code):
        row = dict(raw)
        row.pop("promotionupdatetime")
        group = json.loads(row.pop("groups"))["group"]
        lines = group.pop("promotionitems")["promotionitem"]
        items = {
            line.pop("itemcode"): line
            for line in (lines if isinstance(lines, list) else [lines])
        }
        own = items.pop(code)
        refs = (own.pop("discountrate"), own.pop("discountedpricepermida"))
        text = row.pop("promotiondescription")
        return {
            "own": (row, group, own),
            "siblings": items,
            "reference": refs,
            "description": text,
        }

    before = {
        key: next(iter(rates)) for key, rates in scan(736).items() if len(rates) == 1
    }
    cuts = {
        key: (amount, terms)
        for key, rates in scan(738).items()
        if len(rates) == 1
        for amount, terms in rates.items()
        if key in before and amount < before[key]
    }
    results = Counter()
    for key, rates in scan(746).items():
        if key not in cuts or len(rates) != 1:
            continue
        amount, terms = cuts[key]
        if amount not in rates:
            continue
        latest = rates[amount]
        if latest.keys() & terms.keys():
            results["exact"] += 1
        elif len(terms) == len(latest) == 1:
            x, y = (project(next(iter(t.values())), key[1]) for t in (terms, latest))
            results[
                "+".join(sorted(k for k in x if x[k] != y[k])) or "representation"
            ] += 1
        else:
            results["ambiguous"] += 1
    return {"cuts": len(cuts), "outcomes": results}


def source(root):
    data = {name: series(root, name) for name in VERSIONS}
    data["netiv"]["independent"] = independent(root)
    return data


NONPRICE = set("ABCHLR")
EXTRA = {
    "club_on",
    "club_off",
    "club_other",
    "coupon_on",
    "coupon_off",
    "coupon_other",
    "need_more",
    "need_less",
    "siblings",
    "representation",
}
FLAG_SET = (
    set(FIELDS)
    | SCHEDULE
    | EXTRA
    | {"added_item", "removed_item"}
    | {"peer_" + col for col in ITEM}
)


def broad(masks, total_label="same_amount"):
    breakdown = Counter()
    fields = Counter()
    for flag, n in masks.items():
        require(type(n) is int and n > 0)
        parts = set(flag.split("+"))
        if flag not in {"exact", "ambiguous"}:
            require(parts <= FLAG_SET and flag == "+".join(sorted(parts)))
            require(
                not {"start_later", "start_earlier"} <= parts and not TIME_END <= parts
            )
            fields.update(dict.fromkeys(parts, n))
        breakdown[kind(flag)] += n
    return {
        total_label: sum(masks.values()),
        "categories": breakdown,
        "fields": fields,
    }


def old_flag(flag):
    return flag if flag in NONPRICE else "E" if flag == "exact" else "P"


def old_traces(products):
    rebuilt = []
    for entries in products:
        counter = Counter()
        for trace, days, n in entries:
            require(len(trace) == 5 and type(n) is int and n > 0 and days > 0)
            counter["".join(map(old_flag, trace)), days] += n
        rebuilt.append(sorted([s, d, n] for (s, d), n in counter.items()))
    return sorted(rebuilt)


def verify_cohort(products, previous):
    old = []
    for records in previous["products"]:
        entries = Counter()
        for start, trace, days, n in records:
            if start == 1:
                entries[trace[:5], days] += n
        if entries:
            old.append(sorted([s, d, n] for (s, d), n in entries.items()))
    require(old_traces(products) == sorted(old))


def focus(products, dates):
    groups = defaultdict(Counter)
    first = defaultdict(Counter)
    unique = defaultdict(lambda: defaultdict(set))
    status = defaultdict(Counter)
    members = Counter()
    for idx, records in enumerate(products):
        for trace, days, n in records:
            seen = set()
            for day, flag in zip(dates, trace, strict=True):
                state = old_flag(flag)
                status[day][state] += n
                if state != "P":
                    continue
                groups[day][flag] += n
                parts = set(flag.split("+"))
                labels = {"changed", kind(flag)}
                if parts & TIME_END:
                    labels.add("end_changed")
                if parts & ACCESS:
                    labels.add("rule_changed")
                if parts & SCHEDULE:
                    labels.add("time_changed")
                if parts & {"club", "coupon", "minimum", "maximum", "spend"}:
                    labels.add("eligibility_changed")
                for label in labels:
                    unique[day][label].add(idx)
                    if label not in seen:
                        first[label][day] += n
                        seen.add(label)
                if day == dates[-1]:
                    members[idx] += n
    return {
        "days": {
            day: {
                "states": status[day],
                "masks": groups[day],
                "same_amount": status[day]["P"] + status[day]["E"],
                **broad(groups[day], "same_amount_changed"),
                "products": {k: len(v) for k, v in unique[day].items()},
            }
            for day in dates
        },
        "first_observed": first,
        "largest_product_at_end": max(members.values(), default=0),
    }


def verify_pair(pair):
    summary = broad(pair["masks"])
    fields = Counter(summary["fields"])
    stats = Counter(pair["counts"])
    require(all(type(n) is int and n >= 0 for n in stats.values()))
    require(
        stats["same_amount"] == summary["same_amount"]
        and "ambiguous" not in pair["masks"]
    )
    require(
        stats["paired"]
        == stats["nonunique"] + stats["different_amount"] + stats["same_amount"]
    )
    for edge in ("start", "end"):
        require(
            stats[edge + "_changed"]
            == fields[edge + "_earlier"] + fields[edge + "_later"]
        )
    for name in ("club", "coupon", "minimum", "maximum", "spend"):
        require(stats[name] == fields[name])
    moves = pair["end_moves"]
    require(all(delta and left > 0 and n > 0 for delta, left, n in moves))
    require(sum(n for delta, _, n in moves if delta < 0) == fields["end_earlier"])
    require(sum(n for delta, _, n in moves if delta > 0) == fields["end_later"])
    products = Counter(pair["products"])
    require(all(0 < n <= stats["same_amount"] for n in products.values()))
    for category, n in summary["categories"].items():
        require(0 < products[category] <= n)
    return summary


def totals(pairs):
    masks = Counter()
    stats = Counter()
    for p in pairs:
        masks.update(p["masks"])
        stats.update(p["counts"])
    return {"comparisons": len(pairs), "counts": stats, "masks": masks, **broad(masks)}


def analyze(name, data, prior):
    files = data["files"]
    require(tuple(f["version"] for f in files) == VERSIONS[name][2])
    days = []
    for i, f in enumerate(files):
        require(
            f["day"] == max(f["days"]) and f["bytes"] > 0 and len(f["sha256"]) == 64
        )
        if days and days[-1] == f["day"]:
            require(files[i - 1]["sha256"] == f["sha256"])
        else:
            days.append(f["day"])
    require(days == sorted(set(days)))
    pairs = data["pairs"]
    require(list(itertools.pairwise(days)) == [(p["from"], p["to"]) for p in pairs])
    grouped = defaultdict(list)
    by_day = {}
    for pair in pairs:
        delta = (date.fromisoformat(pair["to"]) - date.fromisoformat(pair["from"])).days
        grouped["adjacent" if delta == 1 else "gapped"].append(pair)
        by_day[pair["to"]] = verify_pair(pair)
    result = {
        "input_bytes": sum(f["bytes"] for f in files),
        "input_rows": sum(sum(f["days"].values()) for f in files),
        "adjacent": totals(grouped["adjacent"]),
        "gapped": totals(grouped["gapped"]),
        "by_day": by_day,
    }
    if name == "netiv":
        require(files == prior["files"][: len(files)])
        verify_cohort(data["products"], prior)
        result["focus"] = focus(data["products"], days[2:])
        last = result["focus"]["days"][days[-1]]
        check = data["independent"]
        require(check["cuts"] == sum(last["states"].values()))
        collapsed = Counter(exact=last["states"]["E"])
        for mask, n in last["masks"].items():
            raw = set(mask.split("+"))
            labels = raw & {"siblings", "ambiguous", "description", "representation"}
            if raw & {"rate", "per_unit"}:
                labels.add("reference")
            if raw & (ACCESS | SCHEDULE | {"id", "group_id", "remarks", "metadata"}):
                labels.add("own")
            collapsed["+".join(sorted(labels))] += n
        require(Counter(check["outcomes"]) == collapsed)
        probes = data["after_expiry"]
        require(set(probes) == set(days[-2:]))
        for counts in probes.values():
            require(sum(counts.values()) == pairs[3]["masks"]["end_earlier"])
            require(all(n > 0 for n in counts.values()))
        result["after_expiry"] = probes
    else:
        require(not data["products"] and not data["after_expiry"])
    return result


def package(data):
    require(set(data) == set(VERSIONS))
    before = past.verify()["source"]["netiv_new"]
    return {
        "plan_sha256": folio.digest(PLAN),
        "prior_sha256": past.PIN,
        "source": data,
        "results": {name: analyze(name, part, before) for name, part in data.items()},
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
    print(
        "Netiv follow-up",
        doc["results"]["netiv"]["focus"]["days"]["2026-12-07"]["categories"],
    )
    for name, res in doc["results"].items():
        for period in ("adjacent", "gapped"):
            print(name, period, res[period]["same_amount"], res[period]["fields"])
