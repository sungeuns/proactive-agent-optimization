"""Paired notice experiment. An operator-issued revision and customer cutoffs stay local."""

from collections import Counter
from datetime import datetime, timedelta, timezone
from itertools import product
from pathlib import Path

from optional.mobile_timing import write_or_compare
from tools import action_time, perks, resend

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "examples/resend"
REPORT = ROOT / "results/mobile-notice.json"
BASE = datetime(2030, 2, 10, 2, 58, tzinfo=timezone.utc)
CASES = {
    "prior": ("a", 1),
    "latest": ("b", 2),
    "late_prior": ("ba", 2),
    "both": ("ab", 2),
    "redelivery": ("bab", 2),
    "missing": ("a", 2),
    "outdated_index": ("a", 1),
    "conflict": ("bc", 2),
}


def stamp(offset):
    return (BASE + timedelta(seconds=offset)).strftime("%Y-%m-%dT%H:%M:%SZ")


def run():
    original = perks.read(SAMPLE / "local.json")
    first, second = [perks.read(SAMPLE / f"{key}.json") for key in ("first", "next")]
    totals = {case: Counter() for case in CASES}
    traffic = [0, 0]
    for end in (59, 119, 120, 121, 300):
        versions = {
            "a": (1, first),
            "b": (2, {**second, "until": stamp(end)}),
            "c": (2, first),
        }
        inputs = {}
        for key, (revision, doc) in versions.items():
            pair = [
                resend.render(original["campaign"], revision, doc, typed)
                for typed in (False, True)
            ]
            if not pair[1].startswith(pair[0]):
                raise ValueError("Visible text differs")
            inputs[key] = [
                (len(body.encode("ascii")), resend.parse(body)) for body in pair
            ]
        for case, (order, known) in CASES.items():
            count = totals[case]
            for consent, now, lead, delay, revoked in product(
                (59, 120, 300, 4200),
                (-1, 0, 1, 59, 120, 301),
                (0, 59, 60),
                (1, 59, 60, 61),
                (False, True),
            ):
                local = {
                    **original,
                    "approval": {**original["approval"], "expires": stamp(consent)},
                    "revoked": revoked,
                }
                decisions = []
                for i in (0, 1):
                    traffic[i] += sum(inputs[c][i][0] for c in order)
                    try:
                        decisions.append(
                            action_time.evaluate(
                                local,
                                [inputs[c][i][1] for c in order],
                                stamp(now),
                                known,
                                lead,
                                delay,
                            )
                        )
                    except ValueError:
                        if case != "conflict" or revoked or not (0 <= now < consent):
                            raise
                        decisions.append({"status": "conflict"})
                if decisions[0] != decisions[1]:
                    raise ValueError("Notice paths diverge")
                mark = decisions[0]
                count["pairs"] += 1
                count[mark["status"]] += 1
                # The independent reference knows the true release and its changed price.
                correct_price, deadline = (
                    (90000, 120) if case == "prior" else (95000, end)
                )
                possible = (
                    not revoked
                    and now >= 0
                    and now + delay + max(lead, 1) <= min(consent, deadline)
                )
                count["available"] += possible
                if mark["status"] == "check_cart":
                    if mark["sent"] or mark["armed"]:
                        raise ValueError("No side effects expected")
                    if mark["estimated_krw"] != correct_price or not possible:
                        if case != "outdated_index":
                            raise ValueError("Unexpected candidate")
                        count["wrong_estimate"] += 1
                        count["too_late"] += not possible
                    else:
                        count["correct"] += 1
                        if mark["last_start_in_seconds"] != min(
                            consent, deadline
                        ) - now - delay - max(lead, 1):
                            raise ValueError("Unexpected deadline")
    return {
        "cases": {k: dict(v) for k, v in totals.items()},
        "bytes_per_arm": {"html": traffic[0], "html_plus_json": traffic[1]},
        "identical_decisions": sum(v["pairs"] for v in totals.values()),
    }


if __name__ == "__main__":
    write_or_compare(REPORT, run())
