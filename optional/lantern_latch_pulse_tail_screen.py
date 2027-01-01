"""Audit emitted and missing messages, fresh carts and pixels for matched gaps."""

import gzip
import json
import struct
from collections import Counter
from unittest.mock import patch

from tools.sale_times import unique

from . import lantern_latch_pulse_pace_direct as baseline
from . import lantern_latch_pulse_tail_run as run
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import ROOT, digest, need

s = baseline.s
FILE = ROOT / "results/measured/lantern-latch-pulse-tail-screen.json"
PIN = "0b20cbb40bfdff85345924eebfc7ab7b580b3e7cb07faaa8c133af4f122a4f3c"
ARMS = ("current_html", "history_html", "direct", "tail4")


def read():
    raw = FILE.read_bytes()
    data = json.loads(raw, object_pairs_hook=unique)
    need(digest(raw) == PIN and raw == canonical(data))
    return data


def pending(boards, arm, after):
    n = len(boards)
    if n == 1:
        return {}
    if arm == "current_html":
        return {
            k: {"origin": n, "through": n, "total": boards[-1][k]}
            for k in s.SKUS
            if boards[after - 1][k] > s.CAP >= boards[-1][k]
        }
    depth = {"history_html": n, "direct": 1, "tail4": 4}[arm]
    return {
        k: v
        for k, v in s.pending(boards).items()
        if v["origin"] > max(after, n - depth)
    }


def body(boards, arm, after, heads, changes, at, deadline):
    n = len(boards)
    header = struct.pack(">QQ", at, deadline)
    if arm == "history_html":
        doc = {"v": 1, "series": s.SERIES}
        if n == 1:
            doc.update(head=heads[0], prices=boards[0])
        else:
            doc.update(base=heads[after - 1], steps=changes[after - 1 :])
        raw = s.paths.encode(arm, doc)
        exact(s.paths.decode(arm, raw), doc)
        return header + raw
    if n == 1 or arm != "tail4":
        return baseline.frame(arm, boards, at, deadline)
    book = run.tail.Window(len(s.SKUS), 4)
    for i, prices in enumerate(boards, 1):
        raw = book.push(i, tuple(prices[k] for k in s.SKUS))
    # Reconstruct the sufficient statistics from the active prefix alone.
    reference = {}
    for j, k in enumerate(s.SKUS):
        peaks = []
        for i in range(n - 1, max(n - 5, 0), -1):
            if boards[i - 1][k] > max(b[k] for b in boards[i:]):
                peaks.append((boards[i - 1][k], i))
        if peaks:
            reference[j] = (boards[-1][k], tuple(peaks))
    need(reference == run.tail.decode(n, len(s.SKUS), 4, raw))
    return header + raw if raw else b""


def transfers(step, boards, heads, changes, anchors, counts, blackout):
    n = len(boards)
    _, data, last = step["edit"]
    at = data["at"] // 1000 * 1000
    work = {}
    wire = {}
    for arm in ARMS:
        after = anchors[arm]
        raw = body(boards, arm, after, heads, changes, at, data["until"])
        expected = pending(boards, arm, after)
        if not raw:
            need(not expected)
            continue
        size = len(gzip.compress(raw, compresslevel=6, mtime=0))
        wire[arm] = {"raw": len(raw), "gzip": size, "sha256": digest(raw)}
        cost = min(len(raw), size)
        if n == 1:
            counts[arm]["initial"] += cost
        else:
            counts[arm].update(
                body=cost, messages=1, dropped=int(blackout), with64=cost + 64
            )
        if blackout:
            continue
        record = step["sync"][arm]
        s.clock(last, record["start"], record["end"])
        last = record["end"]
        work[arm] = expected
        exact(
            record,
            {
                "start": record["start"],
                "end": last,
                "reply": s.answer("updated" if after else "enrolled", n, expected),
            },
        )
        anchors[arm] = n
    exact(step["wire"], wire)
    exact(sorted(step["sync"]), sorted(work))
    return last, work


def observe(
    step,
    t,
    index,
    arm,
    work,
    live,
    fault,
    ready,
    fresh,
    ids,
    eligible,
    seen,
    count,
    deadlines,
    durations,
):
    panel = step["screens"][arm]
    exact(panel["screen"], (index + ARMS.index(arm)) % 4)
    samples = panel["samples"]
    need(type(samples) is list and len(samples) > 0)
    s.clock(ready, samples[0][0], samples[0][2])
    count["frames"] += len(samples)
    count["calls"] += len(panel["notify"])
    deadline = step["deadline"]
    if arm in work:
        exact(sorted(panel), sorted(["screen", "notify", "samples", "first", "retry"]))
        need(samples[0][2] <= panel["first"][0])
        cards = s.submissions(
            panel, work[arm], t, live, fault, ready, fresh, deadline, ids
        )
        spans, gap, unknown = s.periods(
            samples, panel["first"][0], panel["retry"][0], live
        )
        count["unknown"] += unknown
    else:
        exact(sorted(panel), sorted(["screen", "notify", "samples"]))
        exact(panel["notify"], [])
        need(samples[-1][0] - samples[0][2] >= 200)
        end = prev = samples[0][0]
        gap = unknown = 0
        for a, label, b in samples:
            s.clock(end, a, b)
            exact(label, "blank")
            gap = max(gap, b - prev)
            end, prev = b, a
        spans = {k: [] for k in s.SKUS}
        cards = {}
        count["empty_samples"] += len(samples)
    for k in s.SKUS:
        verdict = s.score(spans[k], deadline, k in eligible, k in cards, unknown)
        for field in (
            "appearances",
            "duplicates",
            "wrong",
            "unwanted",
            "unrequested",
            "short",
            "late",
            "silent",
            "controls",
        ):
            count[field] += verdict[field]
        if verdict["single"]:
            token = (k, eligible[k])
            need(token not in seen and k in cards)
            seen.add(token)
            count["single"] += 1
            count["correct_start"] += int(cards[k] == eligible[k])
            count["original_deadline"] += int(
                spans[k][0]["cleared"] < deadlines[eligible[k] - 1]
            )
        durations.extend(v["ms"] for v in spans[k])
    need(gap <= 100)
    return samples[-1][2], gap


