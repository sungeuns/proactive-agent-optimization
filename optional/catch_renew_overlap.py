"""Replay independent agent logs, Dunst queue snapshots and virtual pixels offline."""

import json
from collections import Counter
from itertools import pairwise

from optional import catch_renew_overlap_live as lab
from optional.catch_renew_clear import BINARIES, bounds, key, sha

TRIAL_SHA = "48584808fa900985ea0b4ee364a89314d317286bb968333f256b16c9fc45b0fc"
RESULT_SHA = "5a29d03a42c255c02e0fa608c7bbccb75756ef928fde7a33e9bfc672339e3239"
VIA = {"relay", "sku", "episode"}


def need(ok):
    if not ok:
        raise ValueError("Inconsistent overlap evidence")


def offer(scene, i):
    if i == 3:
        return "B", 1, 350, 2080
    if scene == "renew":
        return ("A", 2, 1850, 2800) if i == 2 else ("A", 1, 100, 1760)
    if scene == "late" and i == 2:
        return "A", 1, 1850, 2800
    if scene == "abandon" and i:
        return "A", 1, 190, 2800
    return "A", 1, 100, 2800


def audit_processes(r, scene):
    p = r["policy"]
    delegate = p in VIA
    actors = r["actors"]
    need([a[0] for a in actors] == list(range(4 + delegate)))
    need(all(type(a[1]) is int and a[1] > 1 for a in actors))
    need(len({a[1] for a in actors}) == len(actors))
    won = {}
    submitted = {}
    seen = set()
    sent = {}
    awake = []
    taken = []
    closes = 0
    for who, _, status, log in actors:
        fatal = (scene == "abandon" and who == 0) or (scene == "outage" and who == 4)
        need(bool(log) and status == (42 if fatal else 0))
        prev = 0
        for entry in log:
            action, at, *rest = entry
            need(type(at) is int and prev <= at <= lab.STOP)
            if action in {"notify", "close", "claim", "offer", "no_reader"}:
                prev = rest[0]
                need(type(prev) is int and at <= prev <= lab.STOP)
            else:
                prev = at
        if who < 4:
            sku, wave, target, deadline = offer(scene, who)
            action, t = log[0]
            need(action == "awake" and target <= t < deadline - 120)
            awake.append(t)
            k = 1
            allow = p != "fixed" or who in (0, 3)
            if p == "claim":
                action, _, _, win = log[1]
                need(action == "claim" and type(win) is int and win in (0, 1))
                if win:
                    need((sku, wave) not in won)
                    won[(sku, wave)] = who
                allow = bool(win)
                k += 1
            if fatal:
                need(len(log) == k + 1 and log[k][0] == "halt")
                continue
            if delegate:
                need(len(log) == k + 1)
                event, start, _ = log[k]
                need(event == "offer" or (event == "no_reader" and scene == "outage"))
                if event == "offer":
                    submitted[who] = start
                continue
            if not allow:
                need(len(log) == k + 1 and log[k][0] == "skip" and log[k][2] == who)
                continue
            events = log[k:]
            ready = who
        else:
            events = log
            ready = None
        pending = Counter()
        for line in events:
            action, at, *_ = line
            if action == "take":
                _, _, source = line
                need(
                    who == 4
                    and ready is None
                    and source in submitted
                    and source not in taken
                )
                need(at >= submitted[source])
                taken.append(source)
                ready = source
            elif action == "close":
                _, _, _, ref, due = line
                need(ready is None and at >= due and pending[(ref, due)] > 0)
                pending[(ref, due)] -= 1
                closes += 1
            elif action == "halt":
                need(fatal and who == 4 and len(log) == 2 and ready is not None)
                ready = None
            else:
                need(
                    ready is not None
                    and not fatal
                    and action in ("notify", "skip", "expired")
                )
                source = ready
                ready = None
                sku, wave, start, end = offer(scene, source)
                need(at >= start)
                token = (sku, 0 if p == "sku" else wave)
                if delegate and p != "relay" and token in seen:
                    need(action == "skip" and line[2] == source)
                    continue
                seen.add(token)
                if action == "expired":
                    need(line[2] == source and at >= end - 120)
                    continue
                need(action == "notify" and source not in sent)
                _, _, done, idx, ref, app, text, tag = line
                need(idx == source and type(ref) is int and ref > 0 and at < end - 120)
                expected_text = (
                    ("A" + str(source))
                    if scene == "styles" and source in (1, 2)
                    else sku
                )
                expected_app = (
                    "OfferWatch"
                    if delegate
                    else "Observer" + str(0 if scene in ("same", "styles") else source)
                )
                expected_tag = (
                    "event-" + sku + "-" + str(wave) if p in ("relay", "tag") else None
                )
                need((app, text, tag) == (expected_app, expected_text, expected_tag))
                pending[ref, end - 120] += 1
                sent[source] = (at, done, ref)
        need(ready is None and not any(pending.values()))
    if delegate:
        if scene == "outage":
            need(len(taken) == 1 and not sent)
        else:
            need(set(taken) == set(submitted))
    if p == "claim":
        need(set(won) == {offer(scene, j)[:2] for j in range(4)})
    need(r["won"] == sorted([[s, v, who] for (s, v), who in won.items()]))
    need(len(sent) == closes)
    return {
        "processes": len(actors),
        "offers": len(submitted),
        "accepted": len(taken),
        "deaths": sum(bool(a[2]) for a in actors),
        "posts": len(sent),
        "closes": closes,
        "sent_a": sum(i < 3 for i in sent),
        "sent_b": 3 in sent,
        "wins": len(won),
        "a_ids": len(
            {item[2] for i, item in sent.items() if i < 3 and offer(scene, i)[1] == 1}
        ),
        "initial_skew": max(awake[:3]) - min(awake[:3])
        if scene not in ("abandon", "late", "renew")
        else None,
        "last_early": max(
            (item[1] for i, item in sent.items() if i < 3 and offer(scene, i)[2] < 275),
            default=0,
        ),
    }


