"""Independent check of one-read schedules, price windows and virtual displays."""

import gzip
import json
from collections import Counter
from unittest.mock import patch

from tools.sale_times import unique

from . import lantern_latch_pulse_pace_screen_run as run
from . import lantern_latch_pulse_screen_trial as s
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import ROOT, digest, need

FILE = ROOT / "results/measured/lantern-latch-pulse-pace-screen.json"
PIN = "5f91fb525c257fadeb3e57959ec9cf457c3522f663149ddfbdd7ddd6e0cf0dad"
ARMS = ("current_html", "history_html", "bell", "range")


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    need(digest(raw) == PIN and raw == canonical(doc))
    return doc


def visits(scenario):
    # Derive read times from the observed prices, independently of both the
    # serialized signal and private quota implementation.
    times = dict.fromkeys(ARMS, 4)
    for t in range(2, 5):
        for a, b in zip(scenario[t - 2], scenario[t - 1], strict=True):
            if a > b:
                times["bell"] = min(t, times["bell"])
            if a > s.CAP >= b:
                times["range"] = min(t, times["range"])
    return times


def check_publication(step, at, boards, heads, changes):
    t = len(boards)
    board = boards[-1]
    head = run.p.checkpoint(s.SERIES, t, at, board)
    meta = {"v": 1, "series": s.SERIES}
    if t == 1:
        doc = meta | {"head": head, "prices": board}
        exact(step["publication"], doc)
    else:
        need(heads[-1][1] < at)
        old = boards[-2]
        delta = [
            [sku, old[sku], board[sku]] for sku in s.SKUS if old[sku] != board[sku]
        ]
        event = [t, at, delta, head[2]]
        exact(step["publication"], meta | {"base": heads[-1], "steps": [event]})
        changes.append(event)
        doc = meta | {"base": heads[0], "steps": changes}
    heads.append(head)
    return doc


def current_only(arm):
    return arm == "current_html" or arm.endswith("_current")


def transfers(step, first, schedule, boards, doc, totals, *, hints=True):
    t = len(boards)
    chosen = [arm for arm in totals if t == 1 or schedule[arm] == t]
    exact(sorted(step["sync"]), sorted(chosen))
    if t > 1 and hints:
        exact(sorted(step["hints"]), ["bell", "range"])
        for arm in ("bell", "range"):
            packet = run.pace.hint.encode(
                arm,
                t,
                *[
                    tuple(b[k] for k in s.SKUS)
                    for b in (boards[0], boards[-2], boards[-1])
                ],
            )
            exact(step["hints"][arm], packet.hex())
            totals[arm]["hint_bytes"] += len(packet)
            totals[arm]["signals"] += int(bool(packet))
    for arm in chosen:
        current = current_only(arm)
        kind = "current_html" if current else "history_html"
        body = s.paths.encode(kind, boards[-1] if current else doc)
        entry = step["sync"][arm]
        s.clock(first, entry["start"], entry["end"])
        first = entry["end"]
        expected = s.answer(
            "enrolled" if t == 1 else "updated", t, s.pending(boards, current)
        )
        size = len(gzip.compress(body, compresslevel=6, mtime=0))
        exact(
            entry,
            {
                "start": entry["start"],
                "end": first,
                "raw": len(body),
                "gzip": size,
                "sha256": digest(body),
                "reply": expected,
            },
        )
        totals[arm].update(reads=int(t > 1), gzip=size)
    return first


