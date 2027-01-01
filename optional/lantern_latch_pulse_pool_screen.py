"""Grade the four isolated panels using independently reconstructed records."""

import gzip
import json
from collections import Counter
from unittest.mock import patch

from tools import lantern_latch_pulse_history as history

from . import lantern_latch_pulse_pool_audit as audit
from . import lantern_latch_pulse_pool_repeat as follow
from . import lantern_latch_pulse_pool_screen_run as run
from . import lantern_latch_pulse_screen_trial as s
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import ROOT, digest, need

FILE = ROOT / "results/measured/lantern-latch-pulse-pool-screen.json"
PIN = "3813412eec15366f0f128da7b7c32015e1d40f15a8a9dc7c940d74124b435c4c"
ARMS = ("current_html", "history_html", "fixed", "shared")


EXTRA = FILE.with_name("lantern-latch-pulse-pool-repeat.json")
REPEAT_PIN = "105951d775f12aad775a194fab2560023764601b39ec7f418af31c7631a1be85"


def read(repeat=False):
    raw = (EXTRA if repeat else FILE).read_bytes()
    exact(digest(raw), REPEAT_PIN if repeat else PIN)
    doc = json.loads(raw)
    exact(raw.decode(), canonical(doc).decode())
    return doc


def snapshot(arm, boards, raws):
    rows = [[b[k] for b in boards] for k in s.SKUS]
    indices, cuts, _ = audit.reconstruct(rows, arm == "shared", run.SLOTS)
    result = [
        [c + 1, [[v[t], t + 1] for t in reversed(order)]]
        for c, v, order in zip(cuts, rows, indices, strict=True)
    ]
    args = {"series": s.SERIES, "policy": arm, "slots": run.SLOTS}
    anchor = history.publish(raws[:1], **args)
    if len(boards) == 1:
        body = anchor
        held = []
        tasks = {}
    else:
        body = history.publish(raws[1:], previous=anchor, **args)
        assessed = [
            audit.inspect(line, idx, c, s.CAP, 1)
            for line, idx, c in zip(rows, indices, cuts, strict=True)
        ]
        held = [k for k, r in zip(s.SKUS, assessed, strict=True) if r["unknown"]]
        truth = s.pending(boards)
        tasks = {
            k: truth[k] for k, r in zip(s.SKUS, assessed, strict=True) if r["exact"]
        }
    doc = history.inspect(body)
    exact(doc["prices"], boards[-1])
    exact(doc["history"], result)
    return body, held, tasks


def verify_publication(row, schedule, last):
    raws = [run.csv(step["edit"][1]) for step in row["steps"]]

    def transfers(records, earliest, boards, full):
        exact(sorted(records), sorted(ARMS))
        n = len(boards)
        for arm in ARMS:
            measured = records[arm]
            if arm.endswith("_html"):
                doc = full if arm == "history_html" else boards[-1]
                raw = s.paths.encode(arm, doc)
                exact(s.paths.decode(arm, raw), doc)
                pending = s.pending(boards, arm == "current_html")
                held = []
            else:
                raw, held, pending = snapshot(arm, boards, raws[:n])
            start, fetched, end = (measured[key] for key in ("start", "fetched", "end"))
            s.clock(earliest, start, fetched, end)
            exact(
                measured,
                {
                    "start": start,
                    "fetched": fetched,
                    "end": end,
                    "raw": len(raw),
                    "gzip": len(gzip.compress(raw, compresslevel=6, mtime=0)),
                    "sha256": digest(raw),
                    "answer": s.answer("enrolled" if n == 1 else "updated", n, pending),
                    "unknown": held,
                },
            )
            earliest = end
        return earliest

    with patch.object(s, "transfers", transfers):
        return s.publication(row, schedule, last)


def grade(doc, repeat=False):
    if repeat:
        with follow.expanded():
            return _grade(doc, 8)
    return _grade(doc, 4)


