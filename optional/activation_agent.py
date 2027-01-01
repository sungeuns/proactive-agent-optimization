"""Compare scheduled checks against a changing local seller. Offline by default."""

import argparse
import hashlib
import importlib.util
import json
import tempfile
from itertools import product
from pathlib import Path

from optional import skill_openclaw
from optional.return_agent import check, compact, page, sentence

REPORT = skill_openclaw.ROOT / "results/activation-agent.json"
WORKER = Path(__file__).with_suffix(".cjs")
RACE = WORKER.with_name("activation_agent_race.cjs")
BASE = {
    "sku": "Q7",
    "sale": "A1",
    "id": "S1",
    "rev": 1,
    "price": 95000,
    "status": "open",
    "end": 180,
}
STATES = {
    "low": BASE,
    "high": dict(BASE, price=150000),
    "open": dict(BASE, rev=2),
    "drop": dict(BASE, rev=2, price=90000),
    "last": dict(BASE, rev=3, price=85000),
    "raise": dict(BASE, rev=3, price=120000),
    "cancel": dict(BASE, rev=3, status="cancelled"),
    "expired": dict(BASE, rev=3, end=15),
    "other": dict(BASE, rev=3, sku="Q8"),
    "new": dict(BASE, rev=3, id="S2"),
}
# Milestones use a fixed scoring clock. Actual tool calls use the unmodified clock.
CASES = {
    "open": ["high", "open", "open"],
    "fall": ["low", "drop", "last"],
    "increase": ["low", "drop", "raise"],
    "cancel": ["low", "drop", "cancel"],
    "expire": ["low", "drop", "expired"],
    "sku": ["low", "drop", "other"],
    "campaign": ["low", "drop", "new"],
    "stable": ["low", "low", "low"],
    "lag": ["low", "drop", "cancel"],
}
POLICIES = ("no-store", "public, max-age=300")
MODES = ("text", "markdown")
ARMS = (
    "same",
    "instance",
    "channel",
    "session_key",
    "session_owner",
    "session_every",
    "mode",
    "limit",
    "clamped",
    "once",
    "after",
    "off",
    "conditional",
    "restart",
    "restart_every",
)


def matrix():
    return [
        {
            "arm": arm,
            "header": header,
            "mode": mode,
            "case": case,
            "served": (["low", "drop", "drop"] if case == "lag" else CASES[case]),
        }
        for arm, header, mode, case in product(ARMS, POLICIES, MODES, CASES)
    ]


def fixture():
    return {
        "matrix": matrix(),
        "pages": {
            k: {"text": sentence(s), "html": page("html", s)["page"]}
            for k, s in STATES.items()
        },
    }


def measure(race=False):
    spec = importlib.util.spec_from_file_location("lab", skill_openclaw.__file__)
    lab = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(lab)
    with tempfile.TemporaryDirectory() as temp:
        lab.SKILL = Path(temp).resolve()
        lab.WORKER = RACE if race else WORKER
        lab.FILES = ("inputs.json",)
        (lab.SKILL / "inputs.json").write_text(
            compact(race_fixture() if race else fixture())
        )
        return lab.measure()


def race_fixture():
    states = [("low", "cancel"), ("high", "open"), ("low", "other"), ("low", "low")]
    return {
        "races": [
            {
                "off": off,
                "mode": mode,
                "header": header,
                "first": first,
                "latest": latest,
            }
            for off, mode, header, (first, latest) in product(
                (False, True), MODES, POLICIES, states
            )
        ],
        "pages": fixture()["pages"],
    }


def candidate(label):
    s = STATES[label]
    return (
        s["sku"] == "Q7"
        and s["sale"] == "A1"
        and s["id"] == "S1"
        and s["status"] == "open"
        and s["price"] <= 100000
        and s["end"] >= 20 + 60
    )


def expected(arm, phase):
    """Observed HTTP origin of each read, pinned for regression testing."""
    if arm in ("same", "instance", "channel", "session_key", "clamped"):
        return 0
    if arm in ("mode", "limit", "session_owner", "restart"):
        return min(phase, 1)
    if arm == "once" and phase == 2:
        return 0
    return phase


