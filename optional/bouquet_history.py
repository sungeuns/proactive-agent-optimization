"""Five-release holdout for ignored openings and deadline revisions. Offline by default."""

import argparse
import csv
import hashlib
import io
import json
import re
import subprocess
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from itertools import pairwise
from pathlib import Path
from typing import NamedTuple

from . import evening_history as prior

OUT = prior.OUT.with_name("bouquet-history.json")
PLAN = OUT.parents[1] / "research/bouquet-history-plan.ko.md"
FROZEN = "a187eb0b14c6a39afcace9c1a2cc00bcb247aa10c4f0832fb1b0ddb831d2a81c"
SELLERS = {
    "wolt": "wolt",
    "shefabarcartashem": "shefa_barcart_ashem",
    "hetcohennewsource": "het_cohen_new_source",
    "shukahir": "shuk_ahir",
    "zolvebegadol": "zol_vebegadol",
    "superyuda": "super_yuda",
}
PANELS = {"main": (741, 748, 749, 755, 762), "dense": (748, 749, 751, 753, 755)}
VERSIONS = sorted(set().union(*PANELS.values()))
STATES = ("active", "expired", "terms", "start", "blocked", "absent", "no_branch")
METHODS = ("initial", "first", "both", "second_only", "lag1")
GROUPS = (
    "new",
    "recover",
    "B",
    "D",
    "known",
    "moved",
    "unknown_moved",
    "saved",
    "lost",
)


def check(x):
    if not x:
        raise ValueError("invalid Bouquet sample or aggregate")


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


class Sale(NamedTuple):
    start: datetime
    end: datetime
    terms: str
    item_set: str = ""

    @property
    def limit(self):
        """First ineligible local evening."""
        return self.end.date() + timedelta(days=self.end.time() > time(19))


@dataclass
class Snapshot:
    day: date
    offers: dict = field(default_factory=dict)
    blocked: set = field(default_factory=set)
    reasons: Counter = field(default_factory=Counter)

    def add(self, row, branch):
        k = row["chainid"], row["storeid"], row["promotionid"]
        if k[:2] != branch or not all(x.isdecimal() for x in k) or not k[0].strip("0"):
            self.reasons["identity"] += 1
            return
        try:
            items = (
                [row["itemcode"]]
                if row.get("itemcode", "").isdecimal()
                else re.findall(r'"itemcode": "([0-9]+)"', row.get("groups", ""))
            )
            check(items)
            start = stamp(row, "start")
            end = stamp(row, "end")
            check(start < end)
            for field in ("promotionupdatetime", "promotionupdatedate"):
                row.pop(field, None)
            sale = Sale(
                start,
                end,
                digest(json.dumps(row, sort_keys=True).encode()),
                digest(",".join(sorted(set(items))).encode()),
            )
        except ValueError:
            self.blocked.add(k)
            self.reasons["invalid"] += 1
            return
        if k in self.offers:
            if self.offers[k] == sale:
                self.reasons["duplicate"] += 1
            else:
                self.blocked.add(k)
                self.reasons["conflict"] += 1
        else:
            self.offers[k] = sale

    def branches(self):
        return {k[:2] for k in self.offers.keys() - self.blocked}


def stamp(row, edge):
    key = "promotion" + edge
    clock = row.pop(key + "hour", "''")
    if key + "datetime" in row:
        dt = datetime.fromisoformat(row.pop(key + "datetime"))
        check(clock == "''" or time.fromisoformat(clock) == dt.time())
    else:
        dt = datetime.combine(
            date.fromisoformat(row.pop(key + "date")),
            time() if clock == "''" else time.fromisoformat(clock),
        )
    check(dt.tzinfo is None and 2000 <= dt.year < 2100)
    return dt


def parse(raw):
    latest = None
    days = Counter()
    with io.StringIO(raw.decode("utf-8-sig"), newline="") as source:
        for row in prior.src.c.restore(csv.DictReader(source)):
            name = row.pop("file_name")
            match = prior.src.h.PATTERN.fullmatch(name)
            if not match:
                raise ValueError("filename " + re.sub(r"\d", "#", name[:60]))
            day = date.fromisoformat(match[3])
            days[day.isoformat()] += 1
            if latest is None or latest.day < day:
                latest = Snapshot(day)
            if day == latest.day:
                latest.add(row, match.group(1, 2))
    check(latest is not None)
    return latest, {
        "sha256": digest(raw),
        "bytes": len(raw),
        "dates": days,
        "excluded_or_repeat": latest.reasons,
        "valid": len(latest.offers.keys() - latest.blocked),
        "blocked": len(latest.blocked),
    }


