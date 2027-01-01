"""Replay only saved evidence. The decision never reads a later framebuffer sample."""

import argparse
import json
from collections import Counter

from optional import handoff_evidence as evidence
from optional import select_check

ROOT = evidence.ROOT / "results"
REPORT = ROOT / "handoff-age.json"
AGES = (25, 50, 100, 150, 200, 250)
DELAYS = (0, 50, 75, 85, 100, 125, 132, 136, 200, 240)
CHANGES = (10, 20, 25, 50)
NORMAL = ("steady", "waive", "raise", "block", "open")


def record(r):
    goal = next(("ABC"[i] for i, x in enumerate(r["actual"]) if x <= 100000), None)
    if not r["shown"]:
        return {"goal": goal, "seen": None}
    (event,) = r["result"]["alerts"]
    checked = event["checked"]
    frame = r["frames"]
    (_, _), (first, seen), (_, _) = frame["states"]
    if seen != event["sku"][-1] or event["total"] != 100000:
        raise ValueError("unsupported price")
    ready = r["finished"] - checked
    onset = r["start"] + frame["ticks"][first] - checked
    deadline = (
        min(event["show_by"], event["hide_by"] - 3000, event["expires"] - 3150)
        - checked
    )
    if not 0 <= ready <= onset <= deadline:
        raise ValueError("inconsistent observation")
    return {
        "goal": goal,
        "seen": seen,
        "ready": ready,
        "first": onset,
        "deadline": deadline,
    }


def allow(age, deadline, limit):
    return 0 <= age <= min(deadline, limit)


def metric(rows, limit, delay=0, change=None):
    m = Counter(
        n=len(rows),
        kept=0,
        correct=0,
        wrong=0,
        blocked_wrong=0,
        dropped_correct=0,
        late_frame=0,
        existing_miss=0,
        original_stop=0,
        between=0,
    )
    for r in rows:
        if r["seen"] is None:
            m["existing_miss"] += int(r["goal"] is not None)
            continue
        age = r["ready"] + delay
        if age > r["deadline"]:
            m["original_stop"] += 1
            continue
        issued = allow(age, r["deadline"], limit)
        first = r["first"] + delay
        # In the stress test the previously correct item becomes unavailable
        # or over cap, with exactly the same effect on that displayed SKU.
        wrong = r["seen"] != r["goal"] or (change is not None and first >= change)
        m["kept"] += int(issued)
        m["late_frame"] += int(issued and first > limit)
        m["between"] += int(issued and change is not None and age < change <= first)
        m["wrong" if issued else "blocked_wrong"] += int(wrong)
        m["correct" if issued else "dropped_correct"] += int(not wrong)
    return dict(m)


def table(entries):
    return {str(limit): metric(entries, limit) for limit in AGES}


def measure():
    groups = {}
    revoked = 0
    for label, src, check in (
        ("control", evidence.REPORT, evidence.verify),
        ("release", evidence.RELEASE, evidence.verify_release),
    ):
        data = json.loads(src.read_text())
        check(data)
        for case, arms in data["cases"].items():
            for arm, r in arms.items():
                if case in ("leave", "refuse"):
                    revoked += 1
                    continue
                part = "main" if case in NORMAL else "after"
                if arm == "early":
                    part += "_early"
                groups.setdefault(label + "_" + part, []).append(record(r))
    archive = select_check.read(ROOT / "select-live.json")
    select_check.verify(archive)
    groups["select"] = [
        record(r)
        for trial in archive.values()
        for name in ("free", "first", "two", "all")
        for r in trial["cases"][name].values()
    ]
    groups["rescue"] = [record(archive["select"]["cases"]["rescue"]["packing"])]
    result = {
        "ages": list(AGES),
        "revoked": revoked,
        "sources": groups,
        "observed": {k: table(v) for k, v in groups.items()},
        "stress": {},
    }
    for k in ("release_main", "select"):
        positive = [r for r in groups[k] if r["seen"] and r["seen"] == r["goal"]]
        result["stress"][k] = {
            "delay": {
                str(d): {str(t): metric(positive, t, delay=d) for t in AGES}
                for d in DELAYS
            },
            "loss_or_raise": {
                str(c): {str(t): metric(positive, t, change=c) for t in AGES}
                for c in CHANGES
            },
        }
    return result


def verify(report):
    saved = json.dumps(report, sort_keys=True)
    if saved != json.dumps(measure(), sort_keys=True):
        raise ValueError("source or replay differs")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    if parser.parse_args().write:
        REPORT.write_text(json.dumps(measure(), separators=(",", ":")) + "\n")
    verify(json.loads(REPORT.read_text()))
    print("Verified archived handoffs and counterfactuals")
