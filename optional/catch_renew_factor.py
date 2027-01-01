"""Paired, clock-matched comparison of local observations and seller evidence."""

import argparse
import json
import re
from collections import Counter
from functools import lru_cache
from unittest.mock import patch

from . import catch_renew_fallback as ref

ext, check, encode, sha = ref.ext, ref.check, ref.encode, ref.sha
PLAN = ref.PLAN.with_name("catch-renew-factor-plan.ko.md")
OUT = ref.OUT.with_name("catch-renew-factor.json")
PIN = "109cef8788476d1c6d129eabc171f01dce69b543f3fdee736b1817e24aacae0f"
RESULT = "5e76e1add5f74afbf5286c1ec47db9c8c870f1fd7c5eda91aadee9509efde654"
NAMES = (
    "price",
    "drop",
    "changed",
    "local",
    "union",
    "fresh",
    "aware",
    "aware_union",
    "html",
    "seller",
)
CLOCKS = ("periodic", "mixed")
FIELDS = (
    "hit",
    "same_hit",
    "duplicate",
    "outside",
    "unclosed",
    "chosen",
    "missed",
    "seller_gain",
    "seller_loss",
    "timing_gain",
    "timing_loss",
    "combined_gain",
    "combined_loss",
)
DELAYS = ref.REGIMES["mixed"]
VISIBLE = re.compile(
    r"<p>(할인|일반) ([1-9][0-9]*)센트</p>"
    r"(?:<p>마지막 정상가 ([1-9][0-9]*)판 ([1-9][0-9]*)센트</p>)?"
)


def read_html(body):
    """Parse only this fixed visible text template, not arbitrary retail HTML."""
    match = VISIBLE.fullmatch(body)
    check(match is not None)
    label, cents, stamp, normal = match.groups()
    return (
        int(cents) * (1 if label == "할인" else -1),
        int(stamp or 0),
        int(normal or 0),
    )


@lru_cache(maxsize=8192)
def inputs(value, stamp, normal):
    """Prove equal observations through separate adapters before any decisions."""
    label = "할인" if value > 0 else "일반"
    body = f"<p>{label} {abs(value)}센트</p>"
    price = read_html(body)
    if stamp:
        body += f"<p>마지막 정상가 {stamp}판 {normal}센트</p>"
    html = read_html(body)
    packet = json.loads(
        encode(
            {
                "discount": value > 0,
                "cents": abs(value),
                "plate": stamp,
                "normal": normal,
            }
        )
    )
    seller = (
        packet["cents"] * (1 if packet["discount"] else -1),
        packet["plate"],
        packet["normal"],
    )
    check(price == (value, 0, 0) and html == seller == (value, stamp, normal))
    return price[0], html, seller


def views(values):
    """Construct read-time evidence forward only. Terminate on the first gap."""
    rows = []
    stamp = normal = 0
    for t, value in enumerate(values):
        if not value:
            break
        if value < 0:
            stamp, normal = t, -value
        rows.append(inputs(value, stamp, normal))
    return tuple(rows)


def clock(end, horizon, period, phase, inbox, mixed):
    """A slot is moved by arrival alone, even if earlier checks spent that proof."""
    visits = []
    moved = 0
    early = sorted(t for t, (age, _) in inbox.items() if age <= 2 and t < end)
    for due in range(phase, horizon + 1, period):
        now = due
        if mixed:
            for t in early:
                if due - period < t < due:
                    now = t
                    moved += 1
                    break
        if now >= end:
            break
        visits.append(now)
    return tuple(visits), moved


def witness(rows, visits, column):
    """One selection per new, directly verifiable regular observation."""
    selected = []
    used = 0
    for t in visits:
        value, stamp, normal = rows[t][column]
        if 0 < value < normal and stamp > used:
            used = stamp
            selected.append(t)
    return tuple(selected)


def decide(rows, visits, inbox):
    """Current-only arms never inspect seller fields. Aware arms see received stamps."""
    picks = [[] for _ in range(8)]
    latest_price = last_discount = rows[0][0]
    local = fresh = aware = last_normal = last_pick = received = 0
    mail = sorted(inbox)
    cursor = 0
    for t in visits:
        while cursor < len(mail) and mail[cursor] <= t:
            received = max(received, inbox[mail[cursor]][1])
            cursor += 1
        value = rows[t][0]
        if value < 0:
            latest_price = local = fresh = aware = -value
            last_normal = t
            continue
        changed = value != last_discount
        seen = value < local
        timely = value < fresh or (t in inbox and inbox[t][0] == 0)
        informed = value < aware or received > max(last_normal, last_pick)
        flags = (
            True,
            value < latest_price,
            changed,
            seen,
            seen or changed,
            timely,
            informed,
            informed or changed,
        )
        for arm, flag in zip(picks, flags, strict=True):
            if flag:
                arm.append(t)
        if seen:
            local = 0
        if timely:
            fresh = 0
        if informed:
            aware = 0
            last_pick = t
        latest_price = last_discount = value
    return tuple(map(tuple, picks)) + (
        witness(rows, visits, 1),
        witness(rows, visits, 2),
    )


