"""Offline audit of observer logs, independent SQLite history and virtual pixels."""

import json
from collections import Counter
from itertools import pairwise

from optional import catch_renew_takeover_live as lab
from optional.catch_renew_clear import BINARIES, bounds, key, sha

RESULT_SHA = "f336541ad7d0ce0d4376f947267c23a855064ee15bef0a6db952bab291f3682b"
DUE = {"A": 2800, "B": 2080}
DELAYED = {"delayed", "before_late", "after_late"}
PAUSED = {"queue_lost", "queue_saved"}
RESUME = {"stopped", "armed_stop"}
FAULT = {
    "claim": "claim",
    "owner": "owner",
    "delayed": "owner",
    "before": "armed",
    "before_late": "armed",
    "after": "reply",
    "after_late": "reply",
    "queue_lost": "reply",
    "queue_saved": "saved",
}


def need(ok):
    if not ok:
        raise ValueError("Inconsistent takeover evidence")


def replay_history(r):
    """Check transitions, and collect each legitimate pre-batch snapshot."""
    old = {}
    snapshots = [[]]
    for i, (seq, *current) in enumerate(r["history"], 1):
        need(seq == i)
        sku, stage, who, epoch, t, ref, closed = current
        need(
            sku in DUE
            and all(type(x) is int and x >= 0 for x in (who, epoch, t, ref, closed))
        )
        need(closed in (0, 1) and bool(ref) == (stage == "sent"))
        if sku not in old:
            need(stage == "claim" and who == int(sku == "B") and epoch == closed == 0)
            need(t >= (100 if sku == "A" else 350))
        else:
            _, state, holder, version, changed, previous, done = old[sku]
            need(not done and t >= changed)
            if closed:
                need(state == stage == "sent" and t >= DUE[sku] - 120)
                need((who, epoch, ref) == (holder, version, previous))
            elif stage == "owned":
                need(
                    state in ("claim", "ready", "owned", "armed")
                    and 2 <= who < len(r["actors"])
                    and epoch == version + 1
                )
                need((who == 2 and state == "ready") or (who > 2 and t - changed >= 80))
            else:
                need(
                    (state, stage)
                    in (("claim", "ready"), ("owned", "armed"), ("armed", "sent"))
                )
                need((who, epoch) == (holder, version))
        old[sku] = current
        snapshots.append([old[k] for k in sorted(old)])
    need(set(old) == set(DUE) and snapshots[-1] == r["final"])
    return snapshots


def choose(snapshot, policy, who, tick):
    """Independently decide eligibility from the state the contenders actually saw."""
    out = []
    for sku, stage, _, version, when, _, _ in snapshot:
        need(when <= tick)
        if who == 2:
            if stage != "ready":
                continue
        else:
            if tick < when + 80 or stage == "sent":
                continue
            if policy == "ready" and stage != "ready":
                continue
            if stage == "armed" and policy not in ("blind", "retry"):
                continue
        if tick < DUE[sku] - 120:
            out.append([sku, version + 1])
    return sorted(out, reverse=(policy == "first"))


