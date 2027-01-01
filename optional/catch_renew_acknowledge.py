"""Verify local receiver receipt, response, Dunst state and pixel evidence independently."""

import json
from collections import Counter
from itertools import pairwise

from optional import catch_renew_acknowledge_live as lab
from optional.catch_renew_clear import BINARIES, bounds, key, sha
from optional.catch_renew_takeover import calibration

RESULT_SHA = "d7301ead80dcd15cafcf75e4f1d0eb1f38b360bb860a2489cd2e76cf63ea910d"
POLICIES = ("hold", "retry", "counts", "history", "receipt", "safe")
SCENES = (
    "drop",
    "busy",
    "active",
    "expired",
    "purge",
    "brief",
    "before",
    "after",
    "paused",
    "tight",
    "past",
)
TIMES = {"active": 450, "tight": 1510, "past": 2040}
DROP = ("drop", "busy", "tight", "past")


def need(ok):
    if not ok:
        raise ValueError("Inconsistent acknowledgement evidence")


def decision(policy, tick, stored=None, counts=(0, 0, 0), hist=()):
    if policy == "hold":
        return "hold"
    if policy == "history" and any(app and body for _, app, body in hist):
        return "archived"
    if policy in ("counts", "history") and sum(counts[1:]):
        return "busy"
    if policy in ("receipt", "safe"):
        if stored:
            return "receipt"
        if policy == "safe" and stored == 0:
            return "unknown"
    return "late" if tick >= (1300 if policy == "safe" else 1800) else "notify"


def check_history(history, refs, other=None):
    seen = set()
    for ref, app, body in history:
        need(type(ref) is int and (ref in refs or ref == other) and ref not in seen)
        need(app is (ref in refs) and body is (ref in refs))
        seen.add(ref)


def receivers(r, scene):
    policy = r["policy"]
    ledger = policy in ("receipt", "safe")
    arrived = scene not in DROP
    failed = scene in ("before", "after")
    target = TIMES.get(scene, 1010)
    actors = r["actors"]
    need(len(actors) == len({v[1] for v in actors}) == 4 and policy in POLICIES)
    for index, (role, pid, exit_code, events) in enumerate(actors):
        need(index == role and type(pid) is int and pid > 1)
        need(exit_code == (-9 if index == 1 and failed else 0))
        t = target if index >= 2 else 100
        for name, at, *words in events:
            need(type(at) is int and t <= at < 2180)
            t = words[0] if name in ("notify", "close") else at
            need(type(t) is int and at <= t < 2180)
    first, recv, again, review = [v[3] for v in actors]
    need(len(first) == 1 and first[0][0] == ("send" if arrived else "drop"))
    need([e[0] for e in again] == ["send", "reply"])
    need(first[0][1] < 200 and target <= again[0][1] < target + 100)
    stored = None
    calls = []
    for second, events in enumerate((recv, review)):
        ev = iter(events)

        def take(name, ev=ev):
            e = next(ev, None)
            need(e and e[0] == name)
            return e[1:]

        when, ok = take("receive")
        need(when < (target + 100 if second else 200))
        need(ok == int(second or arrived))
        if not ok:
            need(next(ev, None) is None)
            continue
        if ledger:
            _, state = take("lookup")
            need(state == stored)
        counts = [0, 0, 0]
        archive = []
        if second and policy in ("counts", "history"):
            _, counts, archive = take("check")
            need(
                counts
                == [
                    int(scene == "paused"),
                    int(scene in ("busy", "active")),
                    int(scene == "paused"),
                ]
            )
            check_history(archive, calls)
            need(policy == "history" or not archive)
        action = decision(policy, when, stored, counts, archive) if second else "notify"
        ref = stored if action == "receipt" else 0
        if action == "notify":
            take("permit")
            if ledger:
                stored = 0
            if second or scene != "before":
                at, _, ttl, ref = take("notify")
                need(type(ref) is int and ref > 0)
                need(
                    0
                    < ttl
                    == min(180 if not second and scene == "brief" else 730, 1800 - at)
                )
                calls.append(ref)
            if not second and failed:
                need(take("kill")[1:] == [scene])
                need(next(ev, None) is None)
                continue
            if ledger:
                need(take("saved")[1:] == [ref])
                stored = ref
        at, label, number = take("return" if second else "lost")
        need((label, number) == (action, ref))
        if second:
            need(again[1][2:] == [label, ref] and again[1][1] >= when)
            if ref:
                closed, _, closed_ref = take("close")
                need(1800 <= closed < 1920 and closed_ref == ref)
        need(next(ev, None) is None)
    need(r["stored"] == ([] if stored is None else [stored]))
    check_history(r["history"], calls, r["extra"][2] if scene == "busy" else None)
    if scene == "purge":
        a, b, h = r["extra"]
        need(925 <= a <= b < 1010)
        check_history(h, calls[:1])
    elif scene == "busy":
        a, b, other = r["extra"]
        need(500 <= a <= b < 640 and other > 0 and other not in calls)
    elif scene == "paused":
        a, b = r["extra"]
        need(2060 <= a <= b < 2110)
    else:
        need(r["extra"] is None)
    return {
        "workers": 4,
        "calls": len(calls),
        "rerun": len(calls) > 1,
        "none": not calls,
        "broken": arrived and not failed,
        "kill": failed,
        "drop": not arrived,
        "receipt": action == "receipt",
        "archived": action == "archived",
        "busy": action == "busy",
        "unknown": action == "unknown",
        "late_hold": action == "late",
        "notified": action == "notify",
        "ack": bool(ref),
        "reply_ms": again[1][1] - again[0][1],
    }


