"""Counterfactual public page budget under deterministic and uniform phase checks."""

from collections import Counter
from hashlib import sha256

from . import catch_renew_watchlist_history_change as change
from .catch_renew_watchlist_history import DAY, WEEK, need, prior, source

PLAN = change.PLAN.with_name("catch-renew-watchlist-history-budget-plan.ko.md")
PLAN_PIN = "bc87bcf2b719c6fa4baaddeba1064dc43777032b818cc1369357883d2b20586e"
OUT = change.OUT.with_name("catch-renew-watchlist-history-budget.json")
PIN = "af61af24ec8a8e800dd6898ca3a9a1e556410bc46d9caaf3d09a3e27abdaa631"
PAGES = (1, 2, 3, 4, 5, 10, 15, 20, 30, 60)


def evaluate(name, rows, end):
    cohort = source.cohort(name)
    tags = sorted({cohort(d * DAY) for d in range(7, end // DAY)})
    groups = {tag: {} for tag in tags}
    for pages in (*PAGES, "all"):
        losses = change.loss_times(rows, "all" if pages == "all" else pages * 100)
        for tag in tags:
            groups[tag][str(pages)] = {str(lag): Counter() for lag in change.LAGS}
        for i, row in enumerate(rows):
            if row.start < WEEK:
                continue
            grid = groups[cohort(row.start)][str(pages)]
            lasts = min(row.end, losses.get(i, end)) - row.start - 1
            for lag in change.LAGS:
                if row.start + lag < end:
                    bucket = grid[str(lag)]
                    if lasts >= lag:
                        bucket["changes"] += 1
                        bucket["events"] += row.hits
                    bucket["eventSeconds"] += row.hits * max(0, min(lag, lasts))
    return groups


def verify(table, previous):
    need(set(table) == set(map(str, (*PAGES, "all"))))
    smaller = None
    for cap in map(str, (*PAGES, "all")):
        grid = table[cap]
        need(set(grid) == set(map(str, change.LAGS)))
        prior_lag = None
        for j in change.LAGS:
            k = str(j)
            entry = Counter(grid[k])
            need(entry.keys() <= {"changes", "events", "eventSeconds"})
            need(all(type(v) is int and v >= 0 for v in entry.values()))
            if cap in ("1", "all"):
                old = previous["100" if cap == "1" else cap][k]
                for unit in ("changes", "events"):
                    need(entry[unit] == old[unit].get("held", 0))
            available = previous["all"][k]["events"]
            maximum = sum(available.get(f, 0) for f in ("held", "changed"))
            need(j * entry["events"] <= entry["eventSeconds"] <= j * maximum)
            if prior_lag is not None:
                need(prior_lag["events"] >= entry["events"])
                need(prior_lag["changes"] >= entry["changes"])
            if smaller is not None:
                need(Counter(smaller[k]) <= entry)
            prior_lag = entry
        smaller = grid


def check(rotation):
    need(sha256(PLAN.read_bytes()).hexdigest() == PLAN_PIN)
    doc = prior.load(OUT, PIN)
    need(doc["plan"] == PLAN_PIN and doc["change"] == change.PIN)
    need(doc["markets"].keys() == rotation["markets"].keys())
    for name, groups in doc["markets"].items():
        old = rotation["markets"][name]["groups"]
        need(groups.keys() == old.keys())
        for label, table in groups.items():
            verify(table, old[label])
    return doc
