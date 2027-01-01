"""Retain original, adjacent export evidence without seeing any private cap."""

import json
import sys
from bisect import bisect_right
from itertools import pairwise, product
from pathlib import Path

from . import catch_detour_history as history
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import ROOT, digest, need

FILE = ROOT / "results/measured/catch-proof.json"
PLAN = ROOT / "research/catch-proof-plan.ko.md"
PLAN_SHA = "2b2b8760f3ef4bb4f4b2582982b6a1384c40314c572f6606d557f83ac8e552d6"
PIN = "8cec55d7bdf3114dc7091168e0b7b9144eb4ced378edb0a5b7c3b70689c50a7f"
HOURS = (72, 144)
CADENCES = (25, 13, 7, 3, 2)
DEPTHS = (2, 3, 8)
GROUPS = (10, 100)
N = CADENCES[0]
ENDPOINTS = 1 | (1 << (N - 1))
LIMIT = 3 * history.HOUR


def sources():
    raw = Path(__file__).read_bytes()
    line = f'PIN = "{PIN}"'.encode()
    need(raw.count(line) == 1 and digest(PLAN.read_bytes()) == PLAN_SHA)
    return {
        "analysis": digest(raw.replace(line, b'PIN = ""')),
        "plan": PLAN_SHA,
        "prior": history.PIN,
        "study": digest(Path(history.__file__).read_bytes()),
        "inputs": history.sources(),
    }


def select(rows):
    """Original file positions as a bit mask, starting at file zero."""
    end = len(rows) - 1
    high = rows[end][1]
    mask = 1 | (1 << end)
    for i in range(end - 1, -1, -1):
        if rows[i][1] > high:
            mask |= 3 << i
            high = rows[i][1]
    return mask


def transitions(rows):
    """Post hoc controls. Keep both original ends of every fall, or every edit."""
    falls = changes = 1 | (1 << (len(rows) - 1))
    for i, ((_, a), (_, b)) in enumerate(pairwise(rows)):
        if a != b:
            changes |= 3 << i
        if a > b:
            falls |= 3 << i
    return falls, changes


def proof(rows, cap):
    """Independent forward scan. Return the two observed clocks, never a price."""
    active = prior = None
    for at, price in rows:
        if price > cap:
            active = None
            prior = at
        elif prior is not None:
            active = (prior, at)
            prior = None
    return active


def suffix(mask, size):
    """First file is stored separately. Count it once plus the necessary tail."""
    tail = mask ^ 1
    return 2 + size - (tail & -tail).bit_length()


def recent(rows):
    """Shortest contiguous suffix without a separate anchor, even if inactive."""
    top = max(price for _, price in rows)
    return next(i for i, (_, p) in enumerate(reversed(rows), 1) if p == top)


def subset(rows, mask):
    return [row for i, row in enumerate(rows) if mask & (1 << i)]


def brute():
    paths = cases = subsets = 0
    for size in range(2, 8):
        full = (1 << size) - 1
        ends = 1 | (1 << (size - 1))
        for amounts in product(range(1, 4), repeat=size):
            paths += 1
            rows = list(enumerate(amounts))
            mask = select(rows)
            falls, changes = transitions(rows)
            need(mask & falls == mask and falls & changes == falls)
            evidence = 0
            for cap in range(1, 5):
                answer = proof(rows, cap)
                need(proof(subset(rows, mask), cap) == answer)
                if answer is not None:
                    before, after = answer
                    need(before + 1 == after)
                    evidence |= (1 << before) | (1 << after)
                cases += 1
            need(mask == (evidence | ends))
            best = tail = anchored = size
            for saved in range(1 << (size - 1), full + 1):
                subsets += 1
                if saved & evidence != evidence:
                    continue
                count = saved.bit_count()
                if saved == (full << (size - count)) & full:
                    tail = min(tail, count)
                if saved & 1:
                    best = min(best, count)
                    if saved == (full << (size - count + 1)) & full | 1:
                        anchored = min(anchored, count)
            need(
                (mask.bit_count(), recent(rows), suffix(mask, size))
                == (best, tail, anchored)
            )
    return {"paths": paths, "caps": cases, "subsets": subsets}


