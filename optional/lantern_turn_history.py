"""Compare daily conditions of continuing product and promotion identifiers."""

import argparse
import json
import re
from collections import Counter, defaultdict
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

from tools.sale_times import require, unique

from . import lantern_duet_history as d
from . import lantern_history as source

r = d.h.r
OUT = r.OUT.with_name("lantern-turn-history.json")
PLAN = r.PLAN.with_name("lantern-turn-history-plan.ko.md")
PIN = "054ac400c3f3734a7e420792b3d9bc96c5ac16e26ccb2981f494f9c3d43c340d"
BASE = ("active_notices", "active_links", "live", "eligible")
DENOM = BASE + (
    "shared_ids",
    "retained_ids",
    "retained",
    "small",
    "single",
    "solo",
    "included_ids",
)
NUMERIC = {
    "minqty": "quantity",
    "discountedprice": "amount",
    "discountedpricepermida": "unit_amount",
    "discountrate": "rate",
    "maxqty": "cap",
    "minpurchaseamount": "spend",
    "redemptionlimit": "redemptions",
    "minnoofitemoffered": "other_min",
    "minnoofitemofered": "other_min",
}
TYPES = {"discounttype", "itemtype", "rewardtype", "bisweighted", "isweightedpromo"}
RULES = {
    "allowmultiplediscounts",
    "additionaliscoupon",
    "additionalrestrictions",
    "clubid",
    "clubs",
    "isgiftitem",
}
TEXT = {"remarks", "promotiondescription"}
TIME = {"promotionstarthour", "promotionendhour", "promotiondays"}
SKIP = {
    "found_folder",
    "chainid",
    "subchainid",
    "storeid",
    "promotionid",
    "bikoretno",
    "itemcode",
    "groupid",
    "promotionitems",
    "group",
    "item",
    "promotionitem",
}
DIRECTIONS = ("up", "down", "added", "absent", "other", "mixed")
CHANNELS = ("common", "item")
SCHEDULE = {"start", "end_earlier", "end_later", "schedule"}
PRICE = {"amount", "unit_amount", "rate"}
DETAILS = {
    "one_to_many",
    "many_to_one",
    "two_to_three",
    "three_to_two",
    "amount_item",
    "amount_shared",
    "quantity_item",
    "quantity_shared",
    "percent_rate",
    "number_rate",
    *("changed_" + k for k in TYPES | RULES),
}


def sources():
    return {
        p.name: r.w.digest(p)
        for p in (PLAN, r.OUT, *(Path(m.__file__) for m in (r, r.b, r.b.e, d, source)))
    }


def normal(value):
    if value in (*source.MISSING, None):
        return None
    if isinstance(value, str) and re.fullmatch(r"-?[0-9]+(?:\.[0-9]+)?%?", value):
        return (
            "percent" if value.endswith("%") else "number",
            Decimal(value.removesuffix("%")),
        )
    return value


def direction(before, after, tag):
    if before is None:
        return "added"
    if after is None:
        return "absent"
    if (
        type(before) is tuple
        and type(after) is tuple
        and before[0] == after[0]
        and (tag == "rate" or (before[0] == "number" and min(before[1], after[1]) > 0))
    ):
        return "up" if after[1] > before[1] else "down"
    return "other"


def field_changes(old, new, level="shared"):
    out = {}
    detail = set()
    for key in (old.keys() | new.keys()) - SKIP:
        a, b = old.get(key), new.get(key)
        if a == b:
            continue
        if key in TEXT:
            if a not in (*source.MISSING, None) or b not in (*source.MISSING, None):
                out[key] = "description"
        elif key in TIME:
            out[key] = "schedule"
        elif key in NUMERIC:
            a, b = normal(a), normal(b)
            if a != b:
                name = NUMERIC[key]
                move = direction(a, b, name)
                out[key] = name + "_" + move
                if name in ("quantity", "amount"):
                    detail.add(name + "_" + level)
                if move in ("up", "down"):
                    if name == "rate":
                        detail.add(a[0] + "_rate")
                    if name == "quantity":
                        if a[1] == 1 and b[1] > 1:
                            detail.add("one_to_many")
                        if a[1] > 1 and b[1] == 1:
                            detail.add("many_to_one")
                        if (a[1], b[1]) == (2, 3):
                            detail.add("two_to_three")
                        if (a[1], b[1]) == (3, 2):
                            detail.add("three_to_two")
        elif key in TYPES | RULES:
            if normal(a) != normal(b):
                out[key] = "kind" if key in TYPES else "restriction"
                detail.add("changed_" + key)
        else:
            raise ValueError("Unknown changed field")
    return set(out.values()) | detail


