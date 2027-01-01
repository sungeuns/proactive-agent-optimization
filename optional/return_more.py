"""Post-hoc return-history sensitivity. No middle observation is imputed."""

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path

from . import change_history as c
from . import return_history as h

OUT = h.OUT.with_name("return-more.json")
PAIR = ("citymarketkiryatgat", "kingstore", "meshnatyosef2")
LARGE = "citymarketshops"
VERSIONS = (689, 695, 696)


def two(first, final):
    c.require(first.day < final.day)
    branches = {k[:2] for k in first.offers} & {k[:2] for k in final.offers}
    c.require(branches)
    blocked = first.blocked | final.blocked
    old, new = [
        {k: v for k, v in snap.offers.items() if k[:2] in branches and k not in blocked}
        for snap in (first, final)
    ]
    stat = Counter(full_scan_rows=first.rows + final.rows, checks=0)
    delta = c.published_delta(old, new, stat)
    outcome = Counter()
    moves = Counter()
    modes = {
        (n, inc): Counter(gained=0, lost=0) for n in c.LEADS for inc in (False, True)
    }
    campaigns = set()
    changed = set()
    for k, a in old.items():
        if not a.start <= first.day < final.day < a.end:
            continue
        stat["checks"] += k in delta
        z = new.get(k)
        label = c.reason(a, z)
        outcome[label] += 1
        if label not in ("longer", "shorter", "same"):
            continue
        group = k[0], k[2], a.start
        campaigns.add(group)
        if label == "same":
            continue
        changed.add(group)
        moves[f"{a.end}/{z.end}"] += 1
        for (n, inc), counts in modes.items():
            before = c.enough(a.end, final.day, n, inc)
            after = c.enough(z.end, final.day, n, inc)
            if before != after:
                counts["gained" if after else "lost"] += 1
    return {
        "common_branches": len(branches),
        "blocked_keys_union": len(blocked),
        "all_watches": sum(outcome.values()),
        "result": outcome,
        "linked": sum(outcome[k] for k in ("same", "longer", "shorter")),
        "campaigns": len(campaigns),
        "changed_campaigns": len(changed),
        "end_moves": moves,
        "from_watch": stat,
        "whole_days": {
            f"{n}d_{'include' if inc else 'exclude'}": v
            for (n, inc), v in modes.items()
        },
    }


def sample(folder, seller, versions):
    days = []
    sources = []
    for v in versions:
        name = f"{seller}-{v}.csv"
        path = folder / name
        with path.open("rb") as stream:
            sha = hashlib.file_digest(stream, "sha256").hexdigest()
        c.require(sha == CHECKSUMS[name])
        day, meta = h.latest(path)
        sources.append(
            {**meta, "file": name, "sha256": sha, "bytes": path.stat().st_size}
        )
        days.append(day)
    return days, sources


CHECKSUMS = {
    **{f"{s}-{v}.csv": h.SHA[f"{s}-{v}.csv"] for s in PAIR for v in VERSIONS[:2]},
    "citymarketshops-689.csv": "3357f174034ab8410d2659f30ff40cacd593664686e809f97f60c19a3fabb090",
    "citymarketshops-695.csv": "e0bb344a98bdbb0426fa9f5dc69c9f7e4b5494d327c43dd1e357bb9d4fe7ac13",
    "citymarketshops-696.csv": "0e4d8106bca1715761780726fbe1392dbe03de193a30edc6ca85b224782031dd",
}


def build(folder):
    cases = {}
    for seller in PAIR:
        days, sources = sample(folder, seller, VERSIONS[:2])
        cases[seller] = {"samples": sources, **two(*days)}
    days, sources = sample(folder, LARGE, VERSIONS)
    return {
        "source": c.SOURCE,
        "two": cases,
        "three": {LARGE: {"samples": sources, **h.score(*days)}},
    }


def validate(report):
    c.require(
        report["source"] == c.SOURCE
        and set(report["two"]) == set(PAIR)
        and set(report["three"]) == {LARGE}
    )
    for name, stats in {**report["two"], **report["three"]}.items():
        samples = stats["samples"]
        versions = VERSIONS if name == LARGE else VERSIONS[:2]
        for meta, v in zip(samples, versions, strict=True):
            c.require(meta["file"] == f"{name}-{v}.csv")
            c.require(CHECKSUMS[meta["file"]] == meta["sha256"])
            c.require(0 < meta["bytes"] <= 128_000_000)
            c.require(meta["archive_rows"] >= meta["latest_day_rows"] > 0)
            c.require(meta["branches"] >= stats["common_branches"] > 0)
        if name == LARGE:
            h.validate_score(stats, samples)
            continue
        a, z = samples
        c.require(a["day"] < z["day"] and "last_step" not in stats)
        counts = Counter(stats["result"])
        d = stats["from_watch"]
        c.require(sum(counts.values()) == stats["all_watches"])
        c.require(
            stats["linked"] == counts["same"] + counts["shorter"] + counts["longer"]
        )
        c.require(
            sum(stats["end_moves"].values()) == counts["shorter"] + counts["longer"]
        )
        c.require(
            0 <= stats["changed_campaigns"] <= stats["campaigns"] <= stats["linked"]
        )
        c.require(d["checks"] == stats["all_watches"] - counts["same"])
        c.require(d["full_scan_rows"] == a["latest_day_rows"] + z["latest_day_rows"])
        c.require(d["previous_rows"] + d["added"] == d["latest_rows"] + d["removed"])
        for n in c.LEADS:
            for mode in ("include", "exclude"):
                v = stats["whole_days"][f"{n}d_{mode}"]
                c.require(set(v) == {"gained", "lost"})
                c.require(
                    0 <= v["gained"] <= counts["longer"]
                    and 0 <= v["lost"] <= counts["shorter"]
                )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, nargs="?")
    folder = parser.parse_args().folder
    report = build(folder) if folder else json.loads(OUT.read_bytes())
    validate(report)
    if folder:
        OUT.write_text(
            json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf8"
        )
    for group in ("two", "three"):
        for seller, row in report[group].items():
            print(group, seller, row["linked"], dict(row["whole_days"]["7d_exclude"]))


if __name__ == "__main__":
    main()
