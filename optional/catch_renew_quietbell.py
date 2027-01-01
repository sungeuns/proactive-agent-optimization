"""Independent, time-bounded audit of publisher, pipe, MCP, outbox and Xvfb records."""

import json
import re
import sys
from collections import defaultdict
from itertools import pairwise
from statistics import median

from . import catch_renew_quietbell_capture as capture
from . import catch_renew_readycast as base
from .catch_renew_readycast import exact, need, old, stamps

PINS = {
    "first": "f53474ba2409da0a43dfd6fc12c7cd92de5d770e99805b8dd35a0f9ecbf99f56",
    "repeat": "9037a6fd4cf8c3219fd90187a6f9bd111db27e8b7b77f246f681ca96351e55ac",
}
ROOT = capture.ROOT
OUT = ROOT / "results/measured/catch-renew-quietbell.json"
ARMS = [
    ("all", 1600, 0),
    ("watched", 1600, 0),
    ("drop", 1600, 0),
    ("entry", 1600, 0),
    ("periodic", 1600, 250),
    ("periodic", 1600, 900),
    ("periodic", 250, 0),
]
NAMES = ["both", "A", "B", "gap", "short", "again"]
CAPS = [100000, 99999, 95000, 90000]
# Zero-based tick interval including the entry and excluding the cancellation.
SCHEDULE = {
    "both": (3, 29),
    "A": (7, 27),
    "B": (5, 31),
    "short": (8, 14),
    "again": (4, 30),
    "gap": (5, 27),
}


def load(mode):
    raw = capture.path(mode).read_bytes()
    exact(old.lab.digest(raw), PINS[mode])
    doc = json.loads(raw, object_pairs_hook=old.lab.unique)
    need(old.lab.canonical(doc) == raw)
    exact(doc["sources"], capture.sources())
    return doc["trace"]


def sale(name, who):
    if name == "gap" or (name == "B" and who != 4) or (name == "A" and who == 4):
        return None
    return SCHEDULE[name]


