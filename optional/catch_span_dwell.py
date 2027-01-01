"""Fast offline reconciliation of a follow-up to the matched price experiment."""

import json
import sys

from . import catch_span as prior
from . import catch_span_dwell_run as trial
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import digest, need

PIN = "fa096799274ce97de2db66b62972d9065cd265699d5bb1789198e85f0527e45e"
clock = prior.clock


def read():
    raw = trial.FILE.read_bytes()
    need(digest(raw) == PIN)
    doc = json.loads(raw, object_pairs_hook=trial.P.unique)
    need(raw == canonical(doc))
    return doc


def original():
    # Counterfactual feasibility only. No new display is imputed to these screens.
    (delay,) = (w for w in prior.read()["waves"] if w["case"] == "delay")
    result = {}
    for label in ("html-full", "html-bands", "api-full", "api-bands"):
        log = delay["logs"][label + "-100000"]
        need("late" in log)
        result[label] = log["review"]["until_ms"] - log["received"]
    return result


def score(frame, origin, sale, issued, planned):
    # The original grade enforces a fixed 3630ms decision gate for 'timely'.
    # Reuse its raw trace validation and coverage. Apply the actual request
    # duration plus the same 130ms send reserve, never relaxing the pixel rules.
    check = trial.run.display.grade(frame, origin, sale)
    stop = min(origin + 5000, sale)
    need(planned in (0, 3150, 3500) and len(frame["sends"]) <= 1)
    sent = bool(frame["sends"])
    if sent:
        start, _, _ = frame["sends"][0]
        need(planned and issued <= start and start + planned + 130 < stop)
    margin = None if frame["clear"] is None else stop - frame["clear"]
    timely = bool(
        check["covered"]
        and sent
        and frame["runs"] == 1
        and not frame["unknown"]
        and not frame["wrong"]
        and frame["ms"] >= 3000
        and frame["first"] is not None
        and origin <= start <= frame["first"]
        and margin is not None
        and margin > 0
    )
    return {
        "timely": timely,
        "ms": frame["ms"],
        "margin": margin,
        "gap": frame["gap"],
        "samples": frame["samples"],
        "wrong": frame["wrong"],
        "unknown": frame["unknown"],
        "runs": frame["runs"],
        "sent": sent,
        "covered": check["covered"],
        "request": planned,
    }


def wave(w, index, ids, previous):
    t = w["t"]
    target = trial.TARGETS[index]
    exact([w["case"], w["remaining"]], ["delay", target])
    need(t % 1000 == 0)
    rows = prior.sources(w, ids)
    first, middle, last = w["edits"]
    cap = 100000
    origin = prior.crossing(rows, cap)
    need(origin == middle["saved"])
    stop = min(last["sale"], origin + 5000)
    slot = t + 330
    a = prior.expected_view(w["first"], t - 3150, first, rows[:1], "api", "full")
    clock(w["first"]["end"], middle["start"])
    b = prior.expected_view(w["last"], slot, last, rows, "api", "full")
    when = w["last"]["end"]
    need(when + 3630 < stop)
    exact(w["review"], {"action": "check", "from_ms": origin, "until_ms": stop})
    exact(trial.P.review(a, b, cap, when), w["review"])
    issued = w["issued"]
    clock(when, w["request"], w["received"], issued, last["sale"] - 1)
    need(w["received"] >= stop - target)
    prior.ref.basket(w["cart"], 95000, 4000, last["sale"], w["request"], w["received"])
    stats = w["stats"]
    prior.recorded.money(stats)
    need(all(v >= previous.get(k, 0) for k, v in stats.items()))
    need(stats["busy"] == stats["errors"] == stats["bad"] == stats["open"] == 0)
    need(stats["revision"] == 2 * (index + 1) and stats["check"] == index + 1)
    mapping = (
        {"fixed": "A", "adaptive": "B"}
        if index % 2 == 0
        else {"fixed": "B", "adaptive": "A"}
    )
    exact(w["mapping"], mapping)
    left = stop - issued
    standard = 3500 if left >= 3631 else 0
    adapted = standard or (3150 if left >= 3281 else 0)
    exact(w["planned"], {"fixed": standard, "adaptive": adapted})
    frames = prior.recorded.expand(w["frames"])
    need(set(frames) == {"A", "B"})
    return {
        "target": target,
        "left": left,
        "cart_ms": w["received"] - w["request"],
        "received_left": stop - w["received"],
        "origin": origin,
        "stop": stop,
        **{
            name: score(frames[panel], origin, last["sale"], issued, w["planned"][name])
            for name, panel in mapping.items()
        },
    }


def audit(doc):
    exact(doc["sources"], trial.sources())
    exact(doc["before"], doc["after"])
    need(doc["before"]["orders"] == 0)
    need(sorted(doc["templates"].values()) == ["blank", "exact", "wrong"])
    ids = prior.ref.identities(doc["waves"][0]["edits"][0])
    need(len(doc["waves"]) == len(trial.TARGETS))
    previous = {}
    ended = 0
    result = []
    for i, w in enumerate(doc["waves"]):
        need(w["edits"][0]["start"] > ended)
        result.append(wave(w, i, ids, previous))
        previous = w["stats"]
        ended = w["t"] + 5300
    return result


if __name__ == "__main__":
    need(len(sys.argv) == 1)
    report = audit(read())
    print("original remaining ms", original())
    for row in report:
        print(
            row["target"],
            row["left"],
            row["cart_ms"],
            [
                (row[l]["request"], row[l]["ms"], row[l]["margin"], row[l]["timely"])
                for l in trial.LABELS
            ],
        )
    for label in trial.LABELS:
        print(label, sum(r[label]["timely"] for r in report), "/", len(report))