def fetch(seller, version):
    check(seller in SELLERS and version in VERSIONS)
    url = (
        prior.URL
        + seller
        + "%2Fpromo_full_file_"
        + SELLERS[seller]
        + ".csv?datasetVersionNumber="
        + str(version)
    )
    return subprocess.check_output(
        [
            "curl",
            "--disable",
            "--fail",
            "--silent",
            "--show-error",
            "--location",
            "--proto",
            "=https",
            "--compressed",
            "--max-filesize",
            "128000000",
            "--retry",
            "2",
            "--max-time",
            "45",
            url,
        ],
        timeout=145,
    )


def status(x, k, s, branches):
    if k in s.blocked:
        return "blocked"
    if k not in s.offers:
        return "absent" if k[:2] in branches else "no_branch"
    y = s.offers[k]
    if y.start != x.start:
        return "start"
    if y.terms != x.terms:
        return "terms"
    return "active" if s.day < y.limit else "expired"


def collect(snaps):
    p, a, _, _, _ = snaps
    check(all(x.day < y.day for x, y in pairwise(snaps)))
    branches = [s.branches() for s in snaps]
    counts = Counter(
        dict.fromkeys(
            (
                "valid",
                "inactive",
                "no_prior_branch",
                "old",
                "ambiguous_prior",
                "announced",
                "new",
            ),
            0,
        )
    )
    records = Counter()
    campaigns = defaultdict(Counter)
    changed_items = Counter(dict.fromkeys(("B", "D", "C"), 0))
    days = [(s.day - a.day).days for s in snaps]
    pref = prior.targets(a.day)[prior.PRIMARY]
    for k, x in a.offers.items():
        if k in a.blocked:
            continue
        counts["valid"] += 1
        if not x.start <= datetime.combine(a.day, time(19)) < x.end:
            counts["inactive"] += 1
        elif k[:2] not in branches[0]:
            counts["no_prior_branch"] += 1
        elif x.start.date() <= p.day:
            counts["old"] += 1
        elif k in p.blocked:
            counts["ambiguous_prior"] += 1
        elif k in p.offers and p.offers[k].start.date() == x.start.date():
            counts["announced"] += 1
        else:
            counts["new"] += 1
            vector = [(x.limit - a.day).days]
            for i, s in enumerate(snaps[2:], 2):
                reason = status(x, k, s, branches[i])
                if reason in ("active", "expired"):
                    vector.append((s.offers[k].limit - a.day).days)
                else:
                    vector.append(reason)
                    if reason == "terms" and x.item_set != s.offers[k].item_set:
                        changed_items[("B", "D", "C")[i - 2]] += 1
            records[tuple(vector)] += 1
            group = campaigns[k[0], k[2], x.start.date()]
            group["new"] += 1
            _, left, right, assess = unpack(vector, days)
            group["recover"] += left or right
            group["B"] += left
            group["D"] += right
            if assess:
                checks = decisions(vector, days, pref)
                if type(vector[3]) is not int:
                    group["unknown_moved"] += checks["first"] != checks["both"]
                    continue
                group["known"] += 1
                group["moved"] += checks["first"] != checks["both"]
                group["saved"] += checks["both"] < vector[3] <= checks["first"]
                group["lost"] += checks["first"] < vector[3] <= checks["both"]
    groups = {}
    for key in GROUPS:
        groups[key] = {
            "any": sum(g[key] > 0 for g in campaigns.values()),
            "all": sum(g[key] == g["new"] for g in campaigns.values()),
            "largest": max((g[key] for g in campaigns.values()), default=0),
        }
    return {
        "dates": [s.day.isoformat() for s in snaps],
        "selection": counts,
        "campaigns": groups,
        "changed_items_with_other_terms": changed_items,
        "vectors": sorted([list(v) + [n] for v, n in records.items()], key=str),
    }


def unpack(vector, days):
    a, b, d, _ = vector
    is_b = type(b) is int and b > days[2]
    is_d = type(d) is int and d > days[3]
    return a, is_b, is_d, is_b and is_d and a > days[2] and b > days[3]


def decisions(vector, days, pref):
    a, b, d, _ = vector
    first = min(a - 1, pref)

    def move(current, end, when):
        desired = min(pref, end - 1)
        return desired if when <= min(current, desired) else current

    after = move(first, b, days[2])
    return {
        "initial": first,
        "first": after,
        "both": move(after, d, days[3]),
        "second_only": move(first, d, days[3]),
        "lag1": move(move(first, b, days[2] + 1), d, days[3] + 1),
    }


