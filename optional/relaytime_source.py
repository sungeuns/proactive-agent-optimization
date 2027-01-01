"""Offline product-window intersections on four pinned completejourney tables."""

import argparse
import bz2
import hashlib
import io
import json
import struct
from collections import Counter, defaultdict
from datetime import date
from itertools import combinations, pairwise
from pathlib import Path

from optional.coupons import FIRST, FOLDER, HASHES, LAST

OUT = Path(__file__).resolve().parents[1] / "results/relaytime-source.json"
PIN = "9094a8c6de4d1131f9e84de154f17fa848ee8b54172d627c7d4d20d8f7993e4c"
PINS = {name: digest for name, digest in HASHES.items() if name.endswith(".rda")}
SCENARIOS = ("full_bc", "exclude_last", "clip_bc", "remove_used", "pool_all")
FIELDS = {
    "campaign_descriptions": "campaign_id campaign_type start_date end_date",
    "campaigns": "campaign_id household_id",
    "coupons": "coupon_upc product_id campaign_id",
    "coupon_redemptions": "household_id coupon_upc campaign_id redemption_date",
}


def read_table(name):
    """Restricted RDX2/XDR reader for these exact files. No R runtime or execution."""
    file = name + ".rda"
    raw = (FOLDER / file).read_bytes()
    if hashlib.sha256(raw).hexdigest() != PINS[file]:
        raise ValueError("Unexpected input " + file)
    stream = io.BytesIO(bz2.decompress(raw))

    def integer():
        return int.from_bytes(stream.read(4), "big")

    def string():
        assert integer() == 0x40009
        return stream.read(integer()).decode("ascii")

    def attributes():
        result = {}
        while (marker := integer()) != 254:
            assert marker == 1026
            ref = integer()
            if ref == 1:
                key = string()
                symbols.append(key)
            else:
                assert ref & 255 == 255
                key = symbols[(ref >> 8) - 1]
            result[key] = vector()
        return result

    def vector():
        tag, n = integer(), integer()
        if tag == 16:
            return [string() for _ in range(n)]
        if tag == 13:
            return struct.unpack(f">{n}i", stream.read(n * 4))
        if tag == 0x30D:
            levels = struct.unpack(f">{n}i", stream.read(n * 4))
            meta = attributes()
            assert meta["class"] == ["ordered", "factor"]
            return [meta["levels"][x - 1] for x in levels]
        assert tag == 0x30E
        days = struct.unpack(f">{n}d", stream.read(n * 8))
        assert attributes()["class"] == ["Date"] and all(x.is_integer() for x in days)
        return [date(1970, 1, 1).toordinal() + int(x) for x in days]

    assert stream.read(7) == b"RDX2\nX\n" and integer() == 2
    stream.read(8)
    assert integer() == 1026 and integer() == 1 and string() == name
    symbols = [name]
    assert integer() == 0x313
    columns = [vector() for _ in range(integer())]
    meta = attributes()
    assert meta["names"] == FIELDS[name].split()
    assert meta["row.names"][-1] == -len(columns[0])
    assert integer() == 254 and not stream.read()
    return list(zip(*columns, strict=True))


def load():
    data = {k: read_table(k) for k in FIELDS}
    assert list(map(len, data.values())) == [27, 6589, 116204, 2102]
    return data


def audience(masks):
    """Partition household bitsets by exact nonempty candidate set."""
    seen = multiple = 0
    groups = []
    for current in masks:
        multiple |= current & seen
        groups = [
            s for group in groups for s in (group & current, group & ~current) if s
        ]
        if new := current & ~seen:
            groups.append(new)
        seen |= current
    total = seen.bit_count()
    coverage = [mask.bit_count() for mask in masks]
    pairs = [(a | b).bit_count() for a, b in combinations(masks, 2)] or coverage
    best = max(coverage)
    return multiple, {
        "product_days": 1,
        "assigned": total,
        "multiple": multiple.bit_count(),
        "groups": len(groups),
        "singletons": sum(group.bit_count() == 1 for group in groups),
        "split": int(len(groups) > 1),
        "no_common": int(best < total),
        "single_code_miss": total - best,
        "single_worst": total - min(coverage),
        "pair_best": total - max(pairs),
        "pair_worst": total - min(pairs),
        "two": int(len(masks) == 2),
        "three_plus": int(len(masks) >= 3),
    }


