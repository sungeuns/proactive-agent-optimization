"""Count paid rechecks when the public correction reports a deadline change."""

import json
from collections import Counter
from itertools import product

from optional.mobile_timing import OUTPUT, write_or_compare

PATH = OUTPUT.with_name("mobile-extension.json")
END = (59, 119, 120, 121, 300)
METHODS = ("prior_hint", "consent", "prior_time", "extended", "until", "lost_extension")


def needed(limit, previous, method, *, extended=None, until=None):
    """Input limit includes the expected time to read the correction and display it."""
    if method == "consent":
        return True
    if method == "prior_time":
        return limit <= previous
    if method == "extended":
        # Unavailable metadata conservatively triggers revalidation.
        return extended is not False or limit <= previous
    if method == "until":
        return until is None or limit <= until
    raise ValueError("Unknown rule")


def grid(delay):
    rows = {m: Counter() for m in METHODS}
    for finish, consent, now, lead, latency, revoked in product(
        END,
        (59, 120, 300, 4200),
        (-1, 0, 1, 59, 120, 301),
        (0, 59, 60),
        (1, 59, 60, 61),
        (False, True),
    ):
        if revoked or now < 0:
            continue
        before = now + max(1, lead) + latency
        limit = before + delay
        if limit > consent:
            continue
        for method, row in rows.items():
            row["permitted"] += 1
            if method == "prior_hint":
                request = before <= 120
            elif method == "lost_extension":
                request = needed(limit, 120, "extended", extended=False)
            else:
                request = needed(
                    limit, 120, method, extended=finish > 120, until=finish
                )
            row["queries"] += request
            row["eligible"] += limit <= finish
            row["found"] += request and limit <= finish
            row["missed"] += not request and limit <= finish
            row["with_separate_lookup"] += int(request) + int(
                method in {"extended", "until", "lost_extension"}
            )
    return rows


def run():
    base = json.loads(OUTPUT.with_name("mobile-refresh.json").read_bytes())
    out = {}
    for delay in (1, 5, 15):
        key = str(delay)
        rows = grid(delay)
        for k in ("prior_hint", "consent"):
            ref = base["current"][k][key]
            if (ref["requests"], ref["correct"]) != (
                rows[k]["queries"],
                rows[k]["found"],
            ):
                raise ValueError("Changed reference")
        out[key] = rows
    return out


if __name__ == "__main__":
    write_or_compare(PATH, run())
