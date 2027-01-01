"""Compare recorded promotion deadlines. Raw inputs stay outside the repository."""

import argparse
import csv
import hashlib
import json
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from itertools import pairwise
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "results/change-history.json"
SOURCE = "https://www.kaggle.com/datasets/erlichsefi/israeli-supermarkets-2024"
BASE = (713, 720, 727, 734, 741, 748, 755, 762)
CHECK = ((721, 728), (742, 749))
LEADS = (1, 3, 7, 14)
HORIZONS = (7, 14, 30)
SHA = {
    713: "635e69272046e004c80293d8da606ae1f03d2a9a2f973b64c4b7c973ca5204cc",
    720: "6eee735ca1766d34d52f382f210877668d3666680d88ef4d267ae079a8a1cbc6",
    721: "3133f0dbcb30675bf6e0d4c8c30e71c0af4130661f9715fc7ff14b3103e2b63f",
    727: "97939eb41bcf451329498ab82397c8bbe24c36389870a72bf71d10024e4fd289",
    728: "3f53a6159781437269659408a28014030212d25cd3540e901a1f295c5ebc96b4",
    734: "3fe7e55425ce2354e070baa58d989ee7d5a54b4665234a254abb5216a757563c",
    741: "fdcecdaa136cf3052b2fa29ef90199ed10b890f7d6d2003871c0ec1369523b63",
    742: "b7ab9b11167bf6827a70534c7211f52637eebba504a64072ee4a28b8429224c7",
    748: "c83540a75f9988be44904497caa536ef190b77378c8bcba8c76b0256f27637f6",
    749: "d072aafc94b2620bf36f73874210f383d6a55020d7d2da50a6b2019525a18b85",
    755: "394ef7eaf79c0036e03fe3ca7045f36d5b81a8717dd102efe93c55e89f636d9d",
    762: "3d0f18ba6a79797e7ea4fc8aaae7ac5bf2df3bf16dd02592a201d8f97a3ccb21",
}


@dataclass(frozen=True)
class Offer:
    start: date
    end: date
    terms: bytes


def require(condition):
    if not condition:
        raise ValueError("unexpected promotion archive or inconsistent report")


def restore(reader):
    # OpenIsraeliSupermarkets masks consecutive repeats, column by column.
    # XML placeholders are literal values. Never propagate across CSV files.
    state = {}
    for row in reader:
        require(None not in row and None not in row.values())
        state.update((k, v) for k, v in row.items() if v != "")
        require(state.keys() == row.keys())
        yield state.copy()


def read_file(path, checksum):
    days = defaultdict(dict)
    with path.open("rb") as source:
        require(hashlib.file_digest(source, "sha256").hexdigest() == checksum)
    with path.open("r", encoding="utf-8", newline="") as source:
        for row in restore(csv.DictReader(source)):
            file = row.pop("file_name").split("-")
            require(
                file[0] == "PromoFull" + row["chainid"] and file[2] == row["storeid"]
            )
            day = date.fromisoformat(file[3])
            require(date.fromisoformat(row.pop("promotionupdatetime")[:10]) == day)
            key = row["storeid"], row["promotionid"]
            require(all(x.isdecimal() for x in key) and key not in days[day])
            require(re.search(r'"itemcode": "[0-9]+"', row["groups"]))
            require(row["promotionstarthour"] == row["promotionendhour"] == "''")
            start, end = row["promotionstartdatetime"], row.pop("promotionenddatetime")
            require(start[10:] == end[10:] == "T00:00:00.000")
            # Require exact strings for every other field including the full item
            # groups (prices, quantities, discounts), description, and restrictions.
            terms = hashlib.sha256(json.dumps(row, sort_keys=True).encode()).digest()
            days[day][key] = Offer(
                date.fromisoformat(start[:10]), date.fromisoformat(end[:10]), terms
            )
    return days


def enough(end, observed, lead, inclusive=False):
    # Whole local calendar days after the observation day.
    return (end - observed).days + int(inclusive) > lead


def reason(previous, latest):
    if latest is None:
        return "missing"
    if latest.end <= latest.start:
        return "invalid_dates"
    if latest.start != previous.start:
        return "different_start"
    if latest.terms != previous.terms:
        return "different_terms"
    if latest.end < previous.end:
        return "shorter"
    return "longer" if latest.end > previous.end else "same"


