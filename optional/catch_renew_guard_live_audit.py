"""Offline evidence audit, including process signals, IPC handoff and XWD frames."""

import json
from collections import Counter

from optional import catch_renew_clear as prior
from optional import catch_renew_guard_live as lab

RESULT_SHA = "8a4bcd89151befb5bae0f2154e99f7377b9b14d27df83d239bcbb0eb02713d35"
EVENTS = {
    "alive": {"agent": ["sent", "close"]},
    "alone": {"agent": ["sent"]},
    "pass": {"agent": ["sent", "pass"], "guard": ["armed", "close"]},
    "gap": {"agent": ["sent", "blocked"], "guard": ["eof"]},
    "owner": {"agent": ["order"], "guard": ["received", "sent", "close"]},
    "freeze": {"agent": ["order"], "guard": ["received", "sent", "close"]},
    "lost": {"agent": ["order"], "guard": ["received", "sent"]},
}


def need(ok):
    if not ok:
        raise ValueError("Inconsistent guard measurement")


def validate_process(r):
    p = r["policy"]
    logs = r["logs"]
    need({role: [item[0] for item in rows] for role, rows in logs.items()} == EVENTS[p])
    events = {k: v for rows in logs.values() for k, *v in rows}
    need(all(type(x) is int and x >= 0 for event in events.values() for x in event))
    a, b, ref, ttl = events["sent"]
    need(lab.ASK <= a <= b < 400 and ttl == lab.END - a and ref > 0)
    if p in lab.OWNER:
        x, y = events["order"]
        (received,) = events["received"]
        need(lab.ASK <= x <= y < 400 and x <= received <= a)
    if p == "pass":
        x, y, n = events["pass"]
        armed, m = events["armed"]
        need(n == m == ref and b <= x <= y < 400 and x <= armed < 400)
    if p == "gap":
        x, n = events["blocked"]
        (eof,) = events["eof"]
        need(n == ref and b <= x < 400 and r["fault"][0][1] <= eof < lab.END)
    expected = (
        []
        if p == "alive"
        else ["agent", "guard"]
        if p in ("freeze", "lost")
        else ["agent"]
    )
    need([fault[0] for fault in r["fault"]] == expected)
    for _, start, done, status in r["fault"]:
        need(400 <= start <= done < 1250 and status == (19 if p == "freeze" else -9))
    if len(r["fault"]) == 2:
        need(r["fault"][0][2] <= r["fault"][1][1])
    need(
        r["exit"]
        == {actor: (-9 if actor in expected and p != "freeze" else 0) for actor in logs}
    )
    need(
        [rec[0] for rec in r["recover"]]
        == (["guard", "agent"] if p == "freeze" else [])
    )
    for _, start, done in r["recover"]:
        need(2100 <= start <= done < lab.STOP)
    if r["recover"]:
        need(r["recover"][0][2] <= r["recover"][1][1])
    close = None
    if "close" in events:
        x, y, n = events["close"]
        need(n == ref and lab.END - lab.GUARD <= x <= y < lab.STOP)
        if p == "freeze":
            need(r["recover"][0][1] <= x)
        close = [x, y]
    return [a, b, ttl], close


def audit_row(r, scene, templates):
    sent, close = validate_process(r)
    for key, goal in (
        ("pause", 1250 if scene == "return" else None),
        ("resume", 1800 if scene != "free" else None),
    ):
        if goal is None:
            need(r[key] is None)
        else:
            a, b = r[key]
            need(goal <= a <= b < goal + 250)
    for goal, (t, paused, shown, queued, end) in zip(
        lab.QUEUE_AT, r["queue"], strict=True
    ):
        need(
            goal <= t <= end < goal + 80
            and all(type(v) is int and v in (0, 1) for v in (paused, shown, queued))
        )
        need(shown + queued <= 1)
        need(
            bool(paused)
            == (scene != "free" and (scene == "late" or goal >= 1320) and goal < 1800)
        )
        if scene == "return":
            need(
                (goal >= 1320 and t >= r["pause"][1])
                or (goal < 1320 and end <= r["pause"][0])
            )
        if scene != "free":
            need(
                (goal >= 1800 and t >= r["resume"][1])
                or (goal < 1800 and end <= r["resume"][0])
            )
    need(r["final"] in ([0, 0, 0], [0, 0, 1], [0, 1, 0]))
    stats = prior.coverage(
        {"sent": sent, "close": close, "frames": r["frames"]}, templates
    )
    # A blank observed *before* closure cannot measure its latency. Count
    # cancellation from a paused, pending queue separately from visible pixels.
    if stats["close_to_blank"] is not None and stats["close_to_blank"] < 0:
        stats["close_to_blank"] = None
    pending, checked = r["queue"][3:5]
    need(pending[-1] < checked[0] and checked[-1] < lab.END)
    withdrawn = bool(
        close
        and pending[1:4] == [1, 0, 1]
        and pending[-1] <= close[0] <= close[1] <= checked[0]
        and checked[1:4] == [1, 0, 0]
    )
    return stats | {
        "called": close is not None,
        "early_close": bool(close and close[1] < lab.END),
        "withdrawn": withdrawn,
        "canceled_unseen": withdrawn and stats["state"] == "missing",
        "queued": r["queue"][4][3],
        "active": r["queue"][4][2],
        "close_at": close[0] if close else None,
    }