def expected(name, idx):
    a = 118000 + 400 * ((idx // 4) % 3)
    b = 108000 + 900 * ((idx // 6) % 2)
    i, j = SCHEDULE[name]
    if i <= idx < j:
        if name != "B":
            a = 89000
        if name != "A":
            b = 89000
    if name == "gap" and idx == 4:
        return [None, None]
    return [a, b]


def releases(cases, until, ready):
    times = {}
    previous = ready
    at = 0
    for name, c in zip(NAMES, cases, strict=True):
        exact(c["name"], name)
        stamps(previous, c["start"])
        for i, r in zip(range(33), json.loads(c["frames"]), strict=True):
            rev, j, wall, amounts, n, begin, release, finish = r
            exact([rev, j, amounts], [len(times) + 1, i, expected(name, i)])
            need(at < wall < until and 0 < n <= 32768)
            stamps(previous, begin, release, finish, c["end"])
            need(begin >= c["start"] + 40000 * i)
            times[rev] = r
            at = wall
            previous = finish
        previous = c["end"]
    return times


def triggers(run, times):
    mode, period, phase = run["arm"]
    seen = {}
    sent = {}
    stops = {}
    previous = run["ready"]
    requested = 0
    timer = []
    for rev, fire, got, closes, wakes in run["batches"]:
        stamps(previous, fire, got)
        stamps(times[rev][6], fire)
        previous = fire
        need(wakes or closes)
        for j, entry in closes:
            key = (j + 1, entry)
            need(key in sent and key not in stops)
            stamps(sent[key], got)
            stops[key] = got
        ids = []
        for j, entry in wakes:
            need(type(j) is int and 0 <= j <= 3)
            ids.append(j)
            if entry is not None:
                key = (j + 1, entry)
                need(key not in sent and 1 < entry <= rev)
                col = int(j == 3)
                seq = [times[k][3][col] for k in range(entry - 1, rev + 1)]
                need(
                    seq[0] is not None
                    and seq[0] > CAPS[j]
                    and all(v is not None and v <= CAPS[j] for v in seq[1:])
                )
                sent[key] = got
        exact(ids, sorted(set(ids)))
        requested += len(ids)
        if mode != "periodic" and ids:
            need(rev not in seen)
            seen[rev] = ids
        elif mode == "periodic" and ids:
            exact(ids, [0, 1, 2, 3])
            timer.append(fire)
    if mode == "periodic":
        need(timer)
        for i, t in enumerate(timer):
            target = times[1][6] + 1000 * ((phase or period) + period * i)
            need(0 <= t - target < 50000)
        need(timer[-1] + period * 1000 >= run["cases"][-1]["end"])
    if mode != "periodic":
        gold = {}
        for p, q in pairwise(times.values()):
            target = []
            for j, cap in enumerate(CAPS):
                old = p[3][int(j == 3)]
                v = q[3][int(j == 3)]
                if (
                    mode == "all"
                    or mode == "watched"
                    and old != v
                    or mode == "drop"
                    and old is not None
                    and v is not None
                    and v < old
                    or mode == "entry"
                    and old is not None
                    and v is not None
                    and old > cap >= v
                ):
                    target.append(j)
            if target:
                gold[q[0]] = target
        exact(seen, gold)
    return sent, stops, requested


def pixel(capture, who, interval, call, close):
    key = str(who)
    events = capture["events"]
    exact(key in events, call is not None)
    if call is not None:
        first, req, returned, ref = events[key]
        exact(first, call)
        stamps(first, req, returned)
        need(type(ref) is int and ref > 0)
    if close:
        entry, got = close
        revision, called, before, after = capture["closes"][key]
        exact(revision, entry)
        stamps(got, called, before, after)
    else:
        need(key not in capture["closes"])
    was = None
    prior = None
    timely = False
    seen = False
    leftover = False
    unknown = wrong = 0
    visible = None
    for samples in capture["frames"]:
        begin, end, label = samples[who - 1]
        if label != "exact":
            wrong += label == "wrong"
            unknown += label == "unknown"
            was = prior = None
            continue
        need(call is not None and end >= call and interval is not None)
        if begin < call:
            unknown += 1
            continue
        start, stop = interval
        if begin >= stop:
            leftover = True
        if begin < start or end >= stop:
            was = prior = None
            continue
        if visible is None:
            visible = end - start
        seen = True
        if prior is None or end - prior > 100000:
            was = end
        if begin - was >= 500000:
            timely = True
        prior = begin
    return {
        "timely": timely,
        "seen": seen,
        "lag": visible,
        "residue": leftover,
        "wrong": wrong,
        "unknown": unknown,
    }


def inspect(run, arm, until):
    exact(run["arm"], list(arm))
    stamps(run["childStart"], run["ready"])
    times = releases(run["cases"], until, run["ready"])
    calls, stops, requested = triggers(run, times)
    checked = {}
    gate, asks, last, cpu = run["stats"]
    exact([gate, last], [198, 198])
    need(cpu > 0 and asks <= len(calls) * 3)
    for rec in run["reviews"]:
        who, entry = rec["id"], rec["entry"]
        key = who, entry
        need(key in calls and key not in checked)
        prev = rec["begin"]
        stamps(calls[key], prev)
        for op, first, end, state in rec["events"]:
            stamps(prev, first, end)
            prev = end
        checked[key] = None
        if rec["callback"]:
            exact(rec["state"], "won")
            exact([[a, d] for a, _, _, d in rec["events"]], [list(x) for x in base.OPS])
            t, r, total, clock, deadline = rec["callback"]
            stamps(prev, t, rec["end"])
            need(
                entry <= r
                and times[r][6] <= t
                and times[r][2] <= clock < deadline <= until
                and deadline <= times[r][2] + 3000
            )
            exact([total, times[r][3][int(who == 4)]], [89000, 89000])
            checked[key] = t
    exact(sorted(checked), sorted(calls))
    rows = []
    opportunities = set()
    for pos, c in enumerate(run["cases"]):
        name = c["name"]
        screen = c["capture"]
        previous = c["start"]
        exact(previous, screen["start"])
        for line in screen["frames"]:
            need(len(line) == 4)
            for start, stop, kind in line:
                stamps(previous, start, stop, c["end"])
                need(kind in ("exact", "blank", "wrong", "unknown"))
                previous = stop
        need(previous >= c["start"] + 1570000)
        for who in range(1, 5):
            bounds = sale(name, who)
            key = interval = None
            if bounds:
                lo, _hi = bounds
                key = (who, 33 * pos + lo + 1)
                opportunities.add(key)
                interval = [json.loads(c["frames"])[j][6] for j in bounds]
            call = checked.get(key)
            close = (key[1], stops[key]) if key in stops else None
            detail = pixel(screen, who, interval, call, close)
            rows.append(
                {
                    "case": name,
                    **detail,
                    "eligible": bool(bounds),
                    "possible": bool(bounds and interval[1] - interval[0] >= 500000),
                    "lateCall": bool(call and call >= interval[1]),
                }
            )
    need(set(calls) <= opportunities and not set(stops) - opportunities)
    return {
        "rows": rows,
        "wakes": requested,
        "batches": sum(bool(r[-1]) for r in run["batches"]),
        "allMessages": len(run["batches"]),
        "closes": len(stops),
        "gateChecks": asks,
        "candidates": len(calls),
        "displayCalls": sum(t is not None for t in checked.values()),
        "publications": gate,
        "bytes": sum(t[4] for t in times.values()),
        "pixels": sum(4 * len(c["capture"]["frames"]) for c in run["cases"]),
        "gateCpuUs": cpu,
        "hostCpuUs": sum(run["hostCpu"].values()),
    }


def export(doc):
    cases = doc["runs"][0]["cases"]
    rows = [r for c in cases for r in json.loads(c["frames"])]
    first = rows[0][6]
    lines = ["ms,watched,other"]
    for row in rows:
        (a, b) = row[3]
        lines.append(f"{(row[6] - first) // 1000},{a or ''},{b or ''}")
    lines.append(f"{(cases[-1]['end'] - first) // 1000},{a},{b}")
    return ("\n".join(lines) + "\n").encode()


def compute():
    need(
        export(load("first"))
        == (ROOT / "examples/renew-quietbell/stream.csv").read_bytes()
    )
    groups = defaultdict(list)
    for mode in PINS:
        doc = load(mode)
        exact(
            {k: v for k, v in doc.items() if k not in ("until", "templates", "runs")},
            {**old.host.EXPECTED, "sessions": 4, "mode": mode},
        )
        need(len(doc["templates"]) == 4)
        for x in doc["templates"]:
            exact(sorted(x.values()), ["blank", "exact", "wrong"])
            need(all(re.fullmatch("[a-f0-9]{64}", k) for k in x))
        for arm, run in zip(
            ARMS if mode == "first" else reversed(ARMS), doc["runs"], strict=True
        ):
            result = inspect(run, arm, doc["until"])
            key = arm[0] if arm[0] != "periodic" else f"timer{arm[1]}-{arm[2]}"
            groups[key].append(result)
    scores = {}
    for name, runs in groups.items():
        totals = {k: sum(r[k] for r in runs) for k in runs[0] if k != "rows"}
        rows = [row for r in runs for row in r["rows"]]
        totals.update(
            {k: sum(r[k] for r in rows) for k in rows[0] if k not in ("case", "lag")}
        )
        visible = [r["lag"] for r in rows if r["lag"] is not None]
        totals["medianFirstUs"] = median(visible) if visible else None
        totals["byRun"] = [sum(r["timely"] for r in trial["rows"]) for trial in runs]
        scores[name] = totals
    return scores


if __name__ == "__main__":
    summary = compute()
    raw = old.lab.canonical(summary)
    if sys.argv[1:] == ["--write"]:
        with OUT.open("xb") as f:
            f.write(raw)
    need(OUT.read_bytes() == raw)
    for arm, r in summary.items():
        print(arm, r["wakes"], r["timely"], r["eligible"], r["residue"])