def counts():
    return dict.fromkeys(("correct", "missed", "early", "late", "false_recent"), 0)


def retention():
    return {
        "windows": 0,
        "selected": 0,
        "falls": 0,
        "changes": 0,
        "anchored": 0,
        "recent": 0,
        "tenfold": 0,
        "hundredfold": 0,
        "no_saving": 0,
        "under_eight": 0,
        "largest": 0,
    }


def blank():
    return {
        "total": 0,
        "excluded": 0,
        "unseen_break": 0,
        "eligible": 0,
        "ended_only": 0,
        "source_active": 0,
        "sample_active": 0,
        "source_bands": 0,
        "sample_bands": 0,
        "cadences": {str(n): counts() for n in CADENCES},
        "saved": {
            key: counts()
            for key in (
                "selected",
                *(f"first_{n}" for n in DEPTHS),
                *(f"last_{n}" for n in DEPTHS),
            )
        },
        "files": {key: retention() for key in ("all", "active", *map(str, GROUPS))},
    }


def keep(out, mask, depth, falls, changes):
    need(mask & falls == mask and falls & changes == falls)
    chosen = mask.bit_count()
    out["windows"] += 1
    out["selected"] += chosen
    out["falls"] += falls.bit_count()
    out["changes"] += changes.bit_count()
    out["anchored"] += suffix(mask, N)
    out["recent"] += depth
    out["tenfold"] += chosen * 10 <= N
    out["hundredfold"] += chosen * 100 <= N
    out["no_saving"] += chosen == N
    out["under_eight"] += chosen < 8
    out["largest"] = max(out["largest"], chosen)


def compare(totals, truth, arms, now):
    """Count an error at most once per window, not once per possible shopper."""
    maximum = max(p for _, p in truth)
    current = truth[-1][1]
    bands = {p for _, p in truth if current <= p < maximum}
    expected = [(c, proof(truth, c)) for c in bands]
    need(all(answer is not None for _, answer in expected))
    for key, sample in arms.items():
        missed = early = late = false_recent = False
        for cap, pair in expected:
            answer = proof(sample, cap)
            if key == "selected":
                need(answer == pair)
            if answer is None:
                missed = True
            else:
                early |= answer[1] < pair[1]
                late |= answer[1] > pair[1]
                false_recent |= now - answer[1] < LIMIT <= now - pair[1]
        stats = totals[key]
        stats["correct"] += not (missed or early or late)
        stats["missed"] += missed
        stats["early"] += early
        stats["late"] += late
        stats["false_recent"] += false_recent
    return len(bands)


