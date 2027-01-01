"""Offline replay of co-hosted receipt, socket, process, Dunst and XWD evidence."""

import json
from bisect import bisect_left
from collections import Counter
from itertools import pairwise

from optional import catch_renew_lease_live as lab
from optional.catch_renew_clear import BINARIES, bounds, key, sha

RESULT_SHA = "08e710fe4ede6a835122c953cc8953972b521e34a6b4b784acfdfa23d54a3626"
POLICIES = ("push", "poll", "withdraw", "long", "brief", "guard")
SCENES = (
    "stable",
    "online",
    "lost",
    "disconnect",
    "silent",
    "sold",
    "dead",
    "parked",
    "same",
    "late",
)
KILLS = {"dead", "parked"}
EOF = {"disconnect", "same", "late"}
MUTE = {"silent", "sold"}
CONSTANT = {"stable", "same"}


def need(v):
    if not v:
        raise ValueError("Inconsistent offline lease evidence")


def expected(scene, t):
    if t < 900 or scene in CONSTANT:
        return [1, 100000, 10000, 0, 1, 90000]
    if scene == "sold":
        return [2, 100000, 10000, 5000, 0, None]
    return [2, 100000, 10000, 5000, 1, 95000]


def check_events(row, scene):
    change = scene in KILLS | EOF | MUTE
    actions = {"open": 100}
    if scene == "online":
        actions["notice"] = 900
    if scene == "parked":
        actions["pause"] = 750
    if change:
        actions["kill" if scene in KILLS else "eof" if scene in EOF else "mute"] = 810
        if scene == "parked":
            actions["release"] = 1450
        actions["restore"] = 2450 if scene == "late" else 1700
    times = {}
    for (name, a, b), (kind, t) in zip(row["events"], actions.items(), strict=True):
        need(name == kind and t <= a <= b < t + 90)
        times[name] = a
    for (a, paused, shown, waiting, b), t in zip(
        row["queue"],
        (330, 755, 1020, 1230, 1390, 1570, 1940, 2620, 2850, 2990),
        strict=True,
    ):
        need(
            t <= a <= b < t + 100
            and paused in (0, 1)
            and shown in (0, 1)
            and 0 <= waiting <= 2
        )
        if scene != "parked" or t not in (755,):
            need(paused == int(scene == "parked" and 750 <= t < 1450))
        if paused:
            need(shown == 0)
    need(row["ending"] == [0, 0, 0])
    return times