def grade(picks, proof, labels):
    hits = set()
    duplicate = outside = unclosed = 0
    for t in picks:
        key = labels[t]
        if key < 0:
            unclosed += 1
        elif not proof[t] or not key:
            outside += 1
        elif key in hits:
            duplicate += 1
        else:
            hits.add(key)
    return frozenset(hits), duplicate, outside, unclosed


def blank():
    return dict(
        profiles=0,
        allocated=0,
        eligible=0,
        same=0,
        **{
            key: {
                "checks": 0,
                "moved": 0,
                "arms": {n: dict.fromkeys(FIELDS, 0) for n in NAMES},
            }
            for key in CLOCKS
        },
    )


def add(target, visits, moved, own, base, combined, eligible, same, weight):
    target["checks"] += len(visits) * weight
    target["moved"] += moved * weight
    for name, (hits, dup, outside, partial), (old, *_) in zip(
        NAMES, own, base, strict=True
    ):
        record = target["arms"][name]
        seller = own[-1][0]
        chosen = len(hits) + dup + outside + partial
        metrics = (
            len(hits),
            len(hits & same),
            dup,
            outside,
            partial,
            chosen,
            len(eligible - hits),
            len(seller - hits),
            len(hits - seller),
            len(hits - old),
            len(old - hits),
            len(combined - hits),
            len(hits - combined),
        )
        for field, n in zip(FIELDS, metrics, strict=True):
            if n:
                record[field] += n * weight


def accumulate(summary, horizon, values, qty, period):
    rows = views(values)
    proof, events = ref.public(values)
    _, labels, eligible, same = ext.cadence.reference(values, Counter())
    check(len(proof) == len(rows) == len(labels))
    multiplier = len(DELAYS) * qty
    summary["profiles"] += qty
    summary["allocated"] += horizon * multiplier
    summary["eligible"] += len(eligible) * period * multiplier
    summary["same"] += len(same) * period * multiplier
    if not any(v > 0 for v in values[1:]):
        for name in CLOCKS:
            summary[name]["checks"] += (len(rows) - 1) * multiplier
        return
    inboxes = Counter(tuple(sorted(ref.arrivals(events, d).items())) for d in DELAYS)
    for mail, repeats in inboxes.items():
        inbox = dict(mail)
        cache = {}

        def evaluate(visits, cache=cache, inbox=inbox):
            if visits not in cache:
                selections = decide(rows, visits, inbox)
                check(selections[-2] == selections[-1])
                result = tuple(grade(p, proof, labels) for p in selections)
                check(result[-1][0] == result[0][0] <= eligible)
                cache[visits] = result
            return cache[visits]

        for phase in range(1, period + 1):
            normal, _ = clock(len(rows), horizon, period, phase, inbox, False)
            moved, count = clock(len(rows), horizon, period, phase, inbox, True)
            base, mixed = evaluate(normal), evaluate(moved)
            for name, visits, number, scores in (
                ("periodic", normal, 0, base),
                ("mixed", moved, count, mixed),
            ):
                add(
                    summary[name],
                    visits,
                    number,
                    scores,
                    base,
                    mixed[-1][0],
                    eligible,
                    same,
                    qty * repeats,
                )


def group(panels):
    summaries = {str(p): blank() for p in ref.PERIODS}
    # Only ordering and equality of prices affect decisions. Check every distinct
    # actual-price trace through both readers before collapsing isomorphic paths.
    patterns = Counter()
    for (horizon, values), qty in ref.paths(panels).items():
        views(values)
        ranks = {v: i for i, v in enumerate(sorted({abs(x) for x in values if x}), 1)}
        clean = tuple(ranks[v] if v > 0 else -ranks[-v] if v else 0 for v in values)
        patterns[horizon, clean] += qty
    for (horizon, values), qty in patterns.items():
        for period in ref.PERIODS:
            accumulate(summaries[str(period)], horizon, values, qty, period)
    return summaries


def sources():
    return {
        "plan": sha(PLAN.read_bytes()),
        "fallback": ref.RESULT,
        "files": ext.INPUT_SHA,
        "schedule": ref.SCHEDULE,
        "earlier": ref.BLOBS,
    }


def replay():
    prior = ref.verify()
    manifest, _ = ext.read()
    groups = {}
    files = []
    for name, (days, store) in ext.GROUPS.items():
        entries = [ext.plate(day, store) for day in days]
        files.extend(rec for _, _, rec in entries)
        groups[name] = group([rows for rows, _, _ in entries])
    check(encode(files) == encode(manifest["files"]))
    schedule = prior["schedule"]
    with patch.object(ext, "DATA", ref.RAW), patch.object(ext, "SCHEDULE", schedule):
        check(
            sha(b"".join((ref.RAW / ext.source(d)[1]).read_bytes() for d in schedule))
            == ref.BLOBS
        )
        entries = [ext.plate(day, 0) for day in schedule]
    check(encode([r for _, _, r in entries]) == encode(prior["files"]))
    groups["earlier"] = group([rows for rows, _, _ in entries])
    return validate({"sources": sources(), "groups": groups})


