"""Simulate self-scheduled shopping-agent visits with no future price inputs."""

import argparse
import json
from collections import Counter
from datetime import date
from itertools import combinations, pairwise

from . import catch_renew_notice as notice

ext, check, sha, encode = notice.ext, notice.check, notice.sha, notice.encode
OUT = notice.OUT.with_name("catch-renew-clockfit.json")
PLAN = ext.PLAN.with_name("catch-renew-clockfit-plan.ko.md")
PIN = "d39a3d5f4e800485b9e4600e65eb03f362d6d754ff9353489e25831aff566237"
RESULT = "6b893778b5fb9fa0b507a6a66e7501690c211476e0adaddfe62a9c6d88da1be6"
COHORTS = ("discount", "normal")
EVIDENCE = ("seller", "local")
BUDGETS = (1, 2)
HORIZON = 7
EVERY = tuple(range(1, 8))
WEEK = tuple(range(7))
METHODS = (
    "fixed",
    "early",
    "late",
    "common",
    "common_reach",
    "weekday",
    "weekday_reach",
    "minus",
    "plus",
)
STATS = (
    "eligible",
    "complete",
    "unknown",
    "unclosed",
    "enrolled",
    "censored",
    "no_target",
)
FIELDS = (
    "timely",
    "hit",
    "outside",
    "missed",
    "gain",
    "loss",
    "timely_gain",
    "timely_loss",
    "unclosed_hit",
    "delay_panels",
)


def mask(days):
    return sum(1 << (day - 1) for day in days)


def eligible(values, cap):
    """Full dated proof, one bit per potential visit. Bit zero means two days later."""
    normal = max(0, -values[0])
    dates = 0
    for t, current in enumerate(values[1:]):
        if current < 0:
            normal = -current
        elif 0 < current <= cap and current < normal:
            dates |= 1 << t
    return dates


def timely(dates):
    """There is no intervening regular observation between adjacent eligible plates."""
    first = dates & -dates
    return dates & (first | (first << 1))


def local(values, cap, visits):
    regular = max(0, -values[0])
    for when in visits:
        current = values[when]
        if current < 0:
            regular = -current
        elif 0 < current <= cap and current < regular:
            return when
    return 0


def choose(dates, visits):
    found = dates & mask(visits)
    return (found & -found).bit_length()


def cohort(days, panels, name):
    check(name in COHORTS and len(panels) == len(days) > HORIZON)
    check(all((b - a).days == 2 for a, b in pairwise(days)))
    traces = Counter()
    stats = [dict.fromkeys(STATS, 0) for _ in WEEK]
    for i, items in enumerate(panels):
        wd = days[i].weekday()
        current = stats[wd]
        for key, value in items.items():
            if name == "normal":
                if i == 0 or value >= 0 or (cap := panels[i - 1].get(key, 0)) <= 0:
                    continue
            else:
                if value <= 0:
                    continue
                cap = value
            if i + HORIZON >= len(panels):
                current["censored"] += 1
                continue
            current["enrolled"] += 1
            values = tuple(row.get(key, 0) for row in panels[i : i + HORIZON + 1])
            if not all(values):
                current["unknown"] += 1
                continue
            current["complete"] += 1
            dates = eligible(values, cap)
            first = (dates & -dates).bit_length()
            unclosed = bool(first) and min(values[first + 1 :], default=1) > 0
            current["unclosed"] += int(unclosed)
            current["eligible"] += int(bool(dates))
            current["no_target"] += int(not dates)
            traces[wd, cap, values, dates, unclosed] += 1
    totals = {k: sum(day[k] for day in stats) for k in STATS}
    check(sum(traces.values()) == totals["complete"])
    return traces, {
        **totals,
        "week": stats,
        "common_reads": totals["enrolled"] * (1 if name == "discount" else 2),
    }


