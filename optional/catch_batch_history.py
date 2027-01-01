"""Replay first active item quotes across their original expiry, one day at a time."""

import hashlib
import json
import sys
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

from . import lantern_catchup_panel as panel

ROOT = panel.archive.ROOT
FILE = ROOT / "results/measured/catch-batch-history.json"
PLAN = ROOT / "research/catch-batch-history-plan.ko.md"
PLAN_HASH = "30fd98a05e15ac0c95651f564c825104835880e1c7b90255127a3bdf3798447e"
HORIZON = 7
DAY = timedelta(days=1)
BLOCKS = {
    "city_oct": ("city_oct", 0, 19),
    "city_new": ("city_new", 0, 9),
    "city_dec": ("city_dec", 0, 13),
    "netiv_nov": ("netiv_new", 0, 7),
    "netiv_dec": ("netiv_new", 7, 14),
}
digest, encode = panel.folio.digest, panel.folio.canonical
GAPS = ("outside", "no_day", "no_branch", "no_candidate", "multiple")
RETAINED = ("terms", "edited")
SAME = (*RETAINED, "restart", "other")
CHANGED = ("lower", "higher", "other_lower", "other_higher")


def need(test):
    if not test:
        raise ValueError("Inconsistent expiry evidence")


def sources():
    need(digest(PLAN) == PLAN_HASH and digest(panel.OUT) == panel.PIN)
    a = panel.archive
    modules = (panel, panel.folio, a, a.a, a.a.c, a.a.h, a.b)
    paths = [Path(__file__), PLAN, panel.OUT, *(Path(m.__file__) for m in modules)]
    return {str(p.relative_to(ROOT)): digest(p) for p in paths}


def unique(amounts):
    if len(amounts) != 1:
        return None
    price, offers = next(iter(amounts.items()))
    if len(offers) != 1:
        return None
    ident, offer = next(iter(offers))
    return price, ident, offer


def follow(pages, anchor, day, key, original, last):
    if day > last:
        return "outside", 0
    if day not in pages:
        return "no_day", 0
    page = pages[day]
    if key[0] not in page.stores:
        return "no_branch", 0
    if key not in page.rates:
        return "no_candidate", 0
    item = unique(page.rates[key])
    if item is None:
        return "multiple", 0
    price, ident, offer = item
    old, number, saved = original
    if price != old:
        flag = "lower" if price < old else "higher"
        if ident != number or offer.start != saved.start:
            flag = "other_" + flag
    elif ident != number:
        flag = "other"
    elif offer.start != saved.start:
        flag = "restart"
    else:
        flag = "terms" if offer.terms == saved.terms else "edited"
    return flag, (offer.end - anchor).days


def extract_block(pages):
    last = max(pages)
    enrolled = set()
    paths = Counter()
    for anchor, page in sorted(pages.items()):
        for key, rates in page.rates.items():
            if key in enrolled or (item := unique(rates)) is None:
                continue
            enrolled.add(key)
            end = (item[2].end - anchor).days
            path = tuple(
                follow(pages, anchor, anchor + DAY * i, key, item, last)
                for i in range(1, HORIZON + 1)
            )
            paths[str(anchor), end, path] += 1
    return {
        "branches": len({k[0] for k in enrolled}),
        "products": len({k[1] for k in enrolled}),
        "paths": [
            [d, end, [list(pair) for pair in trail], n]
            for (d, end, trail), n in sorted(paths.items())
        ],
    }


def calendar(label):
    name, lo, hi = BLOCKS[label]
    meta = json.loads(panel.OUT.read_bytes())["source"][name]
    return [d["date"] for d in meta["days"][lo:hi]]


def extract():
    sources()
    archives = json.loads(panel.OUT.read_bytes())["source"]
    for name, meta in archives.items():
        for record in meta["files"]:
            path = panel.path_for(ROOT / "artifacts", name, record["version"])
            need(
                path.stat().st_size == record["bytes"]
                and digest(path) == record["sha256"]
            )
    data = {}
    for label, (name, lo, hi) in BLOCKS.items():
        pages = {}
        meta = archives[name]
        selected = {r["day"]: r for r in meta["files"]}
        for row in meta["days"][lo:hi]:
            r = selected[row["date"]]
            info, snap = panel.parse(
                panel.path_for(ROOT / "artifacts", name, r["version"])
            )
            need({"version": r["version"], **info} == r)
            need(str(snap.day) == row["date"] and len(snap.stores) == row["branches"])
            need(sum(len(v) == 1 for v in snap.rates.values()) == row["valid"])
            pages[snap.day] = snap
        data[label] = extract_block(pages)
        print("Replayed", label, flush=True)
        pages.clear()
    return data


GROUPS = ("all", "before", "edge", "next", "after", "first_comparable_after")
METHODS = ("original", "revised", "recent")
OUTCOMES = ("tp", "fp", "fn", "tn", "fixed", "lost")