def replay(panel):
    dates = list(map(date.fromisoformat, panel["dates"]))
    check(len(dates) == 5 and dates == sorted(set(dates)))
    days = [(d - dates[1]).days for d in dates]
    pref = prior.targets(dates[1])[prior.PRIMARY]
    stages = {key: Counter(dict.fromkeys(STATES, 0)) for key in ("B", "D", "C")}
    flags = Counter(
        dict.fromkeys(
            (
                "new",
                "recover",
                "only_D",
                "only_B",
                "both",
                "by_preference",
                "by_original",
                "D_only_after_absent_B",
                "D_only_after_other_terms",
                "initial_expired_B",
                "initial_expired_D",
                "B_changed",
                "D_changed",
                "held",
                "unknown",
                "known",
                "unknown_moved",
                "unknown_advanced",
                "unknown_deferred",
                "unknown_moved_lag1",
                "first_changed",
                "second_changed",
                "moved",
                "saved",
                "lost",
                "early_added",
                "early_removed",
                "validation_late",
            ),
            0,
        )
    )
    methods = {
        key: Counter(dict.fromkeys((*prior.OUTCOMES, "exact"), 0)) for key in METHODS
    }
    seen = set()
    for a, b, d, c, n in panel["vectors"]:
        check(type(n) is int and n > 0 and type(a) is int and a > 0)
        check((a, b, d, c) not in seen)
        seen.add((a, b, d, c))
        for key, value, day in zip(stages, (b, d, c), days[2:]):
            state = (
                ("active" if value > day else "expired")
                if type(value) is int
                else value
            )
            check(state in STATES and (type(value) is int or state in STATES[2:]))
            stages[key][state] += n
        _, left, right, usable = unpack((a, b, d, c), days)
        flags["new"] += n
        flags["recover"] += n * (left or right)
        flags["only_D"] += n * (right and not left)
        flags["only_B"] += n * (left and not right)
        flags["both"] += n * (left and right)
        flags["D_only_after_absent_B"] += n * (right and b in ("absent", "no_branch"))
        flags["D_only_after_other_terms"] += n * (right and b == "terms")
        flags["initial_expired_B"] += n * (a <= days[2])
        flags["initial_expired_D"] += n * (a <= days[3])
        flags["B_changed"] += n * (left and b != a)
        flags["D_changed"] += n * (right and d != a)
        for name, limit in (("by_preference", pref), ("by_original", min(a - 1, pref))):
            flags[name] += n * (
                (left and days[2] <= limit) or (right and days[3] <= limit)
            )
        if not usable:
            continue
        flags["held"] += n
        checks = decisions((a, b, d, c), days, pref)
        old, new = checks["first"], checks["both"]
        if type(c) is not int:
            flags["unknown"] += n
            flags["unknown_moved"] += n * (old != new)
            flags["unknown_advanced"] += n * (new < old)
            flags["unknown_deferred"] += n * (new > old)
            flags["unknown_moved_lag1"] += n * (old != checks["lag1"])
            continue
        flags["known"] += n
        flags["validation_late"] += n * (days[4] > pref)
        flags["first_changed"] += n * (a != b)
        flags["second_changed"] += n * (b != d)
        flags["moved"] += n * (old != new)
        flags["saved"] += n * (new < c <= old)
        flags["lost"] += n * (old < c <= new)
        for name, due in checks.items():
            methods[name][prior.verdict(due, pref, c)] += n
            methods[name]["exact"] += n * (due == min(c - 1, pref))
        flags["early_added"] += n * (new < pref == old and pref < c)
        flags["early_removed"] += n * (old < pref == new and pref < c)
    return {"stages": stages, "counts": flags, "methods": methods}


def compute(folder):
    def load(pair):
        seller, version = pair
        raw = (
            fetch(seller, version)
            if folder is None
            else (folder / f"{seller}-{version}.csv").read_bytes()
        )
        try:
            return parse(raw)
        except (ValueError, KeyError) as exc:
            print(seller, version, type(exc).__name__, str(exc)[:80], flush=True)
            raise

    original_limit = csv.field_size_limit(32_000_000)
    report = {"plan": digest(PLAN.read_bytes()), "sellers": {}}
    try:
        with ThreadPoolExecutor(max_workers=3) as pool:
            for name in SELLERS:
                data = dict(
                    zip(VERSIONS, pool.map(load, [(name, v) for v in VERSIONS]))
                )
                item = {"source": {str(v): audit for v, (_, audit) in data.items()}}
                for group, indexes in PANELS.items():
                    snaps = [data[v][0] for v in indexes]
                    if not all(s.offers and s.branches() for s in snaps):
                        item[group] = {"excluded": "no_valid_branches"}
                    elif len({s.day for s in snaps}) != len(snaps):
                        item[group] = {"excluded": "same_dates"}
                    else:
                        panel = collect(snaps)
                        item[group] = panel | {"summary": replay(panel)}
                report["sellers"][name] = item
                print(
                    name,
                    [
                        item[g]
                        .get("summary", {})
                        .get("counts", {})
                        .get("new", "excluded")
                        for g in PANELS
                    ],
                    flush=True,
                )
    finally:
        csv.field_size_limit(original_limit)
    return report