def validate(doc):
    prior = ref.verify()
    _, earlier = ext.read()
    check(set(doc) == {"sources", "groups"} and doc["sources"] == sources())
    check(doc["sources"]["plan"] == PIN and set(doc["groups"]) == set(prior["groups"]))
    for name, series in doc["groups"].items():
        check(set(series) == {str(p) for p in ref.PERIODS})
        for p, summary in series.items():
            row = prior["groups"][name][p]
            check(set(summary) == set(blank()))
            check(all(type(summary[k]) is int for k in summary if k not in CLOCKS))
            check(summary["profiles"] == row["profiles"])
            check(summary["allocated"] == row["allocated"] * 4)
            check(summary["eligible"] == row["eligible"] * 4)
            check(0 <= summary["same"] <= summary["eligible"])
            check(summary["same"] % (4 * int(p)) == 0)
            old = row["cases"]["mixed"]["periodic"]
            base = summary["periodic"]
            check(base["checks"] == old["checks"] and base["moved"] == 0)
            check(base["arms"]["seller"]["hit"] == old["hit"])
            check(base["arms"]["seller"]["unclosed"] == old["partial"])
            if name in ext.GROUPS:
                control = earlier["groups"][name]["strict"]["periodic"]
                check(summary["same"] == 4 * int(p) * control["stats"]["same"])
                for rule, fields in control["cases"][p]["methods"].items():
                    for field, n in fields.items():
                        key = {"partial": "unclosed", "repeat": "duplicate"}.get(
                            field, field
                        )
                        check(base["arms"][rule][key] == n * 4)
            for key in CLOCKS:
                arm = summary[key]
                check(set(arm) == {"checks", "moved", "arms"})
                check(type(arm["checks"]) is int and type(arm["moved"]) is int)
                check(0 <= arm["moved"] <= arm["checks"] <= summary["allocated"])
                check(set(arm["arms"]) == set(NAMES))
                seller = arm["arms"]["seller"]
                check(seller == arm["arms"]["html"])
                check(seller["duplicate"] == seller["outside"] == 0)
                check(arm["arms"]["price"]["hit"] == seller["hit"])
                for rule, rec in arm["arms"].items():
                    check(set(rec) == set(FIELDS))
                    check(all(type(x) is int and x >= 0 for x in rec.values()))
                    check(rec["hit"] + rec["missed"] == summary["eligible"])
                    check(rec["same_hit"] <= min(rec["hit"], summary["same"]))
                    check(
                        rec["hit"] - rec["same_hit"]
                        <= summary["eligible"] - summary["same"]
                    )
                    check(
                        rec["same_hit"]
                        <= seller["same_hit"]
                        <= rec["same_hit"] + rec["seller_gain"]
                    )
                    check(
                        rec["chosen"]
                        == sum(
                            rec[k] for k in ("hit", "duplicate", "outside", "unclosed")
                        )
                        <= arm["checks"]
                    )
                    check(rec["seller_loss"] == 0)
                    check(rec["hit"] + rec["seller_gain"] == seller["hit"])
                    check(
                        rec["timing_gain"]
                        <= min(rec["hit"], base["arms"][rule]["missed"])
                    )
                    check(
                        rec["timing_loss"]
                        <= min(rec["missed"], base["arms"][rule]["hit"])
                    )
                    check(rec["combined_gain"] <= rec["missed"])
                    check(rec["combined_loss"] <= rec["hit"])
                    check(
                        rec["hit"] - rec["timing_gain"] + rec["timing_loss"]
                        == base["arms"][rule]["hit"]
                    )
                    check(
                        rec["hit"] + rec["combined_gain"] - rec["combined_loss"]
                        == summary["mixed"]["arms"]["seller"]["hit"]
                    )
                    if key == "periodic":
                        check(rec["timing_gain"] == rec["timing_loss"] == 0)
                    else:
                        check(rec["combined_gain"] == rec["seller_gain"])
                        check(rec["combined_loss"] == rec["seller_loss"])
        check(2 * series["7"]["same"] == series["14"]["same"])
    return doc


def verify():
    raw = OUT.read_bytes()
    check(sha(raw) == RESULT)
    doc = validate(json.loads(raw))
    check(encode(doc) == raw)
    return doc


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    data = verify()
    if args.replay:
        check(encode(replay()) == encode(data))
    for group_name, run in data["groups"].items():
        for period, item in run.items():
            print(
                group_name,
                period,
                item["eligible"],
                {
                    key: [
                        item[key]["arms"][n]["hit"]
                        for n in ("union", "aware", "aware_union", "seller")
                    ]
                    for key in CLOCKS
                },
            )