def visit(out, source, end):
    out["total"] += 1
    start = source[0][0]
    stride, extra = divmod(end - start, N - 1)
    need(not extra and stride > 0)
    times = [t for t, _ in source]
    exports = [
        (t, source[bisect_right(times, t) - 1][1])
        for t in range(start, end + 1, stride)
    ]
    if any(not p for _, p in source):
        out["excluded"] += 1
        out["unseen_break"] += all(p for _, p in exports)
        return None

    out["eligible"] += 1
    mask = select(exports)
    depth = recent(exports)
    summary = (mask, depth, *transitions(exports))
    keep(out["files"]["all"], *summary)
    if max(p for _, p in source) == source[-1][1]:
        out["ended_only"] += any(a > b for (_, a), (_, b) in pairwise(source))
        need(mask == ENDPOINTS and depth == 1)
        return summary

    out["source_active"] += 1
    arms = {str(n): exports[:: (N - 1) // (n - 1)] for n in CADENCES}
    out["source_bands"] += compare(out["cadences"], source, arms, end)
    if depth > 1:
        out["sample_active"] += 1
        keep(out["files"]["active"], *summary)
        saved = {"selected": subset(exports, mask)}
        for n in DEPTHS:
            saved[f"first_{n}"] = [exports[0], *exports[1 - n :]]
            saved[f"last_{n}"] = exports[-n:]
        out["sample_bands"] += compare(out["saved"], exports, saved, end)
    return summary


def measure():
    counts, panels = history.panels()
    results = {str(hours): blank() for hours in HOURS}
    for month in history.STARTS[1:]:
        start = history.start_time(month)
        for hours in HOURS:
            out = results[str(hours)]
            groups = [[] for _ in range(4)]
            for raw in panels[month]:
                times = [t for t, _ in raw]
                for w, (left, _, right) in enumerate(
                    history.timeline(times, start, hours)
                ):
                    at, i = left
                    end, j = right
                    source = [(at, raw[i][1]), *raw[i + 1 : j + 1]]
                    summary = visit(out, source, end)
                    if summary:
                        groups[w].append(summary)
            for group in groups:
                for size in GROUPS:
                    for start_i in range(0, len(group) - size + 1, size):
                        union = longest = drops = edits = 0
                        for mask, depth, falls, changes in group[
                            start_i : start_i + size
                        ]:
                            union |= mask
                            drops |= falls
                            edits |= changes
                            longest = max(longest, depth)
                        keep(out["files"][str(size)], union, longest, drops, edits)
    return {"sources": sources(), "counts": counts, "brute": brute(), "hours": results}


def check(doc):
    prior = history.read()
    exact(doc["sources"], sources())
    exact(doc["counts"], prior["cohorts"])
    paths = sum(3**n for n in range(2, 8))
    subsets = sum(3**n * 2 ** (n - 1) for n in range(2, 8))
    exact(doc["brute"], {"paths": paths, "caps": paths * 4, "subsets": subsets})
    exact(sorted(doc["hours"]), sorted(map(str, HOURS)))
    for key, out in doc["hours"].items():
        history.shape(out, blank())
        total = sum(
            prior["phases"][m]["outages"][key]["return"]["calls"]
            for m in history.STARTS[1:]
        )
        need(out["total"] == total == out["excluded"] + out["eligible"])
        need(out["unseen_break"] <= out["excluded"])
        need(
            out["sample_active"]
            <= out["source_active"]
            <= out["eligible"] - out["ended_only"]
        )
        need(out["sample_active"] <= out["sample_bands"] <= out["source_bands"])
        need(out["source_active"] <= out["source_bands"])
        for method, active in (
            ("saved", "sample_active"),
            ("cadences", "source_active"),
        ):
            for name, stats in out[method].items():
                wrong = out[active] - stats["correct"]
                need(stats["false_recent"] <= stats["late"] <= wrong)
                need(max(stats["early"], stats["missed"]) <= wrong)
                need(wrong <= stats["early"] + stats["late"] + stats["missed"])
                if name == "selected":
                    need(wrong == 0)
                if name.startswith("last_"):
                    need(stats["late"] == stats["early"] == 0)
        need(out["files"]["all"]["windows"] == out["eligible"])
        need(out["files"]["active"]["windows"] == out["sample_active"])
        for row in out["files"].values():
            n = row["windows"]
            need(2 * n <= row["selected"] <= row["anchored"] <= N * n)
            need(row["selected"] <= row["falls"] <= row["changes"] <= N * n)
            need(n <= row["recent"] <= row["anchored"])
            need(row["hundredfold"] == 0 and row["tenfold"] <= row["under_eight"] <= n)
            need(row["no_saving"] <= n - row["under_eight"] and row["largest"] <= N)
    return doc


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw)
    need(raw == canonical(doc) and digest(raw) == PIN)
    return check(doc)


if __name__ == "__main__":
    if sys.argv[1:] == ["--measure"]:
        doc = check(measure())
        with FILE.open("xb") as stream:
            stream.write(canonical(doc))
    else:
        need(sys.argv[1:] in ([], ["--replay"]))
        doc = read()
        if sys.argv[1:]:
            exact(measure(), doc)
    print(doc["brute"], digest(canonical(doc)))