def transport(row, scene):
    times = check_events(row, scene)
    p = row["policy"]
    roles = [0] + ([1] if scene in KILLS else []) + ([2] if p == "guard" else [])
    queries = []
    answers = {}
    timeout = set()
    changes = []
    triggered = 0
    interval = 600 if p == "long" else 300
    for (who, pid, status, log), role in zip(row["actors"], roles, strict=True):
        need(who == role and type(pid) is int and pid > 1)
        need(status == (-9 if role == 0 and scene in KILLS else 0))
        tags = [x[0] for x in log]
        if role == 2:
            need(all(event[0] == "close" and event[-1] == "timer" for event in log))
        else:
            need(tags.count("open") == 1 + int(scene in EOF | MUTE))
            need(tags.count("eof") == int(scene in EOF))
            need(tags.count("change") == int(scene == "online"))
            need(tags[:2] == ["open", "get"])
        previous = 0
        request = None
        answered = None
        for i, e in enumerate(log):
            kind, t = e[:2]
            need(type(t) is int and previous <= t < 2900)
            previous = e[2] if kind in ("show", "close") else t
            need(type(previous) is int and t <= previous < 2900)
            if kind in ("open", "change", "eof"):
                k = (
                    "notice"
                    if kind == "change"
                    else "restore"
                    if kind == "open" and (i or role)
                    else kind
                )
                need(times[k] <= t < times[k] + 85)
                if kind != "eof":
                    need(
                        log[i + 1][0] == "get"
                        and log[i + 1][2] == ("notice" if kind == "change" else "open")
                    )
            elif kind == "get":
                cause = e[2]
                if cause == "poll":
                    need(
                        p != "push"
                        and request is not None
                        and interval <= t - request < interval + 85
                    )
                else:
                    need(
                        cause in ("open", "notice")
                        and tags[i - 1] == ("change" if cause == "notice" else "open")
                    )
                request = t
                queries.append([t, cause])
            elif kind == "timeout":
                need(
                    e[2] == request
                    and request + 100 <= t < request + 175
                    and request not in timeout
                )
                timeout.add(request)
            elif kind == "answer":
                _, _, source, start, terms = e
                need(
                    start == request
                    and start <= source <= t < start + 100
                    and start not in answers
                )
                need(terms == expected(scene, source))
                answers[start] = (source, terms)
                answered = source
                if terms[5] is None:
                    changes.append([t, "stock"])
                else:
                    need(log[i + 1][0] in ("show", "keep"))
            elif kind == "show":
                _, _, _, label, ref, result, source, expires = e
                need(
                    answered == source
                    and tags[i - 1] == "answer"
                    and type(result) is int
                    and result > 0
                )
                need(label == ("old" if expected(scene, source)[0] == 1 else "new"))
                need(
                    expires
                    == min(
                        2780,
                        source + {"brief": 400, "guard": 400, "long": 700}.get(p, 2780),
                    )
                    and source <= t < expires
                )
                changes.append([t, "show", ref, result, source, expires])
            elif kind == "keep":
                need(p in ("push", "poll", "withdraw") and tags[i - 1] == "answer")
                need(e[3] == expected(scene, answered)[0])
                changes.append([t, "keep", *e[2:]])
            elif kind == "close":
                _, _, _, ref, reason = e
                need(type(ref) is int and ref > 0)
                if reason == "timer":
                    need(role == 2)
                elif reason == "end":
                    need(t >= 2780)
                elif reason == "sold":
                    need(scene == "sold" and tags[i - 1] == "answer")
                elif reason in ("timeout", "disconnect"):
                    need(
                        p == "withdraw"
                        and tags[i - 1] == ("timeout" if reason == "timeout" else "eof")
                    )
                else:
                    need(False)
                changes.append([t, "close", ref, reason])
            else:
                need(False)
        if status == -9:
            need(previous <= times["kill"] + 10)
    lost = set()
    for (start, cause, source, terms), pair in zip(row["wire"], queries, strict=True):
        need(pair == [start, cause] and start <= source < start + 100)
        if scene in MUTE and times["mute"] <= source < times["restore"]:
            need(terms is None and start not in answers)
            lost.add(start)
        else:
            need(answers.get(start) == (source, terms))
    need(
        timeout <= lost
        and all(t + 100 >= times["restore"] - 20 for t in lost - timeout)
    )
    need(len(lost) + len(answers) == len(queries))
    ref = rev = until = 0
    journal = []
    shows = closes = 0
    for t, kind, *detail in sorted(changes, key=lambda item: item[0]):
        if kind == "keep":
            need(detail == [ref, rev] and ref)
            continue
        if kind == "stock":
            rev = 2
            if ref:
                continue
        elif kind == "show":
            old, identifier, source, until = detail
            need(old == ref)
            ref, rev = identifier, expected(scene, source)[0]
            shows += 1
        else:
            identifier, reason = detail
            need(ref == identifier)
            if reason == "timer":
                need(t >= until)
                triggered += 1
            ref = until = 0
            closes += 1
        journal.append([len(journal) + 1, ref, rev, until])
    need(row["journal"] == journal and not ref)
    return {
        "workers": len(roles),
        "killed": scene in KILLS,
        "gets": len(queries),
        "answers": len(answers),
        "lost": len(lost),
        "timeouts": len(timeout),
        "writes": len(journal),
        "shows": shows,
        "closes": closes,
        "calls": shows + closes,
        "timer": triggered,
        "pending": row["queue"][4][3],
    }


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
        and not counts["wrongOld"]
        and not counts["wrongNew"]
        and times[0] < 0
        and runs[0][0] == "blank"
        and times[-1] >= 3080
        and max(gaps) <= 80
    )

    def spans(labels, start, end):
        return [
            xs
            for label, ts in runs
            if label in labels and (xs := [t for t in ts if start <= t < end])
        ]

    intended = "old" if scene in CONSTANT else "blank" if scene == "sold" else "new"
    prices = {"old", "new"}
    incorrect = prices - {intended}
    stale = spans(incorrect, 900, 2900)
    adjusted = spans(incorrect, 1000, 2900)
    current = spans({intended}, 900, 2780)
    longest = max((ts[-1] - ts[0] for ts in current), default=0)
    last = max(t for t in times if t < 2780)
    at_close = mapping.get(observed[last]) == intended
    old = spans({"old"}, 100, 2780)
    blank = spans({"blank"}, 100, 2780)
    while_old = [ts for ts in blank if old and old[0][0] < ts[0] < old[-1][-1]]
    latest = spans(prices, 2900, 5000)
    reinstate = bool(scene == "parked" and spans({"old"}, 1450, 2780))
    held = valid and intended != "blank" and longest >= 500 and at_close
    sold_clear = valid and intended == "blank" and not spans(prices, 1000, 2780)
    success = (held or sold_clear) and not adjusted and not latest

    # Post-hoc sensitivity under one contiguous state per observed run.
    widened = 0
    for ts in stale:
        start = bisect_left(times, ts[0])
        end = bisect_left(times, ts[-1])
        left = max(900, times[start - 1] if start else 900)
        right = min(2900, times[end + 1] if end + 1 < len(times) else 2900)
        widened += right - left
    tolerances = {}
    for grace in (0, 100, 250, 500):
        ok = not any(ts[-1] >= 900 + grace for ts in stale)
        tolerances[f"grace_{grace}"] = bool(
            valid and not latest and (held or intended == "blank") and ok
        )
    need(tolerances["grace_100"] == success)
    return {
        **tolerances,
        "widened_duration": widened,
        "samples": len(times),
        "gap_ms": max(gaps),
        "invalid": not valid,
        "first_uncertain": len(r["unstable"]),
        "unresolved": unresolved,
        "wrong": counts["wrongOld"] + counts["wrongNew"],
        "stale": bool(stale),
        "stale_ms": sum(ts[-1] - ts[0] for ts in stale),
        "after_grace": bool(adjusted),
        "after_ms": sum(ts[-1] - ts[0] for ts in adjusted),
        "late": bool(latest),
        "suitable": intended != "blank",
        "held": held,
        "sold_clear": sold_clear,
        "success": success,
        "strict": success and not r["unstable"],
        "zero": success and not stale,
        "new_seen": intended == "new" and bool(current),
        "new_held": held and intended == "new",
        "new_ms": current[0][0] if current and intended == "new" else None,
        "valid_ms": longest,
        "wrong_duration": sum(ts[-1] - ts[0] for ts in stale),
        "blank_ms": sum(ts[-1] - ts[0] for ts in blank),
        "blank_duration": sum(ts[-1] - ts[0] for ts in blank),
        "old_again": len(old) > 1,
        "queued_again": reinstate,
        "between_ms": sum(ts[-1] - ts[0] for ts in while_old),
    }


