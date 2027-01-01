"""After seeing stale revision indexes fail, compare rechecking before and after filtering."""

from collections import Counter
from itertools import product

from optional.mobile_notice import SAMPLE, stamp
from optional.mobile_timing import OUTPUT, write_or_compare
from tools import action_time, perks, resend

REPORT = OUTPUT.with_name("mobile-refresh.json")


def run(ends=(59, 119, 120, 121, 300)):
    original = perks.read(SAMPLE / "local.json")
    old = resend.read_notice(SAMPLE / "first.html")
    current = resend.read_notice(SAMPLE / "next.html")
    out = {}
    for finish, consent, now, lead, latency, revoked in product(
        ends,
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
        reply = (current[0], 2, {**current[2], "until": stamp(finish)})
        old_pass = (
            action_time.evaluate(local, [old], stamp(now), 1, lead, latency)["status"]
            == "check_cart"
        )
        available = (
            not revoked
            and now >= 0
            and now + latency + max(lead, 1) <= min(consent, finish)
        )
        for source, gate, extra in product(
            ("current", "stale"), ("consent", "prior_hint"), (0, 1, 5, 15)
        ):
            row = (
                out.setdefault(source, {})
                .setdefault(gate, {})
                .setdefault(str(extra), Counter())
            )
            row["cases"] += 1
            row["eligible"] += available
            permit = (
                not revoked
                and now >= 0
                and now + extra + latency + max(lead, 1) <= consent
            )
            if not permit or (gate == "prior_hint" and not old_pass):
                row["missed_by_filter"] += (
                    available and gate == "prior_hint" and not old_pass
                )
                row["missed_by_time"] += available and (gate == "consent" or old_pass)
                continue
            row["requests"] += int(extra > 0)
            row["evaluated"] += 1
            authority = reply if source == "current" else old
            result = action_time.evaluate(
                local, [authority, old], stamp(now + extra), authority[1], lead, latency
            )
            if result["status"] == "check_cart":
                if (
                    result["estimated_krw"] == 95000
                    and available
                    and now + extra + latency + max(lead, 1) <= finish
                ):
                    row["correct"] += 1
                    row["recovered_after_rejection"] += not old_pass
                else:
                    row["incorrect"] += 1
            elif available:
                row[
                    "missed_by_time"
                    if now + extra + latency + max(lead, 1) > finish
                    else "missed_by_stale"
                ] += 1
    return out


if __name__ == "__main__":
    write_or_compare(REPORT, run())
    by_end = {str(t): run((t,))["current"] for t in (59, 119, 120, 121, 300)}
    write_or_compare(OUTPUT.with_name("mobile-refresh-end.json"), by_end)