def process(r, scene):
    snapshots = replay_history(r)
    p = r["policy"]
    actors = r["actors"]
    need(p in lab.POLICIES and len(actors) == (3 if p == "single" else 5))
    need(len({a[1] for a in actors}) == len(actors))
    if scene in RESUME:
        resume, done, sig = r["back"]
        need(1820 <= resume <= done < 1960 and sig == 19)
    else:
        need(r["back"] is None)
    changes = Counter()
    for _, sku, stage, who, epoch, at, ref, closed in r["history"]:
        changes[(sku, stage, who, epoch, at, ref, closed)] += 1
    calls = {"A": [], "B": []}
    selected_jobs = []
    closers = []
    failed = 0
    for j, (who, pid, code, actions) in enumerate(actors):
        kill = FAULT.get(scene) if who == (0 if scene == "claim" else 2) else None
        need(j == who and type(pid) is int and pid > 1 and code == (-9 if kill else 0))
        need(bool(actions))
        tick = 0
        for tag, *values in actions:
            if tag == "visit":
                a, b = values[1:3]
            elif tag in ("arm", "notify", "saved", "close"):
                a, b = values[:2]
            else:
                a = b = values[0]
            need(tick <= a <= b <= 3900)
            tick = b
        if kill:
            need(actions[-1][0] == "kill" and actions[-1][2] == kill)
        if who in (0, 1):
            sku = "AB"[who]
            need(
                len(actions) == 2 and actions[0][0] == "claim" and actions[0][2] == sku
            )
            if not kill:
                need(actions[1][0] == "ready" and actions[1][2:] == [sku, 1])
            for evt in actions[: 1 if kill else 2]:
                entry = next(k for k in changes if k[:4] == (sku, evt[0], who, 0))
                need(entry[4] <= evt[1])
                changes[entry] -= 1
            continue

        agenda = (
            [160]
            if kill
            else [160, 420]
            if who == 2
            else [1100]
            if scene in DELAYED
            else [270, 470]
        )
        visits = [e for e in actions if e[0] == "visit"]
        need([e[1] for e in visits] == agenda)
        tags = [e[0] for e in actions]
        interrupted = who == 2 and scene in RESUME
        need(tags.count("stop") == tags.count("back") == int(interrupted))
        if interrupted:
            pos = tags.index("stop")
            need(
                tags[pos + 1] == "back"
                and actions[pos][1] <= resume <= actions[pos + 1][1]
            )
            need(tags[pos - 1] == ("arm" if scene == "armed_stop" else "visit"))
        if kill:
            expected_prior = {
                "owner": "visit",
                "armed": "arm",
                "reply": "notify",
                "saved": "saved",
            }[kill]
            need(tags[-2] == expected_prior)
        pending = []
        current = None
        notified = None
        for e in actions:
            kind = e[0]
            if kind == "visit":
                _, target, t, _, snapshot, chosen = e
                need(
                    target <= t
                    and snapshot in snapshots
                    and not pending
                    and current is None
                )
                need(chosen == choose(snapshot, p, who, t))
                if chosen:
                    cut = snapshots.index(snapshot)
                    owned = r["history"][cut : cut + len(chosen)]
                    need(len(owned) == len(chosen))
                    for h, (sku, epoch) in zip(owned, sorted(chosen), strict=True):
                        row = (sku, "owned", who, epoch, t, 0, 0)
                        need(tuple(h[1:]) == row)
                        changes[row] -= 1
                        selected_jobs.append((sku, who, epoch))
                pending = list(chosen)
            elif kind == "arm":
                _, t, _, sku, epoch, ok = e
                need(current is None and pending and pending.pop(0) == [sku, epoch])
                row = (sku, "armed", who, epoch, t, 0, 0)
                need(ok in (0, 1) and ok == changes[row])
                if ok:
                    changes[row] -= 1
                else:
                    failed += 1
                    need(
                        any(
                            item == sku and n > epoch and time <= t
                            for _, item, _, _, n, time, *_ in r["history"]
                        )
                    )
                if ok or p == "blind":
                    current = (sku, epoch)
            elif kind == "notify":
                _, start, _, sku, epoch, ref = e
                need(
                    current == (sku, epoch)
                    and notified is None
                    and type(ref) is int
                    and ref > 0
                    and start < DUE[sku] - 120
                )
                notified = ref
                calls[sku].append((start, ref))
            elif kind == "saved":
                _, t, _, sku, epoch, ref, ok = e
                need(current == (sku, epoch) and notified == ref)
                row = (sku, "sent", who, epoch, t, ref, 0)
                need(ok in (0, 1) and ok == changes[row])
                if ok:
                    changes[row] -= 1
                else:
                    need(
                        any(
                            item == sku and n > epoch and time <= t
                            for _, item, _, _, n, time, *_ in r["history"]
                        )
                    )
                current = notified = None
            elif kind == "close":
                _, t, _, sku, ref = e
                need(t >= DUE[sku] - 120 and sku not in closers)
                entries = [
                    k
                    for k in changes
                    if k[0] == sku and k[6] and k[5] == ref and k[4] <= t
                ]
                need(len(entries) == 1)
                changes[entries[0]] -= 1
                closers.append(sku)
            elif kind == "late":
                _, t, sku = e
                need(t >= DUE[sku] - 120)
                if current is None:
                    need(pending.pop(0)[0] == sku)
                else:
                    need(current[0] == sku)
                    current = None
            else:
                need(kind in ("stop", "back", "kill"))
                if kind == "kill":
                    need(kill is not None and e == actions[-1])
        if not kill:
            need(not pending and current is None and notified is None)
    need(not any(changes.values()))
    return {
        "workers": len(actors),
        "kills": sum(a[2] == -9 for a in actors),
        "stops": int(scene in RESUME),
        "assigned_a": any(s == "A" and w >= 3 for s, w, n in selected_jobs),
        "assigned_b": any(s == "B" and w >= 3 for s, w, n in selected_jobs),
        "cas_lost": failed,
        "calls_a": len(calls["A"]),
        "calls_b": len(calls["B"]),
        "duplicate": any(len(xs) > 1 for xs in calls.values()),
        "closes": len(closers),
        "b_dispatch": min((t for t, ref in calls["B"]), default=None),
        "db_writes": len(r["history"]),
    }