def measure(data, scenario, merge):
    assert scenario in SCENARIOS
    windows = {}
    for campaign, kind, start, end in data["campaign_descriptions"]:
        if scenario != "pool_all" and kind not in ("Type B", "Type C"):
            continue
        if scenario not in ("pool_all", "clip_bc") and (start < FIRST or end > LAST):
            continue
        start = max(FIRST, start)
        stop = min(LAST + 1, end + int(scenario != "exclude_last"))
        if start < stop:
            windows[campaign] = (start, stop)
    assigned = [(c, h) for c, h in data["campaigns"] if c in windows]
    people = {h: 1 << i for i, h in enumerate(sorted({h for _, h in assigned}))}
    members = defaultdict(int)
    for c, h in assigned:
        members[c] |= people[h]
    products = defaultdict(set)
    codes = set()
    for u, p, c in data["coupons"]:
        if c in windows:
            products[p].add((c, u))
            codes.add((c, u))
    assert set(members) == set(windows) == {c for c, _ in codes}
    used = defaultdict(list)
    if scenario == "remove_used":
        for h, u, c, d in data["coupon_redemptions"]:
            if (c, u) in codes and windows[c][0] <= d < windows[c][1]:
                assert members[c] & people[h]
                used[c, u].append((d + 1, people[h]))
    all_days, overlap_days = Counter(), Counter()
    code_sets = Counter()
    active = set()
    overlap = set()
    personal = set()
    both_people = both_products = overlap_products = 0
    # Products with the exact same campaign-code map share all change points.
    for pairs, count in Counter(frozenset(v) for v in products.values()).items():
        cuts = sorted(
            {day for c, u in pairs for day in windows[c]}
            | {day for k in pairs for day, _ in used[k]}
        )
        has_overlap = has_both = False
        for start, stop in pairwise(cuts):
            masks = defaultdict(int)
            for c, u in pairs:
                if windows[c][0] <= start < windows[c][1]:
                    mask = members[c]
                    for clear, bit in used[c, u]:
                        if clear <= start:
                            mask &= ~bit
                    # Public choice sets survive private redemptions.
                    masks[u if merge else (c, u)] |= mask
            if not any(masks.values()):
                continue
            active.update(range(start, stop))
            both, row = audience(masks.values())
            both_people |= both
            for key, value in row.items():
                all_days[key] += count * (stop - start) * value
            if len(masks) > 1:
                code_sets[frozenset(masks)] += count * (stop - start)
                has_overlap = True
                overlap.update(range(start, stop))
                for key, value in row.items():
                    overlap_days[key] += count * (stop - start) * value
                if both:
                    has_both = True
                    personal.update(range(start, stop))
                    overlap_days["personal_days"] += count * (stop - start)
        overlap_products += count * has_overlap
        both_products += count * has_both
    overlap_days["personal_days"] += 0
    for key in all_days:
        overlap_days[key] += 0
    return {
        "campaigns": len(windows),
        "assignments": len(assigned),
        "households": len(people),
        "campaign_codes": len(codes),
        "upcs": len({u for _, u in codes}),
        "products": len(products),
        "overlap_products": overlap_products,
        "multiple_products": both_products,
        "code_sets": len(code_sets),
        "largest_set_days": max(code_sets.values(), default=0),
        "days": len(active),
        "overlap_days": len(overlap),
        "multiple_days": len(personal),
        "multiple_households": both_people.bit_count(),
        "total": dict(all_days),
        "overlap": dict(overlap_days),
    }