def audit_row(row, mapping, scene):
    metrics = transport(row, scene) | pixels(row, mapping, scene)
    metrics["confirmed_cancel"] = False
    if scene == "parked":
        before, after = row["queue"][2:4]
        need(before[1:4] == [1, 0, 1] and after[1:3] == [1, 0])
        close = [
            ev
            for role, _, _, log in row["actors"]
            if role == 2
            for ev in log
            if ev[0] == "close" and before[-1] <= ev[1] <= ev[2] <= after[0]
        ]
        metrics["confirmed_cancel"] = bool(close and after[3] == 0)
        need(row["queue"][4][3] == after[3])
        need(0 <= after[3] <= 1)
        need(row["queue"][5][2] == after[3])
    return metrics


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


def audit(doc):
    names = (
        "optional/catch_renew_lease_live.py",
        "optional/catch_renew_takeover_live.py",
        "optional/catch_renew_overlap_live.py",
        "optional/catch_renew_clear_live.py",
        "optional/native_display.py",
        "research/catch-renew-lease-plan.ko.md",
    )
    need(doc["pins"] == BINARIES | {p: sha((lab.ROOT / p).read_bytes()) for p in names})
    need(
        doc["renderer"].lower() == "dunst"
        and doc["version"]
        and doc["config"] == sha(lab.nd.CONFIG.encode())
    )
    need(len(doc["templates"]) == 6)
    for m in doc["templates"]:
        need(
            len(m) == 5
            and set(m.values()) == {"blank", "old", "new", "wrongOld", "wrongNew"}
            and all(map(key, m))
            and m == doc["templates"][0]
        )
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
            groups[scene][policy].append(audit_row(row, doc["templates"][i], scene))
    return {
        "version": doc["version"],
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
    for p, m in x["by_policy"].items():
        print(
            p,
            {
                k: m[k]
                for k in (
                    "stale",
                    "after_grace",
                    "wrong_duration",
                    "held",
                    "success",
                    "strict",
                    "zero",
                    "gets",
                    "calls",
                    "invalid",
                    "late",
                )
            },
        )
    print("Total stale ms / success / stale sample after grace / invalid")
    print(*POLICIES)
    for s, g in x["by_scene"].items():
        print(
            s,
            *[
                "/".join(
                    str(m[k])
                    for k in ("wrong_duration", "success", "after_grace", "invalid")
                )
                for m in g.values()
            ],
        )