def train_table(traces, k):
    counts = Counter()
    for (wd, _, _, dates, _), weight in traces.items():
        if dates:
            counts[wd, dates] += weight
    scores = {}
    for visits in combinations(EVERY, k):
        m = mask(visits)
        cells = [[0, 0] for _ in WEEK]
        for (wd, dates), weight in counts.items():
            if dates & m:
                cells[wd][1] += weight
                if timely(dates) & m:
                    cells[wd][0] += weight
        cells.append([sum(c[f] for c in cells) for f in (0, 1)])
        scores[visits] = cells
    return scores


def best(scores, day, reach=False):
    """Stable exhaustive search. Last column pools all enrollment weekdays."""
    if not any(rows[day][1] for rows in scores.values()):
        day = -1

    def key(visits):
        soon, hit = scores[visits][day]
        return (-hit, -soon, visits) if reach else (-soon, -hit, visits)

    return min(scores, key=key)


def shift(visits, by):
    """Nearest admissible shift while preserving the visit count and order."""
    return tuple(
        max(i + 1, min(HORIZON - len(visits) + 1 + i, day + by))
        for i, day in enumerate(visits)
    )


def fit(traces, k):
    check(k in BUDGETS)
    table = train_table(traces, k)
    weekdays = [best(table, i) for i in WEEK]
    return {
        "fixed": [(4,) if k == 1 else (4, 7)] * 7,
        "early": [EVERY[:k]] * 7,
        "late": [EVERY[-k:]] * 7,
        "common": [best(table, -1)] * 7,
        "common_reach": [best(table, -1, True)] * 7,
        "weekday": weekdays,
        "weekday_reach": [best(table, i, True) for i in WEEK],
        "minus": [shift(t, -1) for t in weekdays],
        "plus": [shift(t, 1) for t in weekdays],
    }


def blank():
    return {**dict.fromkeys(FIELDS, 0), "week_hit": [0] * 7, "week_timely": [0] * 7}


def evaluate(traces, counts, appointments):
    """Choose on available observations first, then grade against complete traces."""
    metrics = {key: {ev: blank() for ev in EVIDENCE} for key in appointments}
    for (wd, cap, values, dates, open_end), weight in traces.items():
        on_time = timely(dates)
        start = (dates & -dates).bit_length()
        memo = {}
        for key, clock in appointments.items():
            visits = clock[wd]
            if visits not in memo:
                memo[visits] = (choose(dates, visits), local(values, cap, visits))
        baseline = memo[appointments["common"][wd]]
        for key, clock in appointments.items():
            for ev, when, prior in zip(
                EVIDENCE, memo[clock[wd]], baseline, strict=True
            ):
                row = metrics[key][ev]
                picked = (1 << (when - 1)) if when else 0
                previous = (1 << (prior - 1)) if prior else 0
                hit = bool(dates & picked)
                was_hit = bool(dates & previous)
                soon = bool(on_time & picked)
                was_soon = bool(on_time & previous)
                if hit:
                    row["hit"] += weight
                    row["week_hit"][wd] += weight
                    row["delay_panels"] += (when - start) * weight
                    if open_end:
                        row["unclosed_hit"] += weight
                elif when:
                    row["outside"] += weight
                if soon:
                    row["timely"] += weight
                    row["week_timely"][wd] += weight
                if hit != was_hit:
                    row["gain" if hit else "loss"] += weight
                if soon != was_soon:
                    row["timely_gain" if soon else "timely_loss"] += weight
    for entry in metrics.values():
        for row in entry.values():
            row["missed"] = counts["eligible"] - row["hit"]
    return metrics


def score(traces, counts, plans):
    budgets = {}
    for k, clocks in plans.items():
        result = evaluate(traces, counts, clocks)
        # A diagnostic ceiling for fixed schedules. Never feed this back to fit().
        table = train_table(traces, k)
        best_days = best(table, -1)
        soon, hit = table[best_days][-1]
        budgets[str(k)] = {
            "reads": counts["enrolled"] * k,
            "methods": result,
            "hindsight": {"slots": list(best_days), "timely": soon, "hit": hit},
        }
    check(
        all(
            local(values, cap, EVERY) == choose(dates, EVERY)
            for _, cap, values, dates, _ in traces
        )
    )
    return {
        **counts,
        "budgets": budgets,
        "every": {
            "reads": counts["enrolled"] * HORIZON,
            "hit": counts["eligible"],
            "timely": counts["eligible"],
            "outside": 0,
        },
    }