def _grade(doc, slots):
    exact(run.ARMS, ARMS)
    exact(run.SLOTS, slots)
    exact(run.SKUS, s.SKUS)
    exact(run.SERIES, s.SERIES)
    exact(run.CAPS, dict.fromkeys(s.SKUS, s.CAP))
    exact(doc["sources"], run.sources())
    exact(run.old.gate.WINDOW, 1600)
    exact(run.old.gate.MARGIN, 700)
    exact(doc["before"], {"orders": 0, "sessions": doc["before"]["sessions"]})
    s.clock(doc["before"]["sessions"])
    exact(doc["after"], doc["before"])
    exact(len(doc["templates"]), 4)
    for template in doc["templates"]:
        exact(sorted(template.values()), sorted([*run.PANELS, "blank"]))
        need(all(len(k) == 64 and bytes.fromhex(k).hex() == k for k in template))
    totals = {k: Counter() for k in ARMS}
    by_case = {}
    ids = set()
    gap = last = states = 0
    visible = []
    for i, (row, (name, schedule, fault)) in enumerate(
        zip(doc["rows"], run.CASES, strict=True)
    ):
        exact(row["case"], name)
        exact(sorted(row["arms"]), sorted(ARMS))
        boards, early = verify_publication(row, schedule, last)
        states += len(boards)
        with patch.object(s, "ARMS", ARMS):
            live, fresh, ready = s.carts(row, boards, fault, early)
        truth = s.pending(boards)
        deadline = row["deadline"]
        first = min(r["first"][0] for r in row["arms"].values())
        retry = max(r["retry"][0] for r in row["arms"].values())
        by_case[name] = {}
        for j, arm in enumerate(ARMS):
            frame = row["arms"][arm]
            exact(frame["screen"], (i + j) % 4)
            steps = frame["samples"]
            s.clock(ready, steps[0][0], steps[0][2], first)
            need(steps[-1][0] >= retry + 780)
            pending = row["sync"][arm]["answer"]["pending"]
            cards = s.submissions(
                frame, pending, len(boards), live, fault, ready, fresh, deadline, ids
            )
            spans, interval, unknown = s.periods(
                steps, frame["first"][0], frame["retry"][0], live
            )
            gap = max(gap, interval)
            last = max(last, steps[-1][2], frame["retry"][2])
            count = Counter(
                candidates=len(pending),
                holds=len(row["sync"][arm]["unknown"]),
                notification_calls=len(frame["notify"]),
                frames=len(steps),
                unknown_frames=unknown,
                gzip=sum(row[key][arm]["gzip"] for key in ("sync", "init")),
                raw=sum(row[key][arm]["raw"] for key in ("sync", "init")),
            )
            for k in s.SKUS:
                eligible = (
                    k in truth
                    and fault not in ("denied", "expired", "withdraw")
                    and live[k] == truth[k]["total"]
                )
                grade = s.score(spans[k], deadline, eligible, k in cards, unknown)
                count.update(grade)
                count["single_origin"] += int(
                    grade["single"] and cards.get(k) == truth[k]["origin"]
                )
                visible.extend(evt["ms"] for evt in spans[k])
            totals[arm].update(count)
            by_case[name][arm] = count
    return {
        "arms": totals,
        "states": states,
        "carts": len(run.CASES) * 2,
        "calls": len(ids),
        "max_gap": gap,
        "duration": [min(visible), max(visible)] if visible else [],
        "cases": by_case,
    }


def split(stats, extra=False):
    new = {entry[0] for entry in follow.EXTRA}
    return {
        arm: sum(
            (
                row[arm]
                for name, row in stats["cases"].items()
                if (name in new) == extra
            ),
            Counter(),
        )
        for arm in ARMS
    }


if __name__ == "__main__":
    for again in (False, True):
        stats = grade(read(again), again)
        print(
            json.dumps(
                {
                    "matched": split(stats),
                    "longer": split(stats, True),
                    "gap": stats["max_gap"],
                    "duration": stats["duration"],
                },
                sort_keys=True,
            )
        )