def summary(rows):
    return (
        prior.summary(rows)
        | {
            k: sum(r[k] for r in rows)
            for k in (
                "early_close",
                "called",
                "queued",
                "active",
                "withdrawn",
                "canceled_unseen",
            )
        }
        | {"close_at": prior.bounds(r["close_at"] for r in rows)}
    )


def audit(doc):
    # The captured manifest predates the move of this plan away from the
    # shipping experiment. Match its original bytes and path without modifying it.
    recorded = "research/catch-renew-guard-plan.ko.md"
    current = "research/catch-renew-guard-live-plan.ko.md"
    source = "optional/catch_renew_guard_live.py"
    pins = prior.BINARIES | {
        p: prior.sha((lab.ROOT / p).read_bytes())
        for p in (
            "optional/native_display.py",
            "optional/catch_renew_clear_live.py",
        )
    }
    runner = (lab.ROOT / source).read_bytes()
    key = current
    if recorded in doc["pins"]:
        need(runner.count(current.encode()) == 1)
        runner = runner.replace(current.encode(), recorded.encode())
        key = recorded
    pins[key] = prior.sha((lab.ROOT / current).read_bytes())
    pins[source] = prior.sha(runner)
    need(
        doc["pins"] == pins
        and doc["renderer"].lower() == "dunst"
        and bool(doc["version"])
    )
    n = len(lab.POLICIES)
    need(len(doc["templates"]) == n)
    groups = {s: {p: [] for p in lab.POLICIES} for s in lab.SCENES}
    plan = [(i, s) for i in range(n) for s in lab.SCENES]
    signals = Counter()
    for block, (rotation, scene) in zip(doc["blocks"], plan, strict=True):
        need((block["rotation"], block["scene"]) == (rotation, scene))
        need(len(block["rows"]) == n)
        for lane, r in enumerate(block["rows"]):
            p = lab.POLICIES[(lane + rotation) % n]
            need(r["policy"] == p)
            stats = audit_row(r, scene, doc["templates"][lane])
            groups[scene][p].append(stats)
            signals.update("killed" if a[-1] == -9 else "stopped" for a in r["fault"])
            signals["resumed"] += len(r["recover"])
    return {
        "version": doc["version"],
        "signals": dict(signals),
        "overall": summary(
            [
                r
                for choices in groups.values()
                for rows in choices.values()
                for r in rows
            ]
        ),
        "by_scene": {
            scene: {p: summary(rows) for p, rows in choices.items()}
            for scene, choices in groups.items()
        },
        "by_policy": {
            p: summary([r for scene in groups for r in groups[scene][p]])
            for p in lab.POLICIES
        },
    }


def verify():
    raw = lab.OUT.read_bytes()
    need(prior.sha(raw) == RESULT_SHA)
    return audit(json.loads(raw))


if __name__ == "__main__":
    doc = verify()
    print("Dunst", doc["version"], doc["overall"], doc["signals"])
    for scene, choices in doc["by_scene"].items():
        print(scene, {k: r["counts"] for k, r in choices.items()})
    for p, r in doc["by_policy"].items():
        print(
            p,
            r["counts"],
            "post",
            r["post"],
            "queued",
            r["queued"],
            "close_at",
            r["close_at"],
        )