def published_delta(previous, latest, total):
    """Count full-snapshot work and emit public keys only, without watch inputs."""
    removed = previous.keys() - latest.keys()
    added = latest.keys() - previous.keys()
    changed = {k for k in previous.keys() & latest.keys() if previous[k] != latest[k]}
    total.update(
        previous_rows=len(previous),
        latest_rows=len(latest),
        removed=len(removed),
        added=len(added),
        changed=len(changed),
    )
    return removed | added | changed


def compare(days, intervals):
    counts = {"before": Counter(), "on_or_after": Counter()}
    review = {str(d): Counter() for d in HORIZONS}
    distinct = defaultdict(set)
    policy = {
        f"{lead}d_{mode}": Counter()
        for lead in LEADS
        for mode in ("exclude", "include")
    }
    next_day = {"gained": Counter(), "lost": Counter()}
    pairs = {}
    moves = Counter()
    deltas = {
        name: Counter(checks=0, missed_lost=0, missed_gained=0)
        for name in ("from_watch_snapshot", "last_step_only")
    }
    for left, right in intervals:
        require(left < right)
        last_step = max(d for d in days if d < right)
        updates = {
            name: published_delta(days[base], days[right], deltas[name])
            for name, base in (
                ("from_watch_snapshot", left),
                ("last_step_only", last_step),
            )
        }
        current = Counter()
        pairs[f"{left}/{right}"] = current
        later = days.get(right + timedelta(days=1))
        for key, old in days[left].items():
            if not old.start <= left < old.end:
                continue
            updated = days[right].get(key)
            change = reason(old, updated)
            when = "before" if right < old.end else "on_or_after"
            counts[when][change] += 1
            if when == "before":
                for name, keys in updates.items():
                    if key in keys:
                        deltas[name]["checks"] += 1
            # Count checks on every initially active row before any exclusions.
            # This policy uses only the cached date, never the updated one.
            due = [review[str(h)] for h in HORIZONS if 0 < (old.end - right).days <= h]
            for selected in due:
                selected["checks"] += 1
            if when != "before" or change not in ("shorter", "longer", "same"):
                continue
            for selected in due:
                selected["linked"] += 1
            current[change] += 1
            campaign = (key[1], old.start)
            distinct["paired"].add(campaign)
            distinct[change].add(campaign)
            if change != "same":
                moves[f"{old.end}/{updated.end}"] += 1
            for lead in LEADS:
                for inclusive in (False, True):
                    stale = enough(old.end, right, lead, inclusive)
                    fresh = enough(updated.end, right, lead, inclusive)
                    decision = (
                        ("both" if fresh else "lost")
                        if stale
                        else ("gained" if fresh else "neither")
                    )
                    mode = "include" if inclusive else "exclude"
                    policy[f"{lead}d_{mode}"][decision] += 1
                    if lead != 7 or inclusive or fresh == stale:
                        continue
                    distinct[decision].add(campaign)
                    current[decision] += 1
                    for name, keys in updates.items():
                        if key not in keys:
                            deltas[name][f"missed_{decision}"] += 1
                    for selected in due:
                        selected[decision] += 1
                    if later is None:
                        outcome = "no_file"
                    else:
                        # Test the original decision with a later published end,
                        # keeping the initial decision date and threshold fixed.
                        after = later.get(key)
                        link = reason(updated, after)
                        if link not in ("shorter", "longer", "same"):
                            outcome = "unlinked"
                        elif enough(after.end, right, lead) == fresh:
                            outcome = "fresh_supported"
                        else:
                            outcome = "stale_supported"
                    next_day[decision][outcome] += 1
    return {
        "by_old_end": counts,
        "distinct_promotion_id_and_start": {k: len(v) for k, v in distinct.items()},
        "before_by_interval": pairs,
        "before_end_moves": moves,
        "before_whole_days": policy,
        "before_7d_exclude_old_end_horizon": review,
        "before_7d_exclude_public_delta": deltas,
        "before_7d_exclude_next_day": next_day,
    }


def load_snapshots(folder):
    """Return validated daily maps and the dates in each pinned archive."""
    days = {}
    versions = {}
    stores = None
    for version, checksum in SHA.items():
        snapshots = read_file(folder / f"{version}.csv", checksum)
        versions[version] = sorted(snapshots)
        for day, rows in snapshots.items():
            branches = {key[0] for key in rows}
            if stores is None:
                stores = branches
            require(stores == branches and len(stores) == 14)
            require(day not in days or days[day] == rows)
            days[day] = rows
    return days, versions


def panels(versions):
    main = sorted({d for v in BASE for d in versions[v]})
    offset = [(max(versions[a]), max(versions[b])) for a, b in CHECK]
    require(set(main).isdisjoint(d for pair in offset for d in pair))
    return {"main": list(pairwise(main)), "offset": offset}