def grade(doc):
    exact(sorted(doc), ["after", "before", "cases", "sources", "templates"])
    exact(run.ARMS, ARMS)
    exact(run.SKUS, s.SKUS)
    exact(run.SERIES, s.SERIES)
    exact(run.CAPS, dict.fromkeys(s.SKUS, s.CAP))
    exact(run.old.gate.WINDOW, 1600)
    exact(run.old.gate.MARGIN, 700)
    exact(doc["sources"], run.sources())
    exact(doc["before"], {"orders": 0, "sessions": doc["before"]["sessions"]})
    s.clock(doc["before"]["sessions"])
    exact(doc["after"], doc["before"])
    exact(len(doc["templates"]), 4)
    for template in doc["templates"]:
        exact(sorted(template.values()), sorted([*run.old.PANELS, "blank"]))
        need(all(len(k) == 64 and bytes.fromhex(k).hex() == k for k in template))
    results = {}
    ids = set()
    durations = []
    last = gap = states = carts = blackouts = 0
    for index, (row, (name, scenario, omit, problem)) in enumerate(
        zip(doc["cases"], run.CASES, strict=True)
    ):
        exact(row["case"], name)
        exact(sorted(row), ["case", "steps"])
        local = {arm: Counter() for arm in ARMS}
        seen = {arm: set() for arm in ARMS}
        eligible = set()
        reachable = set()
        boards, deadlines, heads, changes = [], [], [], []
        anchors = dict.fromkeys(ARMS, 0)
        for t, (step, totals) in enumerate(zip(row["steps"], scenario, strict=True), 1):
            states += 1
            blackouts += int(t in omit)
            fault = problem if t == len(scenario) else "none"
            keys = {"edit", "publication", "wire", "sync"}
            if t > 1:
                keys.update(("deadline", "screens", "carts"))
            if fault in ("stock", "price"):
                keys.add("override")
            if fault == "withdraw":
                keys.add("withdraw")
            exact(sorted(step), sorted(keys))
            data = s.edit(step["edit"], last, totals)
            boards.append(dict(zip(s.SKUS, totals, strict=True)))
            deadlines.append(data["until"])
            baseline.prior.check_publication(
                step, data["at"] // 1000 * 1000, boards, heads, changes
            )
            last, work = transfers(
                step, boards, heads, changes, anchors, local, t in omit
            )
            if t == 1:
                continue
            exact(step["deadline"], data["until"])
            exact(sorted(step["screens"]), sorted(ARMS))
            with patch.object(s, "ARMS", ARMS):
                live, fresh, ready = s.carts(
                    step | {"steps": [step]}, boards, fault, last
                )
            carts += len(live)
            active = {
                k: value["origin"]
                for k, value in s.pending(boards).items()
                if fault not in ("denied", "withdraw", "expired")
                and live[k] == value["total"]
            }
            eligible.update(active.items())
            if t not in omit:
                reachable.update(active.items())
            for arm in ARMS:
                stop, interval = observe(
                    step,
                    t,
                    index,
                    arm,
                    work,
                    live,
                    fault,
                    ready,
                    fresh,
                    ids,
                    active,
                    seen[arm],
                    local[arm],
                    deadlines,
                    durations,
                )
                gap = max(gap, interval)
                last = max(last, stop)
        for arm in ARMS:
            need(
                seen[arm] <= reachable <= eligible
                and local[arm]["single"] == len(seen[arm])
            )
            local[arm].update(
                eligible=len(eligible),
                reachable=len(reachable),
                missed=len(eligible - seen[arm]),
            )
        results[name] = local
    return {
        "states": states,
        "carts": carts,
        "blackouts": blackouts,
        "max_gap": gap,
        "calls": len(ids),
        "duration": [min(durations), max(durations)] if durations else [],
        "arms": {
            arm: sum((x[arm] for x in results.values()), Counter()) for arm in ARMS
        },
        "cases": results,
    }


if __name__ == "__main__":
    print(
        json.dumps(
            {k: v for k, v in grade(read()).items() if k != "cases"}, sort_keys=True
        )
    )