def verify(report):
    check(
        set(report) == {"plan", "sellers"}
        and report["plan"] == digest(PLAN.read_bytes())
    )
    check(report["sellers"].keys() == SELLERS.keys())
    totals = {
        g: {
            "counts": Counter(),
            "methods": {m: Counter() for m in METHODS},
            "campaigns": Counter(),
            "stages": {s: Counter() for s in ("B", "D", "C")},
            "changed_items_with_other_terms": Counter(),
        }
        for g in PANELS
    }
    for seller in report["sellers"].values():
        check(seller.keys() == {"source", *PANELS})
        source = seller["source"]
        check(source.keys() == {str(v) for v in VERSIONS})
        for file in source.values():
            check(
                set(file)
                == {
                    "sha256",
                    "bytes",
                    "dates",
                    "excluded_or_repeat",
                    "valid",
                    "blocked",
                }
            )
            check(
                re.fullmatch("[0-9a-f]{64}", file["sha256"])
                and 0 < file["bytes"] <= 128_000_000
            )
            for day, n in file["dates"].items():
                check(
                    date.fromisoformat(day).isoformat() == day
                    and type(n) is int
                    and n > 0
                )
            check(
                set(file["excluded_or_repeat"])
                <= {"identity", "invalid", "duplicate", "conflict"}
            )
            check(0 <= file["valid"] <= file["dates"][max(file["dates"])])
            check(0 <= file["blocked"] <= sum(file["excluded_or_repeat"].values()))
        for g, versions in PANELS.items():
            p = seller[g]
            files = [source[str(v)] for v in versions]
            days = [max(f["dates"]) for f in files]
            if not all(f["valid"] for f in files):
                check(p == {"excluded": "no_valid_branches"})
                continue
            if len(set(days)) != len(days):
                check(p == {"excluded": "same_dates"})
                continue
            check(
                set(p)
                == {
                    "dates",
                    "summary",
                    "selection",
                    "campaigns",
                    "vectors",
                    "changed_items_with_other_terms",
                }
                and p["dates"] == days
            )
            x = p["selection"]
            check(all(type(v) is int and v >= 0 for v in x.values()))
            check(
                set(x)
                == {
                    "valid",
                    "inactive",
                    "no_prior_branch",
                    "old",
                    "ambiguous_prior",
                    "announced",
                    "new",
                }
            )
            check(x["valid"] == files[1]["valid"] and sum(x.values()) == 2 * x["valid"])
            s = replay(p)
            check(s == p["summary"])
            n, m = s["counts"], s["methods"]
            check(
                n["new"] == x["new"]
                and n["recover"] == n["only_D"] + n["only_B"] + n["both"]
            )
            check(n["held"] == n["known"] + n["unknown"] <= n["both"])
            check(n["saved"] - n["lost"] == m["first"]["miss"] - m["both"]["miss"])
            check(
                n["early_added"] - n["early_removed"]
                == m["both"]["unneeded_early"] - m["first"]["unneeded_early"]
            )
            check(set(p["campaigns"]) == set(GROUPS))
            check(
                n["unknown_moved"]
                == n["unknown_advanced"] + n["unknown_deferred"]
                <= n["unknown"]
            )
            total = totals[g]
            check(p["changed_items_with_other_terms"].keys() == s["stages"].keys())
            for stage, value in p["changed_items_with_other_terms"].items():
                check(0 <= value <= s["stages"][stage]["terms"])
                total["changed_items_with_other_terms"][stage] += value
            for k, z in p["campaigns"].items():
                count = s["stages"][k]["active"] if k in ("B", "D") else n[k]
                check(set(z) == {"any", "all", "largest"})
                check(
                    0
                    <= z["all"]
                    <= z["any"]
                    <= min(p["campaigns"]["new"]["any"], count)
                )
                check(0 <= z["largest"] <= count <= z["largest"] * z["any"])
                total["campaigns"][k + "_any"] += z["any"]
                total["campaigns"][k + "_all"] += z["all"]
            total["counts"].update(n)
            for mode, scores in m.items():
                check(sum(scores[k] for k in prior.OUTCOMES) == n["known"])
                total["methods"][mode].update(scores)
            for stage, count in s["stages"].items():
                check(sum(count.values()) == n["new"])
                total["stages"][stage].update(count)
    return totals


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    origin = parser.add_mutually_exclusive_group()
    origin.add_argument(
        "--fetch", action="store_true", help="compare 42 public files in memory"
    )
    origin.add_argument(
        "--folder", type=Path, help="compare local seller-version.csv files"
    )
    args = parser.parse_args()
    raw = OUT.read_bytes()
    check(digest(raw) == FROZEN)
    report = json.loads(raw)
    totals = verify(report)
    if args.fetch or args.folder:
        check(compute(args.folder) == report)
    print(json.dumps(totals, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