def predictions(end, path):
    """The current observation can change tomorrow's prediction only."""
    revised = recent = end
    for age, (flag, until) in enumerate(path, 1):
        yield age, flag, until, (age < end, age < revised, age < recent)
        if flag in RETAINED:
            revised = until
        if flag not in GAPS:
            recent = until if flag in SAME else 0


def bucket():
    keys = (
        "total",
        *GAPS,
        *SAME,
        *CHANGED,
        "same_price",
        "comparable",
        "earlier",
        "later",
        "same_end",
        "exact",
    )
    return {
        "counts": Counter(dict.fromkeys(keys, 0)),
        "forecast": {k: Counter(dict.fromkeys(OUTCOMES, 0)) for k in METHODS},
    }


def tally(section, n, flag, end, until, guess):
    counts = section["counts"]
    counts["total"] += n
    counts[flag] += n
    if flag in GAPS:
        return
    counts["comparable"] += n
    matches = flag in SAME
    if matches:
        counts["same_price"] += n
    if flag in RETAINED:
        counts[
            "earlier" if until < end else "later" if until > end else "same_end"
        ] += n
        if flag == "terms" and until == end:
            counts["exact"] += n
    for method, yes in zip(METHODS, guess, strict=True):
        scores = section["forecast"][method]
        scores[("t" if yes == matches else "f") + ("p" if yes else "n")] += n
        if yes != guess[0]:
            scores["fixed" if yes == matches else "lost"] += n


def score(paths):
    events = Counter(
        dict.fromkeys(
            (
                "enrolled",
                "early_missing",
                "later_comparable",
                "returned",
                "earlier",
                "later",
                "repriced",
                "same_after",
            ),
            0,
        )
    )
    groups = {k: bucket() for k in GROUPS}
    for _, end, trail, n in paths:
        marks = {"enrolled"}
        observed_after = False
        for age, flag, until, guess in predictions(end, trail):
            labels = ["all", "before" if age < end else "after"]
            if age in (end, end + 1):
                labels.append("edge" if age == end else "next")
            # Post-plan sensitivity: a repeated post-expiry price should not
            # earn credit multiple times for the same registration.
            if flag not in GAPS:
                if not observed_after and age >= end:
                    labels.append("first_comparable_after")
                    observed_after = True
                if "early_missing" in marks:
                    marks.add("later_comparable")
            for label in labels:
                tally(groups[label], n, flag, end, until, guess)
            if age < end and flag == "no_candidate":
                marks.add("early_missing")
            if age < end and flag in ("lower", "higher"):
                marks.add("repriced")
            if flag in RETAINED:
                if "early_missing" in marks:
                    marks.add("returned")
                if until != end:
                    marks.add("earlier" if until < end else "later")
            if age >= end and flag in SAME:
                marks.add("same_after")
        for label in marks:
            events[label] += n
    return {"events": events, **groups}


def validate(label, data):
    days = set(map(date.fromisoformat, calendar(label)))
    need(set(data) == {"branches", "products", "paths"})
    for key in ("branches", "products"):
        need(type(data[key]) is int and data[key] > 0)
    for start, end, trail, n in data["paths"]:
        day = date.fromisoformat(start)
        need(day in days and len(trail) == HORIZON)
        need(type(end) is int and end > 0 and type(n) is int and n > 0)
        for age, (flag, until) in enumerate(trail, 1):
            now = day + age * DAY
            need(flag in GAPS + SAME + CHANGED and type(until) is int)
            need((flag == "outside") == (now > max(days)))
            need((flag == "no_day") == (now <= max(days) and now not in days))
            need(until == 0 if flag in GAPS else until > age)


def summarize(evidence):
    need(set(evidence) == set(BLOCKS))
    out = {}
    for label, record in evidence.items():
        validate(label, record)
        out[label] = score(record["paths"])
    out["combined"] = score(row for d in evidence.values() for row in d["paths"])
    return out


EVIDENCE_HASH = "ba03ed1e86548ef47fe1b0704f56a220efc15c2ea051715216d2db614183b47c"


def verify(doc):
    need(set(doc) == {"sources", "evidence", "summary"})
    need(doc["sources"] == sources())
    need(hashlib.sha256(encode(doc["evidence"])).hexdigest() == EVIDENCE_HASH)
    expected = summarize(doc["evidence"])
    need(encode(doc["summary"]) == encode(expected))
    return expected


def main():
    args = sys.argv[1:]
    need(args in ([], ["--replay"]))
    saved = FILE.read_bytes()
    report = verify(json.loads(saved))
    if args:
        evidence = extract()
        fresh = {
            "sources": sources(),
            "evidence": evidence,
            "summary": summarize(evidence),
        }
        need(encode(fresh) == saved)
    for label, row in report.items():
        print(
            label, dict(row["events"]), "comparable", row["all"]["counts"]["comparable"]
        )


if __name__ == "__main__":
    main()
