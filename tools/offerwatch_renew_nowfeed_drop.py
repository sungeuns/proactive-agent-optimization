"""Optional public drop hint. The seller compares two sequential verified totals."""

from .offerwatch_renew_dailywatch import fields, number, require, tag
from .offerwatch_renew_nowfeed import LIMIT, MAXREV, checked, timestamp


def hint(before, after):
    checked(after)
    if before is None:
        return None
    checked(before)
    require(
        before["channel"] == after["channel"]
        and before["rev"] + 1 == after["rev"]
        and before["at"] < after["at"]
    )
    high = before["amount"]
    if after["amount"] >= high:
        return None
    require(after["peaks"] and after["peaks"][0] == [before["rev"], high])
    return {k: after[k] for k in ("channel", "rev", "at", "amount")} | {
        "previous": high
    }


def choose(note, channel, cap):
    fields(note, "channel rev at amount previous")
    require(tag(channel) == note["channel"])
    number(note["rev"], 2, MAXREV)
    timestamp(note["at"])
    total = number(note["amount"], 1, LIMIT)
    old = number(note["previous"], total + 1, LIMIT)
    return total <= number(cap, 1, LIMIT) < old
