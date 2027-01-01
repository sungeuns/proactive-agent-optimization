"""Anonymous product-second views. Only held-back records grade a queued quote."""

import argparse
import hashlib
import json
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from datetime import timedelta
from functools import lru_cache
from multiprocessing import get_context
from pathlib import Path

from optional import next_interest as src
from optional.scarcity_history import observations, source

REPORT = src.OUT.with_name("handoff-history.json")
SHORT = (5, 15, 30, 60, 300, 1800, 3600)
CASES = {"main": SHORT, "recent": SHORT, "all_down": SHORT, "long": (21600, 86400)}
EXPECTED = "25cf49f2da8d7a8519ba414c443df1c018ece0166451335c6f4e869c6c933122"
VIEW = 1 << 31
SECOND = VIEW * 2


def require(valid):
    if not valid:
        raise ValueError("inconsistent handoff replay")


@lru_cache(maxsize=65536)
def amount(raw):
    n = src.p.cents(raw.decode())
    require(0 <= n < VIEW)
    return n


def tape(rows, totals):
    """Consume packed price rows. Sorting within a second never resolves a tie."""
    rows.sort()
    times, values = [], []
    i = 0
    while i < len(rows):
        t = rows[i] // SECOND
        j = i + 1
        end = SECOND * (t + 1)
        while j < len(rows) and rows[j] < end:
            j += 1
        totals["all_seconds"] += 1
        if j - i > 1:
            totals["all_repeated"] += 1
            totals["all_conflict"] += len({x % VIEW for x in rows[i:j] if x % VIEW}) > 1
        while i < j and rows[i] < end - VIEW:
            i += 1
        if i < j:
            v = rows[i] % VIEW
            totals["view_seconds"] += 1
            if j - i > 1:
                totals["view_repeated"] += 1
                totals["view_conflict"] += (
                    len({x % VIEW for x in rows[i:j] if x % VIEW}) > 1
                )
                if v != rows[j - 1] % VIEW:
                    v = 0
            times.append(t)
            values.append(v)
            totals["view_unknown"] += not v
        i = j
    return times, values


def blank():
    return {
        k: {
            "n": 0,
            "items": 0,
            "tail": 0,
            "windows": {str(s): Counter() for s in bounds},
        }
        for k, bounds in CASES.items()
    }


def grade(t, v, i, cap, windows):
    # Record first contradiction separately from the most recent pre-display observation.
    price = v[i]
    k = i + 1
    up = down = conflict = over = 0
    for d, counts in windows.items():
        due = t[i] + int(d)
        while k < len(t) and t[k] <= due:
            x = v[k]
            if not x:
                conflict = 1
            elif x != price:
                if not (up or down):
                    up, down = int(x > price), int(x < price)
                over |= int(x > cap)
            k += 1
        counts["seen"] += k > i + 1
        counts["clean"] += any(v[h] for h in range(i + 1, k)) if k > i + 1 else 0
        counts["up"] += up
        counts["down"] += down
        counts["ambiguous"] += conflict
        counts["over"] += over
        # A query made in the due second may have followed display. Never use it to send.
        at = k - int(t[k - 1] == due)
        latest = v[at - 1] if at > i + 1 and t[at - 1] >= due - 60 else 0
        truth = v[at] if at < len(t) and t[at] < due + 60 else 0
        if truth and t[at] == due:
            counts["exact_same" if truth == price else "exact_other"] += 1
        pre = "none" if not latest else "match" if latest == price else "differ"
        post = (
            "unknown"
            if not truth
            else "same"
            if truth == price
            else "high"
            if truth > cap
            else "other"
        )
        counts[pre + "_" + post] += 1


def opportunity(t, v, i, cap, counts):
    """Post-hoc: delivery time keyed to the next recorded visit after one minute."""
    end = bisect_right(t, t[i] + 3600, lo=i + 1)
    at = bisect_left(t, t[i] + 60, lo=i + 1, hi=end)
    if at == end or not v[at]:
        counts["missing"] += 1
    else:
        result = "same" if v[at] == v[i] else "high" if v[at] > cap else "other"
        counts["send_" + result] += 1
        if t[at] - t[i] <= 300:
            counts["ttl300_" + result] += 1
        if t[at] - t[i] <= 60:
            counts["ttl60_" + result] += 1
        if at > i + 1 and v[at - 1]:
            status = "match_" if v[at - 1] == v[i] else "differ_"
            counts["last_" + status + result] += 1
            if t[at] - t[at - 1] <= 60:
                counts["fresh_" + status + result] += 1
    for j in range(i + 1, end):
        if v[j] and v[j] != v[i]:
            delta = t[j] - t[i]
            counts["first_min"] = min(counts.get("first_min", delta), delta)
            counts["first_max"] = max(counts["first_max"], delta)
            if j + 1 < end and v[j + 1]:
                counts["next_same_new" if v[j + 1] == v[j] else "next_else"] += 1
            else:
                counts["next_missing"] += 1
            break


def evaluate(t, v, last, groups, extra):
    used = set()
    for i in range(1, len(t)):
        if not (0 < v[i] < v[i - 1]) or t[i] - t[i - 1] > 86400:
            continue
        cap = v[i - 1] * 95 // 100
        for name, bounds in CASES.items():
            if name != "all_down" and v[i] > cap:
                continue
            if name == "recent" and t[i] - t[i - 1] > 300:
                continue
            group = groups[name]
            if t[i] + bounds[-1] + 60 > last:
                group["tail"] += 1
                continue
            group["n"] += 1
            used.add(name)
            if name == "main":
                opportunity(t, v, i, cap, extra)
            grade(
                t, v, i, v[i - 1] - 1 if name == "all_down" else cap, group["windows"]
            )
    for name in used:
        groups[name]["items"] += 1