def audit_queue(r, scene):
    if scene == "paused":
        a, b = r["resume"]
        need(470 <= a <= b < 670)
    else:
        need(r["resume"] is None)
    for goal, (t, paused, visible, waiting, stop) in zip(
        lab.QUEUE_TIMES, r["queue"], strict=True
    ):
        need(goal <= t <= stop < goal + 110)
        need(type(visible) is int and visible in (0, 1))
        need(type(waiting) is int and 0 <= waiting <= 4 and visible + waiting <= 4)
        need(paused == int(scene == "paused" and goal < 470))
    need(r["queue"][0][2:4] == [0, 0] and r["final"] == [0, 0, 0])
    start, _, shown, waiting, stop = r["queue"][1]
    need(stop < 350)
    return {
        "sample_a": start,
        "queued": shown + waiting,
        "overlap": shown + waiting > 1,
    }


def spans(runs, kind, start, stop):
    return [
        (ts[0], ts[-1])
        for label, points in runs
        if label == kind and (ts := [t for t in points if start <= t < stop])
    ]


def duration(periods):
    return max((b - a for a, b in periods), default=0)


def pixels(r, mapping, scene):
    need(
        len(mapping) in (7, 25)
        and set(mapping.values()) == {"blank", "A", "A1", "A2", "B", "wrongA", "wrongB"}
        and all(map(key, mapping))
    )
    times = []
    labels = Counter()
    runs = []
    prior = None
    for h, ts in r["frames"]:
        need(
            h != prior
            and (key(h) or h == "read-gap")
            and ts
            and all(type(x) is int for x in ts)
        )
        prior = h
        times.extend(ts)
        k = mapping.get(h, "unknown")
        labels[k] += len(ts)
        if k in ("A1", "A2"):
            k = "A"
        if not runs or runs[-1][0] != k:
            runs.append((k, []))
        runs[-1][1].extend(ts)
    need(len(times) >= 2)
    gaps = [b - a for a, b in pairwise(times)]
    need(min(gaps) > 0)
    wrong = labels["wrongA"] + labels["wrongB"]
    valid = (
        times[0] < 0
        and times[-1] >= 3020
        and max(gaps) <= 80
        and not wrong
        and not labels["unknown"]
        and runs[0][0] == "blank"
    )
    renew = scene == "renew"
    end_a = 1760 if renew else 2800
    first = spans(runs, "A", 100, end_a)
    other = spans(runs, "B", 350, 2080)
    second = spans(runs, "A", 1850, 2800) if renew else []
    early = spans(runs, "A", -1000, 100) or spans(runs, "B", -1000, 350)
    gap = spans(runs, "A", 1760, 1850) if renew else []
    late = bool(
        spans(runs, "A", 2800, times[-1] + 1)
        or spans(runs, "B", 2080, times[-1] + 1)
        or gap
    )
    repeated = len(first) > 1 or len(second) > 1
    ready_a = duration(first) >= 500
    ready_b = duration(other) >= 500
    ready_second = duration(second) >= 500
    return {
        "n": len(times),
        "wrong": wrong,
        "unknown": labels["unknown"],
        "gap": max(gaps),
        "invalid": not valid,
        "late": late,
        "early": bool(early),
        "a_segments": len(first),
        "repeat": valid and repeated,
        "a_span": duration(first),
        "a_ok": bool(valid and ready_a),
        "a_missing": valid and not first,
        "b_span": duration(other),
        "b_ok": bool(valid and ready_b),
        "b_missing": valid and not other,
        "b_short": bool(valid and other and not ready_b),
        "b_start": other[0][0] if other else None,
        "renew": renew,
        "renew_ok": bool(valid and ready_second),
        "renew_missing": valid and renew and not second,
        "timely": bool(valid and ready_a and ready_b and (not renew or ready_second)),
        "one_each": bool(
            valid
            and not repeated
            and not early
            and not late
            and ready_a
            and ready_b
            and len(other) == 1
            and (not renew or ready_second)
        ),
    }