def source(days, panels):
    return {
        "first": days[0].isoformat(),
        "last": days[-1].isoformat(),
        "panels": len(panels),
        "records": sum(map(len, panels)),
        "empty": [d.isoformat() for d, p in zip(days, panels, strict=True) if not p],
    }


def pins():
    return {
        "plan": sha(PLAN.read_bytes()),
        "training": notice.DATA["supplement"][2],
        "notice": notice.RESULT,
        "test": ext.INPUT_SHA,
    }


def replay():
    check(pins()["plan"] == PIN)
    notice.verify()
    meta, training = notice.load("supplement")
    stored = json.loads(notice.OUT.read_bytes())["groups"]["supplement"]
    check(all(meta[k] == stored[k] for k in meta))
    dates = [date.fromisoformat(d) for d in sorted(meta["schedule"])]
    plans = {}
    result = {}
    for name in COHORTS:
        paths, counts = cohort(dates, training, name)
        plans[name] = {k: fit(paths, k) for k in BUDGETS}
        result[name] = {
            "slots": json.loads(json.dumps(plans[name])),
            "train": score(paths, counts, plans[name]),
        }
    frozen = sha(encode({k: v["slots"] for k, v in result.items()}))
    # Strictly later evaluation data are loaded only after both policies are fixed.
    test_days = [date.fromisoformat(d) for d in ext.LATER]
    check(max(dates) < min(test_days))
    manifest, _ = ext.read()
    entries = [ext.plate(day, 0) for day in ext.LATER]
    check(
        encode([rec for _, _, rec in entries])
        == encode(manifest["files"][-len(entries) :])
    )
    tested = [a for a, _, _ in entries]
    for name in COHORTS:
        paths, counts = cohort(test_days, tested, name)
        result[name]["test"] = score(paths, counts, plans[name])
    return validate(
        {
            "sources": pins(),
            "groups": result,
            "schedule": frozen,
            "train": source(dates, training),
            "test": source(test_days, tested),
        }
    )


def validate_slots(plans, k):
    check(set(plans) == set(METHODS))
    for name, rows in plans.items():
        check(len(rows) == 7)
        for wd, slots in enumerate(rows):
            check(
                type(slots) is list and len(slots) == k and sorted(set(slots)) == slots
            )
            check(all(type(t) is int and 1 <= t <= 7 for t in slots))
            if name in ("common", "common_reach", "early", "late", "fixed"):
                check(slots == rows[0])
            if name in ("minus", "plus"):
                check(
                    list(shift(plans["weekday"][wd], 1 if name == "plus" else -1))
                    == slots
                )
    check(plans["early"][0] == list(EVERY[:k]))
    check(plans["late"][0] == list(EVERY[-k:]))
    check(plans["fixed"][0] == ([4] if k == 1 else [4, 7]))


def validate_metrics(p, common, total):
    check(set(p) == {*FIELDS, "week_timely", "week_hit"})
    check(all(type(p[k]) is int and p[k] >= 0 for k in FIELDS))
    check(p["timely"] <= p["hit"] <= total["eligible"])
    check(p["hit"] + p["missed"] == total["eligible"])
    check(p["outside"] + p["hit"] <= total["complete"])
    check(p["unclosed_hit"] <= min(p["hit"], total["unclosed"]))
    check(p["hit"] - p["unclosed_hit"] <= total["eligible"] - total["unclosed"])
    check(p["delay_panels"] <= p["hit"] * 6)
    for field, prefix in (("hit", ""), ("timely", "timely_")):
        gain, loss = p[prefix + "gain"], p[prefix + "loss"]
        check(gain <= p[field] and loss <= common[field])
        check(common[field] + gain == p[field] + loss <= total["eligible"])
        check(p[field] == sum(p["week_" + field]))
    for hit, soon, stats in zip(
        p["week_hit"], p["week_timely"], total["week"], strict=True
    ):
        check(type(hit) is type(soon) is int and 0 <= soon <= hit <= stats["eligible"])