def queue(r, scene):
    need(r["ending"] == [0, 0, 0])
    for expected, (start, pause, shown, waiting, end) in zip(
        (55, 300, 640, 950, 1260, 1690, 1880, 2110), r["queue"], strict=True
    ):
        need(expected <= start <= end < expected + 120)
        need(pause == int(scene == "paused" and expected < 2060))
        need(shown in (0, 1) and 0 <= waiting <= 2)
        if pause:
            need(shown == 0)
    return {"pending": r["queue"][-2][3], "late_count": r["queue"][-1][2]}


def pixels(r, mapping, scene):
    times = []
    runs = []
    observed = {}
    counts = Counter()
    previous = None
    for h, ts in r["frames"]:
        need(
            (key(h) or h == "read-gap")
            and h != previous
            and ts
            and all(type(t) is int for t in ts)
        )
        previous = h
        times.extend(ts)
        label = mapping.get(h, "unknown")
        counts[label] += len(ts)
        if not runs or runs[-1][0] != label:
            runs.append((label, []))
        runs[-1][1].extend(ts)
        observed.update(dict.fromkeys(ts, h))
    need(len(times) > 1)
    gaps = [b - a for a, b in pairwise(times)]
    need(min(gaps) > 0)
    last = -10000
    unresolved = 0
    for reads, fixed in r["unstable"]:
        need(len(reads) == 3 and reads[0][2] not in mapping)
        for a, b, h in reads:
            need(last <= a <= b and (h == "read-gap" if b - a > 4 else key(h)))
            last = b
        repair = (
            reads[1][2] == reads[2][2]
            and reads[2][2] in mapping
            and last - reads[0][0] <= 8
        )
        need(repair == fixed)
        _, timestamp, h = reads[2 if fixed else 0]
        need(observed[timestamp] == h)
        unresolved += not repair
    need(unresolved == counts["unknown"])
    valid = (
        not unresolved
        and not counts["wrongA"]
        and not counts["wrongB"]
        and times[0] < 0
        and runs[0][0] == "blank"
        and times[-1] >= (3020 if scene == "paused" else 2180)
        and max(gaps) <= 80
    )
    periods = [ts for k, ts in runs if k == "A"]
    pre = [[t for t in ts if 100 <= t < 1920] for ts in periods]
    pre = [ts for ts in pre if ts]
    spans = [ts[-1] - ts[0] for ts in pre]
    longest = max(spans, default=0)
    after = [t - 1920 for ts in periods for t in ts if t >= 1920]
    early = any(ts[0] < 100 for ts in periods)
    return {
        "invalid": not valid,
        "frames": len(times),
        "gap_ms": max(gaps),
        "first_uncertain": len(r["unstable"]),
        "unresolved": unresolved,
        "other": bool(counts["B"]),
        "wrong": counts["wrongA"] + counts["wrongB"],
        "screen": valid
        and len(periods) == 1
        and longest >= 500
        and not after
        and not early,
        "missing": valid and not pre,
        "short": valid and pre != [] and longest < 500,
        "repeat": valid and len(periods) > 1,
        "late": bool(after),
        "early": early,
        "first_ms": pre[0][0] if pre else None,
        "span_ms": longest,
        "last_after_ms": max(after, default=None),
    }