def check_queue(r, scene):
    if scene in PAUSED:
        start, done = r["resume"]
        need(2880 <= start <= done < 2970)
    else:
        need(r["resume"] is None)
    for target, (t, paused, shown, waiting, end) in zip(
        lab.QUEUE_TIMES + ((3340, 3800) if scene in PAUSED else ()),
        r["queue"],
        strict=True,
    ):
        need(target <= t <= end < target + 140)
        need(
            shown in (0, 1)
            and 0 <= waiting <= 3
            and paused == int(scene in PAUSED and target < 2880)
        )
    need(r["ending"] == [0, 0, 0])
    return {"pending_after": r["queue"][11][3], "pending_last": r["queue"][10][3]}


def calibration(mapping, depths):
    need(
        set(mapping.values()) == {"blank", "A", "B", "wrongA", "wrongB"}
        and len(mapping) == 17
        and all(map(key, mapping))
    )
    need(set(depths) == {h for h, k in mapping.items() if k != "blank"})
    need(
        {(mapping[h], n) for h, n in depths.items()}
        == {(k, d) for k in ("A", "B", "wrongA", "wrongB") for d in range(4)}
    )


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
        and times[-1] >= (3900 if scene in PAUSED else 3020)
        and max(gaps) <= 80
    )
    output = {
        "invalid": not valid,
        "frames": len(times),
        "gap": max(gaps),
        "first_uncertain": len(r["unstable"]),
        "unstable_cases": bool(r["unstable"]),
        "unresolved": unresolved,
        "wrong": counts["wrongA"] + counts["wrongB"],
    }
    for k, lower in (("A", 100), ("B", 350)):
        periods = [ts for label, ts in runs if label == k]
        pre = [[t for t in ts if lower <= t < DUE[k]] for ts in periods]
        pre = [ts for ts in pre if ts]
        after = [t for ts in periods for t in ts if t >= DUE[k]]
        longest = max((ts[-1] - ts[0] for ts in pre), default=0)
        early = any(t < lower for ts in periods for t in ts)
        keyname = k.lower()
        output.update(
            {
                keyname + "_first": pre[0][0] if pre else None,
                keyname + "_span": longest,
                keyname + "_missing": bool(valid and not pre),
                keyname + "_short": bool(valid and pre and longest < 500),
                keyname + "_repeat": bool(valid and len(periods) > 1),
                keyname + "_ok": bool(valid and longest >= 500),
                keyname + "_late": bool(after),
                keyname + "_early": early,
                keyname + "_last_after": after[-1] - DUE[k] if after else None,
            }
        )
    output["screen"] = all(
        output[k + "_ok"]
        and not any(output[k + "_" + f] for f in ("late", "early", "repeat"))
        for k in ("a", "b")
    )
    return output


def audit_row(r, mapping, scene):
    x = process(r, scene) | check_queue(r, scene) | pixels(r, mapping, scene)
    x["success"] = x["screen"] and x["calls_a"] == x["calls_b"] == 1
    x["untouched"] = x["success"] and not x["unstable_cases"]
    x["hidden"] = bool(x["screen"] and x["duplicate"])
    return x