def merge(flags):
    final = set(flags)
    for name in set(NUMERIC.values()):
        specific = {name + "_" + direction for direction in DIRECTIONS} & final
        if len(specific) > 1:
            final -= specific
            final.add(name + "_mixed")
    return tuple(sorted(final))


def classify(old, now, codes):
    outer, items, _ = d.parts(old)
    revised, later, _ = d.parts(now)
    flags = set()
    for left, right in zip(outer, revised, strict=True):
        flags.update(field_changes(left, right))
    if flags - {"description", "schedule"}:
        flags.add("common")
    if old[0] != now[0]:
        flags.add("start")
    if old[1] != now[1]:
        flags.add("end_earlier" if now[1] < old[1] else "end_later")
    counts = Counter()
    for code in codes:
        (left,) = items[code]
        (right,) = later[code]
        own = field_changes(left, right, "item")
        combined = flags | own
        if own - {"description", "schedule"}:
            combined.add("item")
        counts[merge(combined)] += 1
    return counts


def prepare(day, batch):
    state = r.reduce_state(day, batch)
    bodies = batch[2]
    duplicates = {}
    for pid, codes in state.members.items():
        if len(codes) <= 100 and pid not in state.uniform:
            _, items, _ = r.b.own(bodies[pid])
            duplicates[pid] = {
                key for key, entries in items.items() if len(entries) > 1
            }
    return state, bodies, duplicates


def compare(before, after, events):
    old, prior, repeat_old = before
    now, current, repeat_now = after
    require(now.day - old.day == timedelta(days=1))
    common = old.members.keys() & now.members.keys()
    stats = Counter(
        active_notices=len(now.members),
        active_links=sum(map(len, now.members.values())),
        shared_ids=len(common),
    )
    new = r.additions(old, now)
    stats["live"] = len(new)
    stats["eligible"] = sum(
        pid in now.uniform and c not in now.multiple for pid, c in new
    )
    for pid in common:
        left, right = old.members[pid], now.members[pid]
        kept = left & right
        if not kept:
            continue
        stats.update(retained_ids=1, retained=len(kept))
        if max(len(left), len(right)) > 100:
            continue
        single = kept - repeat_old.get(pid, set()) - repeat_now.get(pid, set())
        solo = single - old.multiple - now.multiple
        stats.update(small=len(kept), single=len(single), solo=len(solo))
        if not solo:
            continue
        stats["included_ids"] += 1
        fixed = left == right
        clean = not (
            repeat_old.get(pid)
            or repeat_now.get(pid)
            or left & old.multiple
            or right & now.multiple
        )
        uniform = pid in old.uniform and pid in now.uniform
        revised = old.index[pid] != now.index[pid]
        flags = classify(prior[pid], current[pid], solo) if revised else {(): len(solo)}
        require(sum(flags.values()) == len(solo))
        events[
            (
                int(fixed),
                int(clean),
                int(uniform),
                int(revised),
                tuple(sorted(flags.items())),
            )
        ] += 1
    require(stats["retained"] + len(new) == stats["active_links"])
    return [stats[k] for k in DENOM]


def replay(seller, files):
    chosen = {}
    for v in r.w.h.VERSIONS:
        name = f"{seller}-{v}.csv"
        require(r.w.digest(r.w.h.FOLDER / name) == files[name]["sha256"])
        chosen[files[name]["day"]] = name
    result = {}
    previous = {}
    last = None
    for stamp, name in sorted(chosen.items()):
        day, data = r.b.e.snapshot(r.w.h.FOLDER / name, files[name])
        require(str(day) == stamp)
        now = {k: prepare(day, b) for k, b in data.items()}
        if last is not None and day - last == timedelta(days=1):
            events = Counter()
            windows = sorted(
                compare(previous[k], now[k], events)
                for k in previous.keys() & now.keys()
            )
            result[stamp] = {
                "windows": windows,
                "events": [
                    [a, b, c, e, [[list(flags), n] for flags, n in units], count]
                    for (a, b, c, e, units), count in sorted(events.items())
                ],
            }
        last, previous = day, now
        del data
    return result


