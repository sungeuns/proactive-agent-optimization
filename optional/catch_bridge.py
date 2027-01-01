"""Offline frame, local decision and checkout audit for the calendar comparison."""

import base64
import json
import zlib
from collections import Counter

from . import catch_bridge_run as run

api, screen, check = run.device, run.screen, run.check
TARGET = {"late", "expired", "cache", "stuck", "asleep"}
BLOCK = {"pause", "withdraw", "fee", "stock", "reprice"}


def grade(row, first, stop):
    """Compute display time from samples, not from an accepted notification."""
    summary = screen._summary(row["trace"])
    check({k: v for k, v in row.items() if k not in ("trace", "sends")} == summary)
    samples = list(screen._expand(row["trace"]))
    check(samples[0][1] == samples[-1][1] == "blank")
    check(samples[0][2] <= first and samples[-1][0] >= first + 5050)
    check(0 <= row["gap"] <= 100)
    shown = row["runs"] > 0
    valid = (
        row["runs"] == len(row["sends"]) == 1
        and row["wrong"] == 0
        and row["first"] is not None
        and first <= row["first"]
        and row["ms"] >= 3000
        and row["clear"] is not None
        and row["clear"] < stop
    )
    return shown, valid


def replay(name, t, lane, logs, frame):
    kind, mode = run.LABELS[lane]
    first, current = run.boards(name, t)
    state = api.enroll(first, run.SKU, 100000, mode)
    check(len(logs) == (0 if name == "asleep" else 2))
    calls = 0
    sends = []
    for j, log in enumerate(logs):
        initial, actual = run.survey(name, t, j)
        check(current == actual)
        raw = api.render(initial, kind, mode)
        when = log["at"]
        check(
            len(raw) == log["bytes"]
            and (t + j) * 1000 + 100 <= when < (t + j + 1) * 1000
        )
        state, request = api.apply(
            state, "check", {"kind": kind, "body": raw.decode(), "now": when}
        )
        check(log["check"] == request)
        if name == "withdraw" and j == 0:
            check(when <= log["revoke"] < (t + 1) * 1000)
            state, _ = api.apply(state, "stop", {})
        if request["status"] != "check":
            check("quote" not in log and "response" not in log)
            continue
        calls += 1
        q = log["quote"]
        check(q == run.quote(name, actual, q["checked_ms"]))
        check(
            when
            <= q["checked_ms"]
            <= log["confirm"]
            <= log["retryAt"]
            < (t + j + 1) * 1000
        )
        info = {"ticket": request["ticket"], "now": log["confirm"], "quote": q}
        state, r = api.apply(state, "confirm", info)
        check(log["response"] == r)
        info["now"] = log["retryAt"]
        state, retry = api.apply(state, "confirm", info)
        check(log["retry"] == retry and retry["status"] in ("withdrawn", "spent"))
        if r["status"] == "local_card":
            check(r["total"] == 99000 and r["sku"] == "SKU0000")
            if log["id"] is not None:
                sends.append((log["id"], r))
        else:
            check("id" not in log)
    check(len(sends) == len(frame["sends"]))
    for (k, r), (start, i, end) in zip(sends, frame["sends"], strict=True):
        check(
            k == i
            and i > 0
            and r["issued_ms"] <= start <= end
            and start < r["start_before_ms"]
        )
    wanted = (
        name.startswith("new-")
        or name in TARGET
        or name in ("stale-id", "split-id", "both-old")
    )
    show, valid = grade(frame, 1000 * t, current["offers"][0]["end"] * 1000)
    return {
        "wanted": int(wanted),
        "hit": int(valid and wanted),
        "old": int(show and (name.startswith("edit-") or name == "both-wrong")),
        "blocked": int(show and name in BLOCK),
        "badTiming": int(show and not valid),
        "calls": calls,
        "sends": len(sends),
        "shown": int(show),
        "ms": frame["ms"],
        "unknown": frame["unknown"],
        "gap": frame["gap"],
        "wrong": frame["wrong"],
        "samples": frame["samples"],
        "first": frame["first"] - t * 1000 if frame["first"] else None,
        "clear": frame["clear"] - t * 1000 if frame["clear"] else None,
    }


def audit(doc):
    check(doc["sources"] == run.sources())
    check(sorted(doc["templates"].values()) == ["blank", "exact", "wrong"])
    check([w["name"] for w in doc["waves"]] == run.CASES + run.FAULTS)
    table = {}
    for w in doc["waves"]:
        raw = base64.b64decode(w["frames"], validate=True)
        frames = api.read(zlib.decompress(raw))
        check(frames.keys() == w["logs"].keys() == run.LABELS.keys())
        name = w["name"]
        table[name] = {
            k: replay(name, w["t"], k, w["logs"][k], frames[k]) for k in run.LABELS
        }
    return table


def summary(table):
    for lane in run.LABELS:
        c = Counter()
        for case in table.values():
            c.update(
                {
                    k: case[lane][k]
                    for k in (
                        "calls",
                        "hit",
                        "wanted",
                        "old",
                        "blocked",
                        "badTiming",
                        "sends",
                    )
                }
            )
        print(
            lane,
            *[
                c[k]
                for k in (
                    "hit",
                    "wanted",
                    "old",
                    "blocked",
                    "badTiming",
                    "calls",
                    "sends",
                )
            ],
        )
    rows = [r for w in table.values() for r in w.values()]
    print(
        "frames",
        sum(r["samples"] for r in rows),
        "worst gap",
        max(r["gap"] for r in rows),
        "unknown",
        sum(r["unknown"] for r in rows),
        "wrong",
        sum(r["wrong"] for r in rows),
    )
    print(
        "duration", min(r["ms"] for r in rows if r["shown"]), max(r["ms"] for r in rows)
    )


if __name__ == "__main__":
    results = audit(json.loads(run.FILE.read_bytes()))
    for names in (run.CASES, run.FAULTS):
        summary({name: results[name] for name in names})