def replay(job):
    root, key = job
    rel, expected, start, _ = src.SOURCES[key]
    path = root / Path(rel).name
    with path.open("rb") as handle:
        require(hashlib.file_digest(handle, "sha256").hexdigest() == expected)
    epoch = src.date.fromisoformat(start)
    days = {
        (epoch + timedelta(days=d)).isoformat().encode(): d * 86400
        for d in range(-1, 200)
    }
    by_item = defaultdict(list)
    total = Counter()
    last = 0
    for stamp, event, item, raw in observations(path):
        total["rows"] += 1
        if event not in (b"view", b"cart", b"purchase"):
            continue
        second = (
            days[stamp[:10]]
            + int(stamp[11:13]) * 3600
            + int(stamp[14:16]) * 60
            + int(stamp[17:19])
        )
        last = max(last, second)
        view = event == b"view"
        total["view_rows"] += view
        by_item[item].append(second * SECOND + view * VIEW + amount(raw))
    groups, extra = blank(), Counter()
    for rows in by_item.values():
        t, v = tape(rows, total)
        evaluate(t, v, last, groups, extra)
    return key, {
        "sha256": expected,
        "source": src.p.BASE + rel,
        "total": total,
        "opportunity": extra,
        "groups": groups,
    }


def score(counts, delay, rule):
    allowed = {
        "send": ("none", "match", "differ"),
        "ttl": ("none", "match", "differ") if delay <= 60 else (),
        "match": ("match",),
        "hold_different": ("none", "match"),
    }[rule]
    return {
        post: sum(counts.get(pre + "_" + post, 0) for pre in allowed)
        for post in ("same", "other", "high", "unknown")
    }


def combine(data, name, keys=None):
    merged = blank()[name]
    for key in keys or data.keys():
        group = data[key]["groups"][name]
        for metric in ("n", "items", "tail"):
            merged[metric] += group[metric]
        for d, c in group["windows"].items():
            merged["windows"][d].update(c)
    return merged


def verify(data):
    ref = source("next-interest")
    require(set(data) == set(src.SOURCES))
    for key, part in data.items():
        total = part["total"]
        require(
            part["sha256"] == ref[key]["sha256"] and total["rows"] == ref[key]["rows"]
        )
        require(0 <= total.get("view_conflict", 0) <= total.get("all_conflict", 0))
        require(set(part["groups"]) == set(CASES))
        cases = part["groups"]
        extra = Counter(part["opportunity"])
        require(
            extra["missing"]
            + sum(extra["send_" + k] for k in ("same", "other", "high"))
            == cases["main"]["n"]
        )
        window = Counter(cases["main"]["windows"]["3600"])
        require(
            extra["next_same_new"] + extra["next_else"] + extra["next_missing"]
            == window["up"] + window["down"]
        )
        require(cases["recent"]["n"] <= cases["main"]["n"] <= cases["all_down"]["n"])
        require(
            cases["long"]["n"] + cases["long"]["tail"]
            == cases["main"]["n"] + cases["main"]["tail"]
        )
        for name, g in cases.items():
            require(set(g["windows"]) == {str(d) for d in CASES[name]})
            prev = Counter()
            for d in CASES[name]:
                counts = Counter(g["windows"][str(d)])
                require(all(x >= 0 for x in counts.values()))
                send = score(counts, d, "send")
                require(sum(send.values()) == g["n"])
                require(counts["exact_same"] <= send["same"])
                require(counts["exact_other"] <= send["other"] + send["high"])
                require(
                    counts["over"]
                    <= counts["up"] + counts["down"]
                    <= counts["clean"]
                    <= counts["seen"]
                    <= g["n"]
                )
                require(
                    all(
                        counts[k] >= prev[k]
                        for k in ("over", "up", "down", "seen", "clean", "ambiguous")
                    )
                )
                require(counts["exact_other"] <= counts["up"] + counts["down"])
                prev = counts


def table(data):
    """Paired policy scores: same price, over cap, and unscored deliveries."""
    group = combine(data, "main")
    for delay in SHORT:
        c = group["windows"][str(delay)]
        row = [
            delay,
            c["clean"],
            c["up"] + c["down"],
            c["exact_same"] + c["exact_other"],
        ]
        for name in ("send", "ttl", "match", "hold_different"):
            outcome = score(c, delay, name)
            # Keep within-cap misquotes visible even if none were recorded.
            row.append(
                "/".join(str(outcome[k]) for k in ("same", "high", "other", "unknown"))
            )
        yield row


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--archives", type=Path)
    parser.add_argument("--workers", type=int, default=2)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    if args.write and not args.archives:
        parser.error("--write requires --archives")
    if args.archives:
        jobs = [(args.archives, key) for key in src.SOURCES]
        with ProcessPoolExecutor(args.workers, mp_context=get_context("spawn")) as pool:
            data = dict(pool.map(replay, jobs))
        verify(data)
        if args.write:
            REPORT.write_text(json.dumps(data, separators=(",", ":")) + "\n")
        else:
            require(data == json.loads(REPORT.read_bytes()))
    else:
        data = json.loads(REPORT.read_bytes())
    verify(data)
    digest = hashlib.sha256(REPORT.read_bytes()).hexdigest()
    if not args.write:
        require(digest == EXPECTED)
    print(combine(data, "main")["n"], digest)
    print(
        "seconds seen changed exact send ttl match hold_different (same/high/other/unknown)"
    )
    for row in table(data):
        print(*row)


if __name__ == "__main__":
    main()
