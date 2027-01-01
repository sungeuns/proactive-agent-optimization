"""Offline partial calendars, recurrent reads and equal-budget checks."""

import argparse
import hashlib
import json
from functools import lru_cache

from . import launch_history as lab

OUT = lab.OUT.with_name("launch-coverage.json")
SCENARIOS = (
    "all",
    "p95",
    "p90",
    "p80",
    "p50",
    "late10",
    "repair10",
    "winter_gap",
    "cluster90",
    "changes_push",
)


@lru_cache(None)
def even(n, count):
    """Centres of equal groups of contemporaneous sampling slots."""
    return (
        sum(1 << ((2 * j + 1) * n // (2 * count)) for j in range(min(n, count)))
        if count < n
        else (1 << n) - 1
    )


def draw(t, i):
    return (
        int.from_bytes(
            hashlib.blake2s(f"lc1/{t}/{i}".encode(), digest_size=4).digest(), "big"
        )
        % 100
    )


def opportunities(table, ids, first, ticks, at):
    index = {t: j for j, t in enumerate(ticks)}
    for i, t in first.items():
        frozen = next(p for u, p, _ in reversed(table[i]) if u < at)
        end = next(
            (
                u
                for u, p, b in table[i]
                if t < u < at + lab.WEEK and not (0 < p < b and 5 * p <= 4 * frozen)
            ),
            None,
        )
        start = index[t]
        stop = index[end] if end else len(ticks)
        yield (
            ids[i],
            1 << start,
            (1 << stop) - (1 << start),
            bool(end and end - t <= 86400),
        )


def wakes(mode, launches, changes, n, groups, winter, mid):
    masks = [0] * groups
    rows = late = 0
    for j, g, r, cluster in changes if mode == "changes_push" else launches:
        if mode.startswith("p") and r >= int(mode[1:]):
            continue
        if mode == "cluster90" and cluster >= 90:
            continue
        if mode == "winter_gap" and j == winter:
            continue
        if (
            mode in ("late10", "repair10")
            and r < 10
            and not (mode == "repair10" and j >= mid)
        ):
            j += 1
            late += 1
        if j < n:
            rows += 1
            masks[g] |= 1 << j
    return masks, rows, late


def score(masks, targets, n, polls, files):
    if polls == "silent":
        paid = [m or even(n, 1) for m in masks]
    elif polls == "two":
        paid = [(m & -m) or even(n, 1) for m in masks]
    else:
        periodic = even(n, polls)
        paid = [m | periodic for m in masks]
    cost = files * len(masks) + sum(m.bit_count() for m in paid)
    exact = window = short = base_exact = base_window = base_short = 0
    for group, instant, span, brief in targets:
        selected = paid[group]
        direct = even(n, selected.bit_count() + files)
        exact += bool(selected & instant)
        window += bool(selected & span)
        short += brief and bool(selected & span)
        base_exact += bool(direct & instant)
        base_window += bool(direct & span)
        base_short += brief and bool(direct & span)
    return {
        "gets": cost,
        "exact": exact,
        "window": window,
        "short": short,
        "even_exact": base_exact,
        "even_window": base_window,
        "even_short": base_short,
    }


def run_week(table, counts, at, k):
    ids, _, discounts, launches, first, _, _ = lab.cohort(table, at, 80)
    ticks = sorted(t for t in counts if at <= t < at + lab.WEEK)
    idx = {t: j for j, t in enumerate(ticks)}
    which = {i: p // k for p, i in enumerate(ids)}
    groups = lab.pages(len(ids), k)
    n = len(ticks)
    targets = list(opportunities(table, which, first, ticks, at))

    def slots(rows):
        return [(idx[t], which[i], draw(t, i), draw(t, 0)) for t, i in rows]

    # Exploratory phase shift: Thursday 18 UTC paired with Monday 06 UTC.
    phase = {
        next(j for j, t in enumerate(ticks) if t >= at + h * 3600) for h in (6, 90)
    }
    lab.require(len(phase) == 2)
    aligned = score([sum(1 << j for j in phase)] * groups, targets, n, 0, 0)
    sales = slots(launches)
    changes = slots(discounts)
    mid = next(j for j, t in enumerate(ticks) if t >= at + lab.WEEK // 2)
    winter = next(
        (
            j
            for j, t in enumerate(ticks)
            if lab.raw.stamp(t) >= lab.EVENTS["winter"][0].replace("Z", "+00:00")
        ),
        None,
    )
    out = {
        "poll_all": n * groups,
        "groups": groups,
        "targets": len(targets),
        "aligned": aligned,
        "brief": sum(s[-1] for s in targets),
        "launches": len(launches),
    }
    for mode in SCENARIOS:
        masks, rows, late = wakes(mode, sales, changes, n, groups, winter, mid)
        files = 0 if mode == "changes_push" else 2 if mode == "repair10" else 1
        case = {"rows": rows, "late": late, "wakes": sum(m.bit_count() for m in masks)}
        for p in (0, 1, 2, "silent", "two") if files == 1 else (0, 1, 2):
            case[str(p)] = score(masks, targets, n, p, files)
        out[mode] = case
    return out


def total(rows):
    return {
        k: (
            total([r[k] for r in rows])
            if isinstance(v, dict)
            else sum(r[k] for r in rows)
        )
        for k, v in rows[0].items()
    }


def replay(path):
    table, counts = lab.raw.read_steam(path)
    table = {int(i): h for i, h in table.items()}
    report = {"sha": lab.raw.STEAM, "samples": {}}
    for k in (1, 10, 100):
        weeks = [run_week(table, counts, lab.FIRST + j * lab.WEEK, k) for j in range(5)]
        report["samples"][str(k)] = {
            "all": total(weeks),
            "before_winter": total(weeks[:-1]),
            "winter_week": weeks[-1],
        }
    return report


def check(report):
    lab.require(report["sha"] == lab.raw.STEAM)
    source = json.loads(lab.OUT.read_text())["weeks"]["80"]
    for k in ("1", "10", "100"):
        part = report["samples"][k]
        row = part["all"]
        lab.require(total([part["before_winter"], part["winter_week"]]) == row)
        lab.require(row["targets"] == sum(w["first"] for w in source.values()))
        lab.require(
            row["poll_all"] == sum(w["panels"][k]["poll"] for w in source.values())
        )
        lab.require(
            row["all"]["0"]["exact"]
            == sum(w["panels"][k]["hits"] for w in source.values())
        )
        for sample in part.values():
            lab.require(sample["aligned"]["gets"] == 2 * sample["groups"])
            for name in SCENARIOS:
                case = sample[name]
                for p in (
                    ("0", "1", "2", "silent", "two")
                    if name not in ("repair10", "changes_push")
                    else ("0", "1", "2")
                ):
                    v = case[p]
                    if p == "two":
                        lab.require(v["gets"] == 2 * sample["groups"])
                    else:
                        lab.require(v["gets"] >= case["wakes"])
                    for prefix in ("", "even_"):
                        lab.require(
                            0
                            <= v[prefix + "exact"]
                            <= v[prefix + "window"]
                            <= sample["targets"]
                        )
                        lab.require(
                            0
                            <= v[prefix + "short"]
                            <= min(sample["brief"], v[prefix + "window"])
                        )
                lab.require(case["0"]["gets"] <= case["1"]["gets"] <= case["2"]["gets"])
            lab.require(sample["changes_push"]["0"]["exact"] == sample["targets"])


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("--replay", type=lab.Path)
    cli.add_argument("--save", action="store_true")
    args = cli.parse_args()
    data = replay(args.replay) if args.replay else json.loads(OUT.read_text())
    check(data)
    if args.save and args.replay:
        OUT.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")
    elif args.replay:
        lab.require(json.loads(OUT.read_text()) == data)
    print("Coverage verified")
