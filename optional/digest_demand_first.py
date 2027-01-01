"""One opportunity per participant, with one independent compact-only control."""

import argparse
import json
from collections import Counter
from functools import cache
from pathlib import Path

from . import digest_demand as dd
from . import digest_demand_layout as lab
from . import pool_interest as p

OUT = dd.OUT.with_name("digest-demand-first.json")
MONTH = "2019-Nov"
STYLES = (*lab.digest.FORMATS, "only")
SIZES = ("all", "small")


@cache
def body(n, k):
    if k != "only":
        return lab.template(n, k)
    head, _, _ = lab.template(n, "lead").partition("</pre>")
    return head + "</pre>\r\n"


@cache
def bounds(n, k, cap):
    notice = body(n, k)
    prefix = len(lab.digest.inspect(notice, "lead" if k == "only" else k, cap))
    return prefix, n if len(notice) <= cap else 0


def first_offers(panel):
    profiles, prices, interest, _ = panel
    stats, index, ranking, _ = dd.public(prices, interest, (lab.WIDTH,))
    sizes = stats["new_by_day"]
    rows = []
    for values in profiles.values():
        ids = [
            sku
            for sku, mask in values.items()
            if (mask & p.DAYS).bit_count() >= 2
            and not mask & p.PURCHASE
            and sku in index
        ]
        matched = [ranking[sku] for sku in ids if sku in ranking]
        if not matched:
            continue
        day = min(d for d, _, _ in matched)
        offsets = []
        for _, i, j in (m for m in matched if m[0] == day):
            pair = []
            for order in (i, j):
                page, pos = divmod(order - 1, lab.WIDTH)
                n = min(lab.WIDTH, sizes[day - 1] - page * lab.WIDTH)
                p.require(0 <= pos < n)
                pair.append((page, pos, n))
            offsets.append(pair)
        rows.append((len(ids), offsets))
    return rows, sizes


def distinct(rows, k, cap):
    result = {}
    for idx, order in enumerate(("id", "popular")):
        score = Counter(visible=0, complete=0, first=0, first_complete=0)
        for _, offsets in rows:
            any_visible = any_complete = first = first_complete = False
            for pair in offsets:
                page, pos, n = pair[idx]
                seen, whole = bounds(n, k, cap)
                any_visible |= pos < seen
                any_complete |= pos < whole
                if not page:
                    first |= pos < seen
                    first_complete |= pos < whole
            score["visible"] += any_visible
            score["complete"] += any_complete
            score["first"] += first
            score["first_complete"] += first_complete
        result[order] = dict(score)
    return result


def only_control(sizes, cap):
    max_fit = max(n for n in range(1, lab.WIDTH + 1) if len(body(n, "only")) <= cap)
    summary = Counter(
        fit=max_fit,
        fit_messages=0,
        visible=bounds(lab.WIDTH, "only", cap)[0],
        fixed_bytes=0,
        fixed_messages=0,
        complete=0,
    )
    for count in sizes:
        summary["fit_messages"] += (count + max_fit - 1) // max_fit
        for start in range(0, count, lab.WIDTH):
            n = min(count - start, lab.WIDTH)
            summary["fixed_messages"] += 1
            summary["fixed_bytes"] += len(body(n, "only"))
            summary["complete"] += int(bounds(n, "only", cap)[1] == n)
    return dict(summary)


def analyze(panel):
    rows, sizes = first_offers(panel)
    result = {"new_by_day": sizes, "only": {}}
    for n in SIZES:
        pool = rows if n == "all" else [r for r in rows if r[0] <= 4]
        result[n] = {"people": len(pool), "offers": sum(len(x[1]) for x in pool)}
        for cap in lab.LIMITS:
            result[n][str(cap)] = {k: distinct(pool, k, cap) for k in STYLES}
    for cap in lab.LIMITS:
        result["only"][str(cap)] = only_control(sizes, cap)
    return result


def check(data, reference):
    p.require(data["new_by_day"] == reference["store"]["new_by_day"])
    p.require(data["all"]["people"] == reference["repeat"]["users_with_drop"]["count"])
    p.require(data["all"]["offers"] <= reference["repeat"]["active_user_days"]["items"])
    p.require(0 < data["small"]["people"] <= data["all"]["people"])
    for cap in lab.LIMITS:
        p.require(data["only"][str(cap)] == only_control(data["new_by_day"], cap))
        for size in SIZES:
            section = data[size]
            count = section["people"]
            p.require(count <= section["offers"])
            table = section[str(cap)]
            p.require(set(table) == set(STYLES))
            for k in STYLES:
                for order in ("id", "popular"):
                    metric = table[k][order]
                    p.require(
                        0
                        <= metric["first_complete"]
                        <= metric["first"]
                        <= metric["visible"]
                        <= count
                    )
                    p.require(
                        metric["first_complete"]
                        <= metric["complete"]
                        <= metric["visible"]
                    )
                    if cap == 20000 and k in ("only", "table"):
                        p.require(metric["complete"] == count)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--archives", type=Path)
    cli.add_argument("--save", action="store_true")
    args = cli.parse_args()
    if args.save and not args.archives:
        cli.error("--save requires --archives")
    source = json.loads(dd.OUT.read_bytes())[MONTH]
    if args.archives:
        meta, panel = dd.load_panel(args.archives / f"{MONTH}.csv.gz", MONTH)
        p.require(meta == source["source"])
        data = analyze(panel)
    else:
        data = json.loads(OUT.read_bytes())
    check(data, source)
    if args.save:
        OUT.write_bytes(dd.render(data))
    else:
        p.require(OUT.read_bytes() == dd.render(data))
    print("Verified first-opportunity counts")