def exposures(
    step,
    location,
    ready,
    fresh,
    live,
    fault,
    boards,
    ids,
    active,
    seen,
    totals,
    durations,
):
    t = len(boards)
    deadline = step["deadline"]
    exact(sorted(step["screens"]), sorted(totals))
    end = gap = 0
    for j, arm in enumerate(totals):
        panel = step["screens"][arm]
        exact(panel["screen"], (location + j) % 4)
        samples = panel["samples"]
        s.clock(ready, samples[0][0], samples[0][2])
        end = max(end, samples[-1][2])
        row = totals[arm]
        row["frames"] += len(samples)
        row["calls"] += len(panel["notify"])
        read_now = arm in step["sync"]
        keys = {"screen", "samples", "notify"}
        if read_now:
            keys.update(("first", "retry"))
        exact(sorted(panel), sorted(keys))
        if read_now:
            work = s.pending(boards, current_only(arm))
            need(samples[0][2] <= panel["first"][0])
            cards = s.submissions(
                panel, work, t, live, fault, ready, fresh, deadline, ids
            )
            spans, interval, unknown = s.periods(
                samples, panel["first"][0], panel["retry"][0], live
            )
            gap = max(gap, interval)
            row["unknown"] += unknown
        else:
            exact(panel["notify"], [])
            need(samples[-1][0] - samples[0][2] >= 200)
            before = prev = samples[0][0]
            for a, label, b in samples:
                s.clock(before, a, b)
                exact(label, "blank")
                gap = max(gap, b - prev)
                before, prev = b, a
            spans = {sku: [] for sku in s.SKUS}
            cards = {}
            unknown = 0
        for sku in s.SKUS:
            eligible = sku in active
            count = s.score(spans[sku], deadline, eligible, sku in cards, unknown)
            for k in (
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
                row[k] += count[k]
            if count["single"]:
                token = (sku, active[sku])
                need(token not in seen[arm] and sku in cards)
                seen[arm].add(token)
                row["single"] += 1
                row["correct_start"] += int(cards[sku] == active[sku])
            durations.extend(x["ms"] for x in spans[sku])
    need(gap <= 100)
    return end, gap


def grade(doc, *, source=run, arms=ARMS, clock=None):
    exact(sorted(doc), ["after", "before", "cases", "sources", "templates"])
    exact(source.ARMS, arms)
    exact(source.SKUS, s.SKUS)
    exact(source.SERIES, s.SERIES)
    exact(source.CAPS, dict.fromkeys(s.SKUS, s.CAP))
    exact(source.old.gate.WINDOW, 1600)
    exact(source.old.gate.MARGIN, 700)
    exact(doc["sources"], source.sources())
    exact(doc["before"], {"orders": 0, "sessions": doc["before"]["sessions"]})
    s.clock(doc["before"]["sessions"])
    exact(doc["before"], doc["after"])
    exact(len(doc["templates"]), 4)
    for template in doc["templates"]:
        exact(sorted(template.values()), sorted([*source.old.PANELS, "blank"]))
        need(all(len(k) == 64 and bytes.fromhex(k).hex() == k for k in template))
    ids = set()
    durations = []
    results = {}
    last = gap = carts = states = 0
    for i, (row, (name, scenario, problem)) in enumerate(
        zip(doc["cases"], source.CASES, strict=True)
    ):
        exact(row["case"], name)
        if clock is None:
            exact(sorted(row), ["case", "steps"])
            times = visits(scenario)
        else:
            exact(sorted(row), ["advice", "case", "steps"])
            times = clock(name, row["advice"])
        local = {arm: Counter() for arm in arms}
        seen = {arm: set() for arm in arms}
        boards, heads, changes = [], [], []
        eligible = set()
        for t, (step, totals) in enumerate(zip(row["steps"], scenario, strict=True), 1):
            states += 1
            fault = problem if t == 4 else "none"
            keys = {"edit", "publication", "sync"}
            if t != 1:
                keys.update(("deadline", "screens", "carts"))
                if clock is None:
                    keys.add("hints")
            if fault in ("price", "stock"):
                keys.add("override")
            if fault == "withdraw":
                keys.add("withdraw")
            exact(sorted(step), sorted(keys))
            data = s.edit(step["edit"], last, totals)
            boards.append(dict(zip(s.SKUS, totals, strict=True)))
            public = check_publication(
                step, data["at"] // 1000 * 1000, boards, heads, changes
            )
            last = transfers(
                step, step["edit"][2], times, boards, public, local, hints=clock is None
            )
            if t == 1:
                continue
            exact(step["deadline"], data["until"])
            with patch.object(s, "ARMS", arms):
                live, fresh, ready = s.carts(
                    step | {"steps": [step]}, boards, fault, last, last_read=times
                )
            carts += len(live)
            active = {
                k: entry["origin"]
                for k, entry in s.pending(boards).items()
                if fault not in ("withdraw", "expired", "denied")
                and live[k] == entry["total"]
            }
            eligible.update(active.items())
            last, interval = exposures(
                step,
                i,
                ready,
                fresh,
                live,
                fault,
                boards,
                ids,
                active,
                seen,
                local,
                durations,
            )
            gap = max(gap, interval)
        for arm, row_counts in local.items():
            need(seen[arm] <= eligible and row_counts["reads"] == 1)
            row_counts.update(eligible=len(eligible), missed=len(eligible - seen[arm]))
        results[name] = {"visits": times, "arms": local}
    totals = {
        arm: sum((c["arms"][arm] for c in results.values()), Counter()) for arm in arms
    }
    return {
        "states": states,
        "carts": carts,
        "max_gap": gap,
        "calls": len(ids),
        "duration": [min(durations), max(durations)] if durations else [],
        "arms": totals,
        "cases": results,
    }


if __name__ == "__main__":
    print(
        json.dumps(
            {k: v for k, v in grade(read()).items() if k != "cases"}, sort_keys=True
        )
    )