def build(folder):
    days, versions = load_snapshots(folder)
    return {
        "source": SOURCE,
        "versions": {
            str(v): {"sha256": SHA[v], "days": list(map(str, ds))}
            for v, ds in versions.items()
        },
        "stores": len({k[0] for k in next(iter(days.values()))}),
        "rows_by_day": {str(d): len(rows) for d, rows in days.items()},
        **{
            name: compare(days, intervals)
            for name, intervals in panels(versions).items()
        },
    }


def validate(report):
    require(report["source"] == SOURCE and report["stores"] == 14)
    versions = report["versions"]
    require(set(versions) == set(map(str, SHA)))
    require(all(versions[str(v)]["sha256"] == h for v, h in SHA.items()))
    require(
        set(report["rows_by_day"]) == {d for x in versions.values() for d in x["days"]}
    )
    dates = {int(v): info["days"] for v, info in versions.items()}
    for label, intervals in panels(dates).items():
        data = report[label]
        before = Counter(data["by_old_end"]["before"])
        paired = sum(before[k] for k in ("same", "shorter", "longer"))
        pairs = data["before_by_interval"]
        require(set(pairs) == {f"{a}/{b}" for a, b in intervals})
        require(sum(data["before_end_moves"].values()) == paired - before["same"])
        deltas = data["before_7d_exclude_public_delta"]
        rows = report["rows_by_day"]
        for name in ("from_watch_snapshot", "last_step_only"):
            stat = Counter(deltas[name])
            if name == "from_watch_snapshot":
                require(stat["checks"] == sum(before.values()) - before["same"])
                require(stat["missed_gained"] == stat["missed_lost"] == 0)
            ends = [key.split("/") for key in pairs]
            require(stat["latest_rows"] == sum(rows[b] for a, b in ends))
            require(
                stat["previous_rows"]
                == sum(
                    rows[
                        a
                        if name == "from_watch_snapshot"
                        else max(d for d in rows if d < b)
                    ]
                    for a, b in ends
                )
            )
            require(
                stat["previous_rows"] + stat["added"]
                == stat["latest_rows"] + stat["removed"]
            )
            require(
                0
                <= stat["checks"]
                <= min(
                    sum(before.values()),
                    stat["added"] + stat["removed"] + stat["changed"],
                )
            )
            for event in ("lost", "gained"):
                require(
                    0
                    <= stat[f"missed_{event}"]
                    <= data["before_whole_days"]["7d_exclude"].get(event, 0)
                )
        previous = Counter()
        for horizon in HORIZONS:
            reviewed = Counter(data["before_7d_exclude_old_end_horizon"][str(horizon)])
            require(reviewed >= previous and reviewed["checks"] <= sum(before.values()))
            require(reviewed["linked"] <= min(reviewed["checks"], paired))
            require(reviewed["gained"] + reviewed["lost"] <= reviewed["linked"])
            require(
                reviewed["gained"]
                == data["before_whole_days"]["7d_exclude"].get("gained", 0)
            )
            require(
                reviewed["lost"]
                <= data["before_whole_days"]["7d_exclude"].get("lost", 0)
            )
            previous = reviewed
        for field in ("same", "shorter", "longer", "lost", "gained"):
            total = sum(x.get(field, 0) for x in pairs.values())
            if field in ("lost", "gained"):
                require(total == data["before_whole_days"]["7d_exclude"].get(field, 0))
                require(
                    total == sum(data["before_7d_exclude_next_day"][field].values())
                )
            else:
                require(total == before[field])
            require(0 <= data["distinct_promotion_id_and_start"].get(field, 0) <= total)
        for mode in ("exclude", "include"):
            prev = paired, paired
            for lead in LEADS:
                p = Counter(data["before_whole_days"][f"{lead}d_{mode}"])
                require(sum(p.values()) == paired and all(x >= 0 for x in p.values()))
                require(
                    p["lost"] <= before["shorter"] and p["gained"] <= before["longer"]
                )
                eligible = p["both"] + p["lost"], p["both"] + p["gained"]
                require(all(a <= b for a, b in zip(eligible, prev)))
                prev = eligible


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, nargs="?")
    args = parser.parse_args()
    report = build(args.folder) if args.folder else json.loads(OUT.read_bytes())
    validate(report)
    if args.folder:
        OUT.write_text(
            json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
    for name in ("main", "offset"):
        print(name, dict(report[name]["before_whole_days"]["7d_exclude"]))


if __name__ == "__main__":
    main()