def gather():
    manifest = r.w.h.verify(
        json.loads(r.w.h.OUT.read_bytes(), object_pairs_hook=unique)
    )["sellers"]
    sellers = {s: replay(s, manifest[s]["files"]) for s in r.w.h.SELLERS}
    return {
        "sources": sources(),
        "license": "CC BY-NC-SA 3.0 IGO",
        "fields": list(DENOM),
        "event": ["fixed", "clean", "uniform", "revised", "patterns", "count"],
        "sellers": sellers,
        "summary": summaries(sellers),
    }


RAW = (
    DETAILS
    | set(CHANNELS)
    | SCHEDULE
    | {"description", "kind", "restriction"}
    | {n + "_" + k for n in NUMERIC.values() for k in DIRECTIONS}
)
LABELS = sorted(
    RAW
    | set(NUMERIC.values())
    | {
        "all",
        "raw_change",
        "condition",
        "same_start_change",
        "standalone",
        "dates",
        "dates_only",
        "description_only",
        "dates_and_description",
        "no_tracked_change",
        "any_numeric",
        "price_fields",
        "price_without_other_changes",
        "lower_same_context",
        "upper_same_context",
        "both_channels",
        "no_start_change",
        "quantity_down_stable",
        "quantity_up_stable",
        "amount_down_unit_up",
        "amount_up_unit_down",
        "reward_code_only",
        "primary_numeric",
    }
)


def labels(fields, revised):
    keys = set(fields)
    changed = bool(keys.intersection(CHANNELS))
    date_change = bool(keys & SCHEDULE)
    text_change = "description" in keys
    modes = {
        name
        for name in NUMERIC.values()
        if any(name + "_" + tag in keys for tag in DIRECTIONS)
    }
    out = keys | modes | {"all"}
    if revised:
        out.add("raw_change")
    if not keys:
        out.add("no_tracked_change")
    if "start" not in keys:
        out.add("no_start_change")
    if date_change:
        out.add("dates")
    if changed:
        out.add("condition")
        if set(CHANNELS) <= keys:
            out.add("both_channels")
        if "start" not in keys:
            out.add("same_start_change")
        if not date_change and not text_change:
            out.add("standalone")
        if not date_change and not keys & {"kind", "restriction"}:
            if modes and modes <= PRICE:
                out.add("price_without_other_changes")
                if "amount_down" in keys:
                    out.add("lower_same_context")
                if "amount_up" in keys:
                    out.add("upper_same_context")
            if modes <= PRICE | {"quantity"}:
                for key in ("quantity_up", "quantity_down"):
                    if key in keys:
                        out.add(key + "_stable")
    elif date_change and text_change:
        out.add("dates_and_description")
    elif date_change:
        out.add("dates_only")
    elif text_change:
        out.add("description_only")
    if modes:
        out.add("any_numeric")
    if modes - {"unit_amount"}:
        out.add("primary_numeric")
    if {"amount_down", "unit_amount_up"} <= keys:
        out.add("amount_down_unit_up")
    if {"amount_up", "unit_amount_down"} <= keys:
        out.add("amount_up_unit_down")
    if "changed_rewardtype" in keys and not keys - set(CHANNELS) - SCHEDULE - {
        "description",
        "changed_rewardtype",
        "kind",
    }:
        out.add("reward_code_only")
    if modes & PRICE:
        out.add("price_fields")
    return out


