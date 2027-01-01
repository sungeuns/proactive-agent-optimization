"""Compare classified screen samples against a prespecified local A/B plan."""

import argparse
import json
import re
import sys
from collections import Counter

from .display import grade

MAX_BYTES = 8 * 1024 * 1024
MISSION = {"id", "start", "end", "eligible", "revoked"}
ARMS = ("A", "B")


class InvalidStudy(ValueError):
    """Messages contain fixed descriptions and row numbers only."""


def require(condition, message):
    if not condition:
        raise InvalidStudy(message)


def unique(items):
    obj = dict(items)
    require(len(obj) == len(items), "Duplicate JSON member")
    return obj


def integer(token):
    require(len(token) <= 17, "Expected safe integer")
    value = int(token)
    require(abs(value) < 2**53, "Expected safe integer")
    return value


def reject_number(_):
    raise InvalidStudy("Expected integer numbers only")


def load(raw):
    require(len(raw) <= MAX_BYTES, "Input exceeds 8 MiB")
    data = json.loads(
        raw.decode("utf-8"),
        object_pairs_hook=unique,
        parse_int=integer,
        parse_float=reject_number,
        parse_constant=reject_number,
    )
    require(
        isinstance(data, dict) and data.keys() == {"plan", "observations", "max_gap"},
        "Expected plan, observations and max_gap",
    )
    plan, rows, gap = data["plan"], data["observations"], data["max_gap"]
    require(
        isinstance(plan, list) and 1 <= len(plan) <= 10000, "Expected 1–10000 pairs"
    )
    require(
        isinstance(rows, list) and len(rows) <= 2 * len(plan), "Invalid observations"
    )
    require(type(gap) is int and gap > 0, "Expected positive max_gap")
    missions, traces = {}, {}
    for index, row in enumerate(plan, 1):
        error = f"Invalid or duplicate plan row {index}"
        require(isinstance(row, dict) and row.keys() == MISSION, error)
        code = row["id"]
        require(
            isinstance(code, str)
            and re.fullmatch(r"P[0-9]{1,6}", code)
            and code not in missions,
            error,
        )
        missions[code] = {k: row[k] for k in MISSION - {"id"}}
        try:
            grade(samples=[], **missions[code])
        except ValueError:
            raise InvalidStudy(error) from None
    for index, row in enumerate(rows, 1):
        error = f"Invalid, duplicate or unmatched observation {index}"
        require(
            isinstance(row, dict) and row.keys() == MISSION | {"arm", "samples"}, error
        )
        key = row["id"], row["arm"]
        require(
            isinstance(key[0], str)
            and key[0] in missions
            and key[1] in ARMS
            and key not in traces
            and isinstance(row["samples"], list),
            error,
        )
        mission = missions[key[0]]
        require(
            all(type(row[k]) is type(v) and row[k] == v for k, v in mission.items()),
            error,
        )
        try:
            traces[key] = grade(**mission, samples=row["samples"], max_gap=gap)
        except ValueError:
            raise InvalidStudy(error) from None
    return missions, traces


def single_timely(trace, deadline):
    """Known violations rule out one correct episode even with incomplete coverage."""
    if trace is None:
        return "unknown"
    if trace["outcome"] in {"incorrect", "duplicate", "early", "late", "unauthorized"}:
        return "failed"
    for episode in trace["brackets"]:
        if episode["after"] is not None and episode["after"] >= deadline:
            return "failed"
        if episode["by"] >= deadline:
            return "unknown"
    if not trace["coverage"] or trace["outcome"] == "ambiguous":
        return "unknown"
    return "hit" if trace["outcome"] == "hit" else "failed"


def compare(raw):
    missions, traces = load(raw)
    n = absent = 0
    arms = {
        arm: {
            "missing": 0,
            "incomplete": 0,
            "flags": Counter(),
            "controls": Counter(),
            "single_timely": dict.fromkeys(("hit", "failed", "unknown"), 0),
            "timely_still_visible_at_or_after_end": 0,
            "timely_still_visible_at_or_after_revocation": 0,
        }
        for arm in ARMS
    }
    pairs = Counter()
    for code, mission in missions.items():
        start, end, revoked = mission["start"], mission["end"], mission["revoked"]
        stop = end if revoked is None else min(end, revoked)
        eligible = mission["eligible"] and start < stop
        n += eligible
        absent += all((code, arm) not in traces for arm in ARMS)
        statuses = {}
        for arm, result in arms.items():
            trace = traces.get((code, arm))
            if trace is None:
                result["missing"] += 1
            else:
                result["flags"].update(trace["flags"])
                result["incomplete"] += not trace["coverage"]
            if not eligible:
                if trace is None:
                    control = "missing"
                elif trace["brackets"]:
                    control = "alert_sampled"
                else:
                    control = "sampled_blank" if trace["coverage"] else "unknown"
                result["controls"][control] += 1
                continue
            status = single_timely(trace, min(stop, start + 900_000))
            statuses[arm] = status
            result["single_timely"][status] += 1
            if status == "hit":
                for boundary in ("end", "revocation"):
                    flag = "visible_at_or_after_" + boundary
                    result["timely_still_" + flag] += flag in trace["flags"]
        if eligible:
            if "unknown" in statuses.values():
                pairs["unresolved"] += 1
            elif statuses["A"] == statuses["B"]:
                pairs["both" if statuses["A"] == "hit" else "neither"] += 1
            else:
                pairs["A_only" if statuses["A"] == "hit" else "B_only"] += 1

    left, right = (arms[arm]["single_timely"] for arm in ARMS)

    def bounds(low, high):
        return [round(100 * x / n, 3) for x in (low, high)] if n else None

    for side in (left, right):
        side["bounds_pct"] = bounds(side["hit"], side["hit"] + side["unknown"])
    delta = right["hit"] - left["hit"]
    return {
        "planned_pairs": len(missions),
        "both_missing": absent,
        "eligible_pairs": n,
        "control_pairs": len(missions) - n,
        "arms": arms,
        "eligible_single_timely": pairs,
        "B_minus_A_bounds_pp": bounds(
            delta - left["unknown"], delta + right["unknown"]
        ),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", help="UTF-8 JSON file or - for stdin")
    args = parser.parse_args()
    try:
        if args.input == "-":
            raw = sys.stdin.buffer.read(MAX_BYTES + 1)
        else:
            with open(args.input, "rb") as stream:
                raw = stream.read(MAX_BYTES + 1)
        print(json.dumps(compare(raw), indent=2, sort_keys=True))
    except InvalidStudy as error:
        parser.error(str(error))
    except (OSError, ValueError, RecursionError):
        parser.error("Cannot read a valid UTF-8 JSON study")


if __name__ == "__main__":
    main()