def check_calendar(data, report):
    """Recount primary overlap by expanding each campaign day, without interval grouping."""
    dates = {
        c: range(a, b + 1)
        for c, t, a, b in data["campaign_descriptions"]
        if t in ("Type B", "Type C") and FIRST <= a <= b <= LAST
    }
    by_product = defaultdict(set)
    for u, p, c in data["coupons"]:
        if c in dates:
            by_product[p].add((c, u))
    sizes = Counter()
    for pairs in by_product.values():
        days = defaultdict(set)
        for c, u in pairs:
            for day in dates[c]:
                days[day].add(u)
        sizes.update(map(len, days.values()))
    primary = report["panels"]["full_bc"]["upc"]
    assert sum(sizes.values()) == primary["total"]["product_days"]
    assert sizes[2] == primary["overlap"]["two"]
    assert (
        sum(n for k, n in sizes.items() if k >= 3) == primary["overlap"]["three_plus"]
    )


def build():
    data = load()
    report = {
        "pins": PINS,
        "panels": {
            scenario: {
                label: measure(data, scenario, merge)
                for label, merge in (("upc", True), ("separate", False))
            }
            for scenario in SCENARIOS
        },
    }
    check_calendar(data, report)
    return report


def verify(report):
    assert report["pins"] == PINS
    assert set(report["panels"]) == set(SCENARIOS)
    for panel in report["panels"].values():
        merged, separate = panel["upc"], panel["separate"]
        assert merged["total"]["assigned"] == separate["total"]["assigned"]
        for metric in ("multiple", "single_code_miss", "groups"):
            assert merged["total"][metric] <= separate["total"][metric]
        assert merged["overlap"]["product_days"] <= separate["overlap"]["product_days"]
        for row in panel.values():
            all_days, overlap = row["total"], row["overlap"]
            assert row["multiple_days"] <= row["overlap_days"] <= row["days"] <= 365
            assert (
                row["multiple_products"] <= row["overlap_products"] <= row["products"]
            )
            assert row["multiple_households"] <= row["households"]
            assert (
                overlap["personal_days"]
                <= overlap["product_days"]
                <= all_days["product_days"]
            )
            assert all_days["assigned"] <= all_days["product_days"] * row["households"]
            assert (
                all_days["groups"] - overlap["groups"]
                == all_days["product_days"] - overlap["product_days"]
            )
            assert overlap["two"] + overlap["three_plus"] == overlap["product_days"]
            for key in (
                "multiple",
                "single_code_miss",
                "split",
                "no_common",
                "single_worst",
                "pair_best",
                "pair_worst",
                "two",
                "three_plus",
            ):
                assert all_days[key] == overlap[key]
            for bucket in [all_days, overlap]:
                assert bucket["no_common"] <= bucket["split"] <= bucket["product_days"]
                assert bucket["product_days"] <= bucket["groups"] <= bucket["assigned"]
                assert bucket["singletons"] <= bucket["groups"]
                assert bucket["multiple"] <= bucket["assigned"]
                assert (
                    bucket["no_common"]
                    <= bucket["single_code_miss"]
                    <= bucket["single_worst"]
                    <= bucket["assigned"]
                )
                assert 0 <= bucket["pair_best"] <= bucket["single_code_miss"]
                assert (
                    bucket["pair_best"]
                    <= bucket["pair_worst"]
                    <= bucket["single_worst"]
                )
    main = report["panels"]["full_bc"]["upc"]
    assert (main["campaigns"], main["assignments"], main["campaign_codes"]) == (
        15,
        2010,
        222,
    )
    return report


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O for checks")
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--record", action="store_true")
    group.add_argument("--replay", action="store_true")
    options = parser.parse_args()
    if options.record:
        OUT.write_text(json.dumps(verify(build()), indent=2, sort_keys=True) + "\n")
    raw = OUT.read_bytes()
    saved = verify(json.loads(raw))
    digest = hashlib.sha256(raw).hexdigest()
    if not options.record:
        assert digest == PIN
    if options.replay:
        assert verify(build()) == saved
    print("Relaytime source", digest)
