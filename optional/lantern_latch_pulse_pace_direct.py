"""Verify fresh one-frame cart checks separately from the four-read benchmark."""

import gzip
import json
import struct
from collections import Counter
from unittest.mock import patch

from tools.sale_times import unique

from . import lantern_latch_pulse_pace_direct_run as run
from . import lantern_latch_pulse_pace_screen as prior
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import ROOT, digest, need

s = prior.s
FILE = ROOT / "results/measured/lantern-latch-pulse-pace-direct.json"
PIN = "40f788f1755f76efe1505c9ce9a769d1a605f04178745065f478e7b8e1886b0d"
ARMS = ("current_html", "current_json", "compact", "direct")


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    need(digest(raw) == PIN and raw == canonical(doc))
    return doc


def pending(boards, current=False):
    # The two snapshots here are consecutive, including for the HTML control.
    n = len(boards)
    if n < 2:
        return {}
    return {
        k: {"origin": n, "through": n, "total": boards[-1][k]}
        for k in s.SKUS
        if boards[-1][k] <= s.CAP < boards[-2][k]
    }


def frame(arm, boards, at, deadline):
    t = len(boards)
    current = boards[-1]
    header = struct.pack(">QQ", at, deadline)
    if arm.startswith("current_"):
        payload = s.paths.encode(arm, current)
        exact(s.paths.decode(arm, payload), current)
    elif arm == "compact" or t == 1:
        payload = run.sparse.totals(t, tuple(current[k] for k in s.SKUS))
        exact(run.sparse.unpack(t, s.SKUS, payload), current)
    else:
        previous = boards[-2]
        now = tuple(current[k] for k in s.SKUS)
        then = tuple(previous[k] for k in s.SKUS)
        payload = run.sparse.hint.encode("range", t, then, then, now)
        if not any(a < b for a, b in zip(now, then, strict=True)):
            need(not payload and not pending(boards))
            return b""
        exact(
            run.sparse.candidates(s.SKUS, run.CAPS, t, header + payload),
            (at, deadline, pending(boards)),
        )
    return header + payload


def transfers(step, boards, totals):
    t = len(boards)
    _, data, earliest = step["edit"]
    selected = []
    for arm in ARMS:
        raw = frame(arm, boards, data["at"] // 1000 * 1000, data["until"])
        if not raw:
            continue
        selected.append(arm)
        entry = step["sync"][arm]
        s.clock(earliest, entry["start"], entry["end"])
        earliest = entry["end"]
        size = len(gzip.compress(raw, compresslevel=6, mtime=0))
        expected = s.answer("enrolled" if t == 1 else "updated", t, pending(boards))
        exact(
            entry,
            {
                "start": entry["start"],
                "end": earliest,
                "raw": len(raw),
                "gzip": size,
                "sha256": digest(raw),
                "reply": expected,
            },
        )
        cost = min(size, len(raw))
        if t == 1:
            totals[arm]["initial"] += cost
        else:
            totals[arm].update(
                messages=1,
                raw=len(raw),
                body=cost,
                with64=cost + 64,
                candidates=len(pending(boards)),
            )
    exact(sorted(step["sync"]), sorted(selected))
    return earliest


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
    last = gap = states = carts = 0
    for i, (row, (name, scenario, problem)) in enumerate(
        zip(doc["cases"], run.once.CASES, strict=True)
    ):
        exact(row["case"], name)
        exact(sorted(row), ["case", "steps"])
        local = {arm: Counter() for arm in ARMS}
        seen = {arm: set() for arm in ARMS}
        eligible = set()
        boards = []
        for t, (step, totals) in enumerate(zip(row["steps"], scenario, strict=True), 1):
            states += 1
            keys = {"edit", "sync"}
            fault = problem if t == 4 else "none"
            if t > 1:
                keys.update(("deadline", "screens", "carts"))
            if fault in ("stock", "price"):
                keys.add("override")
            if fault == "withdraw":
                keys.add("withdraw")
            exact(sorted(step), sorted(keys))
            data = s.edit(step["edit"], last, totals)
            boards.append(dict(zip(s.SKUS, totals, strict=True)))
            last = transfers(step, boards, local)
            if t == 1:
                continue
            exact(step["deadline"], data["until"])
            with patch.object(s, "ARMS", ARMS):
                live, fresh, ready = s.carts(
                    step | {"steps": [step]}, boards, fault, last
                )
            carts += len(live)
            active = {
                k: item["origin"]
                for k, item in s.pending(boards).items()
                if fault not in ("denied", "withdraw", "expired")
                and live[k] == item["total"]
            }
            eligible.update(active.items())
            with patch.object(prior, "ARMS", ARMS), patch.object(s, "pending", pending):
                last, interval = prior.exposures(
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
        results[name] = local
        for k in ARMS:
            need(seen[k] <= eligible and local[k]["single"] == len(seen[k]))
            local[k].update(eligible=len(eligible), missed=len(eligible - seen[k]))
    totals = {
        arm: sum((rows[arm] for rows in results.values()), Counter()) for arm in ARMS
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