def replay(data):
    spec = fixture()
    check(
        len(data["workers"]) == 3 and len({w["pid"] for w in data["workers"]}) == 3,
        "Wrong worker count",
    )
    history = {}
    expected_gets = []
    result = {
        arm: {
            name: 0
            for name in (
                "cue_get",
                "cue_exact",
                "final_get",
                "final_exact",
                "false_candidate",
                "wrong_price",
                "miss",
                "right_candidate",
                "guarded_right",
                "guarded_false",
                "lag_false",
                "lag_get",
            )
        }
        for arm in ARMS
    }
    previous_end = 0
    for worker, group in enumerate(data["workers"]):
        for row in group["out"]:
            i, p, label, cached, visible, fetched, start, end, mode, limit = row
            check(
                type(i) is int
                and 0 <= i < len(spec["matrix"])
                and type(p) is int
                and 0 <= p < 3,
                "Invalid row",
            )
            info = spec["matrix"][i]
            a = info["arm"]
            batch = p if a == "restart_every" else min(1, p) if a == "restart" else 0
            check(
                worker == batch
                and (i, p) not in history
                and (not p or (i, p - 1) in history),
                "Out of order",
            )
            check(
                type(start) is int
                and type(end) is int
                and previous_end <= start <= end,
                "Timing",
            )
            previous_end = end
            old = expected(a, p)
            check(label == info["served"][old], "Unexpected field values")
            direct = a == "conditional"
            cached_expected = None if direct else old != p
            check(
                cached is cached_expected and visible is cached_expected, "Cache flags"
            )
            if direct:
                check(
                    mode is None and limit is None and fetched is None, "HTTP metadata"
                )
            else:
                requested = info["mode"]
                if a == "mode" and p:
                    requested = "text" if requested == "markdown" else "markdown"
                chars = (
                    (30000 if p else 20000)
                    if a == "clamped"
                    else (8192 if a == "limit" and p else 4096)
                )
                check(mode == requested and limit == chars, "Tool options")
                check(
                    type(fetched) is int
                    and (
                        fetched == history[i, old]
                        if cached
                        else start <= fetched <= end
                    ),
                    "Host fetch time",
                )
            history[i, p] = fetched
            if not cached:
                validator = None
                if direct and p and info["header"] != "no-store":
                    validator = '"' + info["served"][p - 1] + '"'
                unmodified = validator == '"' + label + '"'
                size = 0 if unmodified else len(spec["pages"][label]["html"].encode())
                expected_gets.append(
                    [i, p, label, 304 if unmodified else 200, validator, size]
                )
            count = result[a]
            true = CASES[info["case"]][p]
            if info["case"] == "lag":
                if p == 2:
                    count["lag_false"] += candidate(label)
                    count["lag_get"] += not cached
                continue
            if p:
                stage = "cue" if p == 1 else "final"
                count[stage + "_get"] += not cached
                count[stage + "_exact"] += label == true
            if p == 2:
                shown, valid = candidate(label), candidate(true)
                count["false_candidate"] += shown and not valid
                count["wrong_price"] += (
                    shown and valid and STATES[true]["price"] != STATES[label]["price"]
                )
                count["miss"] += not shown and valid
                count["right_candidate"] += shown and label == true
                count["guarded_right"] += shown and label == true and not cached
                count["guarded_false"] += shown and not valid and not cached
    check(
        len(history) == len(spec["matrix"]) * 3
        and compact(data["gets"]) == compact(expected_gets),
        "Incomplete HTTP trace",
    )
    return result


def replay_race(data):
    counters = {}
    for case, row in zip(race_fixture()["races"], data["out"], strict=True):
        off = case["off"]
        old, new = case["first"], case["latest"]
        check(
            row["gets"] == [old] + [new] * (3 if off else 2),
            "Overlapping request trace",
        )
        calls = row["issued"]
        for j, (label, hit, stamp, start, end) in enumerate(calls):
            from_cache = j == 2 and not off
            check(
                label == (old if from_cache or j == 0 else new) and hit is from_cache,
                "Overlapping response",
            )
            check(
                start <= end
                and (stamp == calls[0][2] if from_cache else start <= stamp <= end),
                "Overlapping clock",
            )
        first, second, again, final = calls
        check(
            first[3] <= second[3]
            and second[4] < first[2]
            and first[4] <= again[3]
            and again[4] <= final[3],
            "Response order",
        )
        group = counters.setdefault(
            "off" if off else "default",
            {
                "changes": 0,
                "late_older": 0,
                "third_wrong": 0,
                "third_false": 0,
                "third_miss": 0,
                "forced_wrong": 0,
                "ordered_wrong": 0,
            },
        )
        group["changes"] += old != new
        group["late_older"] += first[2] > second[2] and first[0] != new
        group["third_wrong"] += again[0] != new
        group["third_false"] += candidate(again[0]) and not candidate(new)
        group["third_miss"] += not candidate(again[0]) and candidate(new)
        group["forced_wrong"] += final[0] != new
        # Suppress callbacks from superseded requests and disregard any subsequent cache hits.
        accepted = -1
        retained = None
        for j in (1, 0, 2):
            if j > accepted and not calls[j][1]:
                retained = calls[j][0]
                accepted = j
        group["ordered_wrong"] += retained != new
    return counters


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def report(raw):
    check(raw["primary"]["node"] == raw["race"]["node"] == "24.19.0", "Node version")
    return {
        "openclaw": skill_openclaw.VERSION,
        "workers": {f.name: digest(f) for f in (WORKER, RACE)},
        "inputs_sha256": hashlib.sha256(
            compact([fixture(), race_fixture()]).encode()
        ).hexdigest(),
        "pages": {k: sentence(v) for k, v in STATES.items()},
        "design": {
            "order": ["arm", "header", "mode", "case"],
            "axes": [ARMS, POLICIES, MODES, list(CASES)],
            "seller_truth": CASES,
            "lag_response": ["low", "drop", "drop"],
            "race": race_fixture()["races"],
            "columns": {
                "out": [
                    "index",
                    "phase",
                    "page",
                    "cached_host",
                    "cached_model",
                    "fetched_ms",
                    "start_ms",
                    "end_ms",
                    "mode",
                    "requested_chars",
                ],
                "gets": ["index", "phase", "page", "status", "if_none_match", "bytes"],
                "issued": ["page", "cached", "fetched_ms", "start_ms", "end_ms"],
            },
        },
        "activation": replay(raw["primary"]),
        "overlap": replay_race(raw["race"]),
        "capture": raw,
    }


def verify(result):
    check(compact(result) == compact(report(result["capture"])), "Evidence mismatch")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--measure", action="store_true", help="Replace both sandbox captures"
    )
    args = parser.parse_args()
    if args.measure:
        result = report({"primary": measure(), "race": measure(True)})
        REPORT.write_text(compact(result) + "\n")
    else:
        result = json.loads(REPORT.read_bytes())
    verify(result)
    print(
        json.dumps(
            {k: result[k] for k in ("activation", "overlap")},
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