def audit_row(r, mapping, scene):
    x = receivers(r, scene) | queue(r, scene) | pixels(r, mapping, scene)
    need(not x["other"] or scene == "busy")
    x["success"] = x["screen"] and x["calls"] == 1
    x["strict"] = x["success"] and not x["first_uncertain"]
    x["hidden"] = x["screen"] and x["rerun"]
    x["unseen_receipt"] = x["receipt"] and (x["missing"] or x["short"])
    return x


def summary(rows):
    return {
        "trials": len(rows),
        **{
            k: bounds(x[k] for x in rows)
            if k.endswith("_ms")
            else sum(x[k] for x in rows)
            for k in rows[0]
        },
    }


def reply_kind(row):
    """Classify the reply by matching the numeric token across the original IPC records."""
    first = [e[-1] for e in row["actors"][1][3] if e[0] == "saved"]
    second = [e[-1] for e in row["actors"][3][3] if e[0] == "notify"]
    returned = row["actors"][2][3][-1][3]
    if returned == 0:
        need(not second)
        return "none"
    if returned in first:
        need(not second)
        return "reused"
    need(second == [returned])
    return "new"


def audit(doc):
    names = (
        "optional/catch_renew_acknowledge_live.py",
        "optional/catch_renew_takeover_live.py",
        "optional/catch_renew_overlap_live.py",
        "optional/catch_renew_clear_live.py",
        "optional/native_display.py",
        "research/catch-renew-acknowledge-plan.ko.md",
    )
    need(doc["pins"] == BINARIES | {p: sha((lab.ROOT / p).read_bytes()) for p in names})
    need(
        doc["renderer"].lower() == "dunst"
        and doc["version"]
        and doc["config"] == sha(lab.CONFIG.encode())
    )
    need(len(doc["templates"]) == len(doc["depths"]) == 6)
    for mapping, depths in zip(doc["templates"], doc["depths"], strict=True):
        calibration(mapping, depths)
        need(mapping == doc["templates"][0] and depths == doc["depths"][0])
    replies = {"reused": [], "new": [], "none": []}
    groups = {s: {p: [] for p in POLICIES} for s in SCENES}
    for b, (rotation, scene) in zip(
        doc["blocks"], [(r, s) for r in range(6) for s in SCENES], strict=True
    ):
        need((b["rotation"], b["scene"]) == (rotation, scene) and len(b["rows"]) == 6)
        pids = set()
        for i, row in enumerate(b["rows"]):
            policy = POLICIES[(i + rotation) % 6]
            need(row["policy"] == policy)
            for actor in row["actors"]:
                need(actor[1] not in pids)
                pids.add(actor[1])
            observed = audit_row(row, doc["templates"][i], scene)
            kind = reply_kind(row)
            need(
                (kind == "reused") == observed["receipt"]
                and (kind == "new") == observed["notified"]
            )
            replies[kind].append(observed)
            groups[scene][policy].append(observed)
    return {
        "version": doc["version"],
        "by_reply": {kind: summary(rows) for kind, rows in replies.items()},
        "overall": summary(
            [v for g in groups.values() for rows in g.values() for v in rows]
        ),
        "by_policy": {
            p: summary([v for g in groups.values() for v in g[p]]) for p in POLICIES
        },
        "by_scene": {
            s: {p: summary(rows) for p, rows in g.items()} for s, g in groups.items()
        },
    }


def verify():
    raw = lab.OUT.read_bytes()
    need(sha(raw) == RESULT_SHA)
    return audit(json.loads(raw))


if __name__ == "__main__":
    x = verify()
    print("Dunst", x["version"], x["overall"])
    for k, rows in x["by_reply"].items():
        print(
            "Reply",
            k,
            {
                v: rows[v]
                for v in (
                    "trials",
                    "screen",
                    "success",
                    "short",
                    "missing",
                    "repeat",
                    "invalid",
                )
            },
        )
    for p, rows in x["by_policy"].items():
        print(
            p,
            {
                k: rows[k]
                for k in (
                    "screen",
                    "success",
                    "strict",
                    "calls",
                    "rerun",
                    "repeat",
                    "short",
                    "missing",
                    "late",
                    "invalid",
                    "receipt",
                    "archived",
                )
            },
        )
    print(
        "Joint success / screen success / duplicate dispatch / reappearance / unresolved trial"
    )
    print(*POLICIES)
    for s, group in x["by_scene"].items():
        print(
            s,
            *[
                "/".join(
                    str(row[k])
                    for k in ("success", "screen", "rerun", "repeat", "invalid")
                )
                for row in group.values()
            ],
        )