def summarize(blocks):
    windows = [w for b in blocks for w in b["windows"]]
    denominator = {k: sum(row[i] for row in windows) for i, k in enumerate(DENOM)}
    scopes = defaultdict(lambda: (Counter(), Counter()))
    for block in blocks:
        for fixed, clean, uniform, revised, patterns, repeats in block["events"]:
            groups = ["all", "fixed" if fixed else "edited"]
            if fixed and clean:
                groups.append("fixed_clean")
                if uniform:
                    groups.append("fixed_clean_uniform")
            members = Counter()
            for flags, n in patterns:
                members.update(dict.fromkeys(labels(flags, revised), n))
            for scope in groups:
                events, links = scopes[scope]
                event_labels = set(members)
                if members["no_tracked_change"] < members["all"]:
                    event_labels.discard("no_tracked_change")
                if members["condition"]:
                    event_labels -= {
                        "dates_only",
                        "description_only",
                        "dates_and_description",
                    }
                if members["reward_code_only"] < members["condition"]:
                    event_labels.discard("reward_code_only")
                events.update(dict.fromkeys(event_labels, repeats))
                if members["condition"]:
                    events[
                        "every" if members["condition"] == members["all"] else "subset"
                    ] += repeats
                links.update({k: v * repeats for k, v in members.items()})
    return {
        "windows": len(windows),
        "denominator": denominator,
        "groups": {
            scope: {
                "counts": {k: [events[k], links[k]] for k in LABELS},
                "all_retained_changed": events["every"],
                "some_retained_changed": events["subset"],
            }
            for scope, (events, links) in scopes.items()
        },
    }


def summaries(sellers):
    reports = {s: summarize(list(days.values())) for s, days in sellers.items()}
    reports["combined"] = summarize(
        [b for days in sellers.values() for b in days.values()]
    )
    return reports


def verify_event(row):
    fixed, _clean, uniform, revised, patterns, k = row
    require(all(type(v) is int and v in (0, 1) for v in row[:4]))
    require(type(k) is int and k > 0 and (fixed or revised))
    require(patterns == sorted(patterns) and 1 <= len(patterns) <= 100)
    require(len({tuple(labels) for labels, _ in patterns}) == len(patterns))
    require(not uniform or len(patterns) == 1)
    for flags, n in patterns:
        require(type(n) is int and n > 0)
        require(
            flags == sorted(set(flags)) and set(flags) <= RAW and (not flags or revised)
        )
        require(tuple(flags) == merge(flags))
        require(
            bool(set(flags) & set(CHANNELS))
            == bool(set(flags) - set(CHANNELS) - SCHEDULE - {"description"})
        )
        require(not {"end_earlier", "end_later"} <= set(flags))
    size = sum(n for _, n in patterns)
    require(1 <= size <= 100)
    return k, k * size


def check(data):
    prior = r.load()
    require(data["sources"] == sources() and data["license"] == prior["license"])
    require(
        data["fields"] == list(DENOM)
        and data["event"]
        == ["fixed", "clean", "uniform", "revised", "patterns", "count"]
    )
    sellers = data["sellers"]
    require(sellers.keys() == prior["sellers"].keys())
    for s, days in sellers.items():
        expected = prior["sellers"][s]["1"]["windows"]
        require(set(days) == {day for day, v in expected.items() if v["rows"]})
        for day, block in days.items():
            windows = block["windows"]
            require(windows == sorted(windows))
            for w in windows:
                require(
                    len(w) == len(DENOM) and all(type(n) is int and n >= 0 for n in w)
                )
                (
                    active,
                    links,
                    added,
                    eligible,
                    same,
                    shared,
                    retained,
                    small,
                    single,
                    solo,
                    included,
                ) = w
                require(active >= same >= shared >= included and retained >= shared)
                require(links == retained + added and eligible <= added)
                require(retained >= small >= single >= solo >= included)
            ref = sorted(
                [row[r.FIELDS.index(k)] for k in BASE] for row in expected[day]["rows"]
            )
            require([w[: len(BASE)] for w in windows] == ref)
            events = block["events"]
            require(events == sorted(events))
            n = amount = 0
            for event in events:
                a, b = verify_event(event)
                n += a
                amount += b
            require(
                n == sum(w[-1] for w in windows)
                and amount == sum(w[-2] for w in windows)
            )
    require(data["summary"] == summaries(sellers))
    return data


def load():
    require(r.w.digest(OUT) == PIN)
    return check(json.loads(OUT.read_bytes(), object_pairs_hook=unique))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    data = load()
    if args.replay:
        require(check(gather()) == data)
    for name, block in data["summary"]["combined"]["groups"].items():
        rows = block["counts"]
        print(
            name,
            "events and links",
            rows["all"],
            "condition edits",
            rows["condition"],
            "no date or wording edits",
            rows["standalone"],
        )


if __name__ == "__main__":
    main()
