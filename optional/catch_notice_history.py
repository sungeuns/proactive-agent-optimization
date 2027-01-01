"""Reconstruct per-item change notices and a missed edition on pinned price panels."""

import hashlib
import itertools
import json
import sys
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

from . import catch_batch_history as prior

panel, ROOT, need = prior.panel, prior.ROOT, prior.need
digest, encode = prior.digest, prior.encode
PLAN = ROOT / "research/catch-notice-history-plan.ko.md"
FILE = ROOT / "results/measured/catch-notice-history.json"
PLAN_HASH = "0a1e33999feb50cdd80f4d3398c00718209d3335eee1ba6d0f85f8404ea37b11"
EVIDENCE_HASH = "6991dcda5d60e74677914f0ee7ff117fe735c3538ee99aa5a2c8fdf24ffa47d4"
BLOCKS = ("netiv_nov", "netiv_dec")


def sources():
    need(digest(PLAN) == PLAN_HASH)
    return prior.sources() | {
        str(p.relative_to(ROOT)): digest(p) for p in (PLAN, Path(__file__))
    }


def trail(pages, key):
    """Tokenize field equality locally for one SKU. Only expiry offsets need order."""
    tokens = [{} for _ in range(4)]
    path = []
    for page in pages:
        if key[0] not in page.stores:
            path.append("branch")
        elif key not in page.rates:
            path.append("none")
        elif (current := prior.unique(page.rates[key])) is None:
            path.append("many")
        else:
            amount, ident, offer = current
            raw = (amount, ident, offer.start, offer.terms)
            p, code, start, terms = [
                d.setdefault(v, len(d) + 1) for d, v in zip(tokens, raw, strict=True)
            ]
            path.append((p, code, start, (offer.end - pages[0].day).days, terms))
    return tuple(path)


def enroll(pages):
    selected = defaultdict(list)
    for key, amounts in pages[0].rates.items():
        if prior.unique(amounts):
            selected[key[0]].append(key)
    bundles = []
    for items in selected.values():
        items.sort(key=lambda k: (hashlib.sha256(k[1].encode()).digest(), k[1]))
        for i in range(0, len(items), 100):
            paths = Counter(trail(pages, key) for key in items[i : i + 100])
            bundles.append(sorted([[path, n] for path, n in paths.items()], key=encode))
    return sorted(bundles, key=encode)


def extract():
    sources()
    meta = json.loads(panel.OUT.read_bytes())["source"]["netiv_new"]
    files = {r["day"]: r for r in meta["files"]}
    need(len(files) == len(meta["files"]) == 14)
    output = {}
    for label in BLOCKS:
        pages = []
        for day in prior.calendar(label):
            row = files[day]
            path = panel.path_for(ROOT / "artifacts", "netiv_new", row["version"])
            need(path.stat().st_size == row["bytes"] and digest(path) == row["sha256"])
            info, snap = panel.parse(path)
            need({"version": row["version"], **info} == row and str(snap.day) == day)
            pages.append(snap)
        output[label] = enroll(pages)
        # Exploratory re-registration after inspecting the two primary blocks.
        if label == "netiv_nov":
            output["dec2"] = enroll(pages[3:])
        print("Replayed", label, flush=True)
    return json.loads(encode(output))


SIGNALS = ("changes", "record", "changes_check", "recover")
RULES = ("all", "full_list", "prices", "prices_due", "periodic", *SIGNALS)
MODES = ("changes", "changes_check", "recover")
METRICS = (
    "visits",
    "items",
    "lists",
    "signals",
    "lost_signals",
    "extra_signals",
    "signal_ids",
    "details",
    "batches",
    "mismatch",
    "during",
    "following",
    "final",
    "price_same_new_end",
    "same_id_start",
    "only_end",
    "missed_end",
    "earlier",
    "later",
    "none",
    "many",
    "branch_absent",
)


def amount(row):
    return row if type(row) is str else row[0]


def fields(row):
    return row if type(row) is str else row[:4]