def audit_row(row, mapping, scene):
    metadata = audit_processes(row, scene)
    queue = audit_queue(row, scene)
    metrics = pixels(row, mapping, scene)
    need(metadata["last_early"] <= queue["sample_a"])
    return (
        metadata
        | queue
        | metrics
        | {
            "perfect": metrics["one_each"] and not queue["overlap"],
            "hidden": queue["overlap"]
            and metrics["a_segments"] == 1
            and not metrics["invalid"],
        }
    )


def summary(rows):
    ranges = (
        "initial_skew",
        "b_start",
        "b_span",
        "a_span",
        "queued",
        "gap",
        "a_segments",
        "last_early",
        "sample_a",
    )
    return {
        "trials": len(rows),
        # Descriptive upper bound, not an estimated success rate. A recorded
        # queue collision rules out complete success even if a frame is unknown.
        **(
            {
                "perfect_upper": sum(
                    r["perfect"] or (r["invalid"] and not r["overlap"]) for r in rows
                )
            }
            if "perfect" in rows[0]
            else {}
        ),
        **{k: sum(r[k] for r in rows) for k in rows[0] if k not in ranges},
        **{k: bounds(r[k] for r in rows) for k in ranges if k in rows[0]},
    }


def calibration(doc):
    extra = doc["supplement"]
    need(
        extra["script"]
        == sha((lab.ROOT / "optional/catch_renew_overlap_calibrate.py").read_bytes())
    )
    original = {k: v for k, v in doc.items() if k != "supplement"}
    packed = (
        json.dumps(original, sort_keys=True, separators=(",", ":")) + "\n"
    ).encode()
    need(sha(packed) == extra["trial_sha"] == TRIAL_SHA)
    need(len(extra["sets"]) == 2)
    previous = None
    for j, controls in enumerate(extra["sets"]):
        blank = controls["blank"]
        need(key(blank))
        corrected = {blank: "blank"}
        baseline = {blank: "blank"}
        expected = [
            (label, depth)
            for label in list(lab.BODIES)[:: 1 if not j else -1]
            for depth in range(4)
        ]
        for (name, queue, h), (label, depth) in zip(
            controls["controls"], expected, strict=True
        ):
            need(
                name == label
                and queue == [0, 1, depth]
                and key(h)
                and h not in corrected
            )
            corrected[h] = label
            if depth == 0:
                baseline[h] = label
        need(all(x == baseline for x in doc["templates"]))
        if previous is not None:
            need(controls["controls"] and corrected == previous)
        previous = corrected
    return previous


def audit(doc):
    pins = BINARIES | {
        p: sha((lab.ROOT / p).read_bytes())
        for p in (
            "optional/catch_renew_overlap_live.py",
            "optional/native_display.py",
            "optional/catch_renew_clear_live.py",
            "research/catch-renew-overlap-plan.ko.md",
        )
    }
    need(
        doc["pins"] == pins
        and doc["config"] == sha(lab.CONFIG.encode())
        and doc["renderer"].lower() == "dunst"
        and doc["version"]
    )
    need(len(doc["templates"]) == 7)
    calibrated = calibration(doc) if "supplement" in doc else None
    initial = []
    groups = {s: {p: [] for p in lab.POLICIES} for s in lab.SCENES}
    plan = [(i, s) for i in range(7) for s in lab.SCENES]
    for block, (i, s) in zip(doc["blocks"], plan, strict=True):
        need((block["rotation"], block["scene"]) == (i, s) and len(block["rows"]) == 7)
        pids = set()
        for lane, row in enumerate(block["rows"]):
            p = lab.POLICIES[(lane + i) % 7]
            need(row["policy"] == p)
            for actor in row["actors"]:
                need(actor[1] not in pids)
                pids.add(actor[1])
            initial.append(pixels(row, doc["templates"][lane], s))
            groups[s][p].append(audit_row(row, calibrated or doc["templates"][lane], s))
    return {
        "version": doc["version"],
        "initial": summary(initial),
        "overall": summary(
            [
                r
                for groups_s in groups.values()
                for entries in groups_s.values()
                for r in entries
            ]
        ),
        "by_policy": {
            p: summary([r for s in groups for r in groups[s][p]]) for p in lab.POLICIES
        },
        "by_scene": {
            s: {p: summary(rows) for p, rows in choices.items()}
            for s, choices in groups.items()
        },
    }


def verify():
    raw = lab.OUT.read_bytes()
    need(sha(raw) == RESULT_SHA)
    return audit(json.loads(raw))


if __name__ == "__main__":
    result = verify()
    print("Dunst", result["version"], result["overall"])
    for p, m in result["by_policy"].items():
        print(
            p,
            {
                k: m[k]
                for k in (
                    "overlap",
                    "hidden",
                    "repeat",
                    "a_missing",
                    "b_ok",
                    "b_missing",
                    "b_short",
                    "renew_ok",
                    "perfect",
                    "posts",
                    "invalid",
                )
            },
        )
    print("A outstanding/B >=500 ms/complete/unknown")
    print(*lab.POLICIES)
    for s, arms in result["by_scene"].items():
        print(
            s,
            *[
                str(d["queued"]) + f"/{d['b_ok']}/{d['perfect']}/{d['invalid']}"
                for d in arms.values()
            ],
        )