def summary(rows):
    metrics = (
        "a_first",
        "b_first",
        "a_span",
        "b_span",
        "a_last_after",
        "b_last_after",
        "b_dispatch",
        "gap",
    )
    return {
        "trials": len(rows),
        **{k: sum(r[k] for r in rows) for k in rows[0] if k not in metrics},
        **{k: bounds(r[k] for r in rows) for k in metrics},
    }


def queue_distances(doc):
    """Post-hoc diagnostic only. Queue snapshots cannot identify the actual SKU."""
    distances = []
    visible = 0
    for block in doc["blocks"]:
        for i, row in enumerate(block["rows"]):
            frames = []
            for h, times in row["frames"]:
                label = doc["templates"][i].get(h)
                if label in ("A", "B", "blank"):
                    frames.append((doc["depths"][i].get(h), times))
            for start, _, shown, waiting, end in row["queue"]:
                visible += shown
                # A blank image cannot reveal pending items in a paused queue.
                target = waiting if shown else None
                distances.append(
                    min(
                        (
                            max(0, start - t, t - end)
                            for depth, ts in frames
                            if depth == target
                            for t in ts
                        ),
                        default=None,
                    )
                )
    found = [t for t in distances if t is not None]
    return {
        "samples": len(distances),
        "visible": visible,
        "matched": len(found),
        "within_20ms": sum(t <= 20 for t in found),
        "max_ms": max(found, default=None),
    }


def audit(doc):
    files = (
        "optional/catch_renew_takeover_live.py",
        "optional/catch_renew_overlap_live.py",
        "optional/catch_renew_clear_live.py",
        "optional/native_display.py",
        "research/catch-renew-takeover-plan.ko.md",
    )
    need(doc["pins"] == BINARIES | {p: sha((lab.ROOT / p).read_bytes()) for p in files})
    need(
        doc["renderer"].lower() == "dunst"
        and doc["version"]
        and doc["config"] == sha(lab.CONFIG.encode())
    )
    need(len(doc["templates"]) == len(doc["depths"]) == 6)
    for m, d in zip(doc["templates"], doc["depths"], strict=True):
        calibration(m, d)
        need(m == doc["templates"][0] and d == doc["depths"][0])
    groups = {s: {p: [] for p in lab.POLICIES} for s in lab.SCENES}
    for b, (index, s) in zip(
        doc["blocks"], [(i, s) for i in range(6) for s in lab.SCENES], strict=True
    ):
        need((b["rotation"], b["scene"]) == (index, s) and len(b["rows"]) == 6)
        pids = set()
        for i, r in enumerate(b["rows"]):
            p = lab.POLICIES[(i + index) % 6]
            need(r["policy"] == p)
            for actor in r["actors"]:
                need(actor[1] not in pids)
                pids.add(actor[1])
            groups[s][p].append(audit_row(r, doc["templates"][i], s))
    return {
        "version": doc["version"],
        "queue_diagnostic": queue_distances(doc),
        "overall": summary(
            [
                r
                for arms in groups.values()
                for entries in arms.values()
                for r in entries
            ]
        ),
        "by_policy": {
            p: summary([r for arms in groups.values() for r in arms[p]])
            for p in lab.POLICIES
        },
        "by_scene": {
            s: {p: summary(rows) for p, rows in arms.items()}
            for s, arms in groups.items()
        },
    }


def verify():
    raw = lab.OUT.read_bytes()
    need(sha(raw) == RESULT_SHA)
    return audit(json.loads(raw))


if __name__ == "__main__":
    result = verify()
    print("Dunst", result["version"], result["overall"])
    print("Post-hoc queue and pixel comparison", result["queue_diagnostic"])
    for p, m in result["by_policy"].items():
        print(
            p,
            {
                k: m[k]
                for k in (
                    "screen",
                    "success",
                    "untouched",
                    "a_missing",
                    "b_missing",
                    "duplicate",
                    "hidden",
                    "a_repeat",
                    "a_late",
                    "invalid",
                )
            },
        )
    print(
        "One call each and screen success / screen success / duplicates / repeated A / late A"
    )
    print(*lab.POLICIES)
    for s, arms in result["by_scene"].items():
        print(
            s,
            *[
                "/".join(
                    str(x[k])
                    for k in ("success", "screen", "duplicate", "a_repeat", "a_late")
                )
                for x in arms.values()
            ],
        )