def score(bundles, dates, mode, lost=0):
    need(mode in RULES and (lost == 0 or (mode in MODES and 1 <= lost < len(dates))))
    totals = Counter(dict.fromkeys(METRICS, 0))
    for group in bundles:
        size = sum(n for _, n in group)
        # All SKU histories in one group have the same branch observation mask.
        seen = [i for i, r in enumerate(group[0][0]) if r != "branch"]
        totals["branch_absent"] += len(dates) - len(seen)
        local = [trail[0] for trail, _ in group]
        previous_delta = set()
        for old, t in itertools.pairwise(seen):
            drop = t == lost
            recover = mode == "recover" and old == lost and lost != 0
            totals["visits"] += 1
            totals["items"] += size
            if mode in ("full_list", "prices", "prices_due"):
                totals["lists"] += 1
            if mode in SIGNALS:
                totals["lost_signals" if drop else "signals"] += 1
                totals["extra_signals"] += int(recover)
            delta = set()
            batch = 0
            for index, (trail, n) in enumerate(group):
                before, now, cache = trail[old], trail[t], local[index]
                if now in ("none", "many"):
                    totals[now] += n
                revised = (
                    type(now) is not str
                    and type(before) is not str
                    and before[0] == now[0]
                    and before[3] != now[3]
                )
                if revised:
                    totals["price_same_new_end"] += n
                    totals["earlier" if now[3] < before[3] else "later"] += n
                    if before[1:3] == now[1:3]:
                        totals["same_id_start"] += n
                        if before[4] == now[4]:
                            totals["only_end"] += n

                if mode in SIGNALS:
                    changed = (
                        before != now
                        if mode == "record"
                        else fields(before) != fields(now)
                    )
                    if changed:
                        delta.add(index)
                    # A history read returns the entire missed ID set. Read
                    # present details just once per union member.
                    replay = recover and index in previous_delta
                    totals["signal_ids"] += n * (
                        int(changed and not drop) + int(replay)
                    )
                    fetch = (
                        (changed and not drop)
                        or replay
                        or (mode == "changes_check" and t % 3 == 0)
                    )
                elif mode in ("prices", "prices_due"):
                    fetch = amount(cache) != amount(now) or (
                        mode == "prices_due"
                        and type(cache) is not str
                        and dates[t] >= cache[3]
                    )
                else:
                    fetch = mode == "all" or (mode == "periodic" and t % 3 == 0)
                if fetch or mode == "full_list":
                    local[index] = now
                if fetch:
                    batch += n
                if fields(local[index]) != fields(now):
                    totals["mismatch"] += n
                    if revised:
                        totals["missed_end"] += n
                    if drop:
                        totals["during"] += n
                    if lost and t > lost:
                        totals["following"] += n
                    if t == seen[-1]:
                        totals["final"] += n
            previous_delta = delta
            totals["details"] += batch
            totals["batches"] += int(batch > 0)
    return totals


def validate(bundles, dates):
    for group in bundles:
        need(0 < sum(n for _, n in group) <= 100)
        for trail, n in group:
            need(type(n) is int and n > 0 and len(trail) == len(dates))
            need(type(trail[0]) is list)
            for i, row in enumerate(trail):
                need((row == "branch") == (group[0][0][i] == "branch"))
                if type(row) is str:
                    need(row in ("none", "many", "branch"))
                else:
                    need(type(row) is list and len(row) == 5)
                    need(
                        all(type(x) is int and x > 0 for x in row) and row[3] > dates[i]
                    )


def summarize(evidence):
    need(set(evidence) == {*BLOCKS, "dec2"})
    output = {}
    for label, groups in evidence.items():
        calendar = (
            prior.calendar("netiv_nov")[3:]
            if label == "dec2"
            else prior.calendar(label)
        )
        days = list(map(date.fromisoformat, calendar))
        offsets = [(day - days[0]).days for day in days]
        validate(groups, offsets)
        warm = {rule: score(groups, offsets, rule) for rule in RULES}
        faults = {
            mode: [score(groups, offsets, mode, i) for i in range(1, len(days))]
            for mode in MODES
        }
        output[label] = {
            "initial": {
                "groups": len(groups),
                "items": sum(n for g in groups for _, n in g),
            },
            "normal": warm,
            "faults": faults,
        }
    return output


def verify(doc):
    need(set(doc) == {"sources", "evidence", "summary"} and doc["sources"] == sources())
    need(hashlib.sha256(encode(doc["evidence"])).hexdigest() == EVIDENCE_HASH)
    result = summarize(doc["evidence"])
    need(encode(result) == encode(doc["summary"]))
    return result


def main():
    args = sys.argv[1:]
    need(args in ([], ["--replay"]))
    saved = FILE.read_bytes()
    result = verify(json.loads(saved))
    if args:
        evidence = extract()
        fresh = {
            "sources": sources(),
            "evidence": evidence,
            "summary": summarize(evidence),
        }
        need(encode(fresh) == saved)
    for name, row in result.items():
        print(name, row["initial"])
        for rule, counts in row["normal"].items():
            print(rule, "details", counts["details"], "mismatches", counts["mismatch"])


if __name__ == "__main__":
    main()