def validate(doc):
    check(set(doc) == {"sources", "groups", "train", "test", "schedule"})
    check(doc["sources"] == pins() and doc["sources"]["plan"] == PIN)
    notice.verify()
    training = json.loads(notice.OUT.read_bytes())["groups"]["supplement"]["files"]
    archive, _ = ext.read()
    test = archive["files"][-len(ext.LATER) :]
    for name, files in (("train", training), ("test", test)):
        check(
            doc[name]
            == {
                "panels": len(files),
                "records": sum(r["used"] for r in files),
                "empty": [r["day"] for r in files if not r["used"]],
                "first": files[0]["day"],
                "last": files[-1]["day"],
            }
        )
    check(doc["train"]["last"] < doc["test"]["first"])
    check(set(doc["groups"]) == set(COHORTS))
    check(
        doc["schedule"]
        == sha(encode({k: v["slots"] for k, v in doc["groups"].items()}))
    )
    for group, series in doc["groups"].items():
        check(
            set(series) == {"train", "test", "slots"}
            and set(series["slots"]) == {"1", "2"}
        )
        for period in ("train", "test"):
            total = series[period]
            check(set(total) == {*STATS, "week", "common_reads", "budgets", "every"})
            check(len(total["week"]) == 7)
            for stats in [total, *total["week"]]:
                check(all(type(stats[k]) is int and stats[k] >= 0 for k in STATS))
                check(stats["enrolled"] == stats["unknown"] + stats["complete"])
                check(stats["complete"] == stats["eligible"] + stats["no_target"])
                check(stats["unclosed"] <= stats["eligible"])
            check(all(sum(d[k] for d in total["week"]) == total[k] for k in STATS))
            check(
                total["common_reads"]
                == total["enrolled"] * (1 if group == "discount" else 2)
            )
            check(
                total["every"]
                == {
                    "reads": total["enrolled"] * 7,
                    "hit": total["eligible"],
                    "timely": total["eligible"],
                    "outside": 0,
                }
            )
            check(set(total["budgets"]) == {"1", "2"})
            for key, run in total["budgets"].items():
                k = int(key)
                plans = series["slots"][key]
                validate_slots(plans, k)
                check(run["reads"] == k * total["enrolled"])
                table = run["methods"]
                check(set(table) == set(METHODS))
                for name, info in table.items():
                    check(set(info) == set(EVIDENCE) and info["seller"]["outside"] == 0)
                    check(info["seller"]["hit"] >= info["local"]["hit"])
                    if group == "discount" and k == 1:
                        check(info["local"]["hit"] == info["local"]["outside"] == 0)
                    for method, row in info.items():
                        baseline = table["common"][method]
                        validate_metrics(row, baseline, total)
                        if plans[name] == plans["common"]:
                            check(
                                row == baseline
                                and not (row["gain"] or row["timely_gain"])
                            )
                best_fixed = run["hindsight"]
                check(
                    len(best_fixed["slots"]) == k
                    and best_fixed["timely"] <= best_fixed["hit"] <= total["eligible"]
                )
                check(
                    all(
                        best_fixed["timely"] >= table[m]["seller"]["timely"]
                        for m in ("common", "common_reach", "early", "late", "fixed")
                    )
                )
                if period == "train":
                    check(best_fixed["slots"] == plans["common"][0])
                    for name, criterion in (
                        ("weekday", "timely"),
                        ("weekday_reach", "hit"),
                    ):
                        check(
                            table[name]["seller"][criterion]
                            >= table["common"]["seller"][criterion]
                        )
    return doc


def verify():
    data = OUT.read_bytes()
    check(sha(data) == RESULT)
    doc = json.loads(data)
    check(encode(doc) == data)
    return validate(doc)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    saved = verify()
    if args.replay:
        check(encode(replay()) == encode(saved))
    for name, group in saved["groups"].items():
        for k, results in group["test"]["budgets"].items():
            print(
                name,
                k,
                group["test"]["eligible"],
                {
                    policy: (scores["seller"]["timely"], scores["seller"]["hit"])
                    for policy, scores in results["methods"].items()
                },
            )
