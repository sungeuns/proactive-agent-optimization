"""Decide when to check an offer from a trusted host's recorded observation."""

import json
import re
import sys

MAX_BYTES = 8192
LABEL = r"[A-Z][A-Z0-9_-]{2,31}"
CHECK = r"[0-9a-f]{32}"
SECONDS = r"[1-9][0-9]{9}"
TAG = re.compile(
    rf'<span data-label="(?P<label>{LABEL})" data-check="(?P<check>{CHECK})"'
    rf' data-read="(?P<read>{SECONDS})" data-until="(?P<until>{SECONDS})"'
    rf' data-expires="(?P<expires>{SECONDS}|none)"'
    r' data-last="(?P<last>yes|no|unknown)">offer</span>'
)


def require(ok):
    if not ok:
        raise ValueError("invalid observation")


def unique(pairs):
    obj = dict(pairs)
    require(len(pairs) == len(obj))
    return obj


def reject(_):
    raise ValueError("integer syntax required")


def decode(text, fields):
    data = json.loads(
        text, object_pairs_hook=unique, parse_float=reject, parse_constant=reject
    )
    require(type(data) is dict and data.keys() == set(fields.split()))
    return data


def observation(fmt, body):
    require(type(body) is str)
    if fmt == "json":
        return decode(body, "label check read until expires last")
    require(fmt == "html")
    tag = TAG.fullmatch(body)
    require(tag)
    row = tag.groupdict()
    for key in ("read", "until", "expires"):
        row[key] = None if row[key] == "none" else int(row[key])
    row["last"] = {"yes": True, "no": False, "unknown": None}[row["last"]]
    return row


def seconds(value):
    return type(value) is int and 1_000_000_000 <= value <= 9_999_999_999


def decide(doc):
    now, at, lead = doc["now"], doc["at"], doc["lead"]
    require(seconds(now) and seconds(at) and now <= at <= now + 86400)
    require(type(lead) is int and 1 <= lead <= 3600)
    require(type(doc["early"]) is bool and type(doc["limited"]) is bool)
    require(re.fullmatch(LABEL, doc["label"]) and re.fullmatch(CHECK, doc["check"]))
    row = observation(doc["format"], doc["body"])
    require(row["check"] == doc["check"] and row["label"] == doc["label"])
    read, until, expires, last = (row[k] for k in ("read", "until", "expires", "last"))
    require(seconds(read) and seconds(until) and read <= now < until <= read + 10)
    require(expires is None or (seconds(expires) and expires > now))
    require(last is None or type(last) is bool)

    # The observation's lifetime tells us when to renew it, not when the sale ends.
    deadline = expires is not None and expires <= at + lead
    scarcity = doc["limited"] and last is True
    if at == now or (doc["early"] and (deadline or scarcity)):
        return "now"
    return "later"


def run(raw):
    """Read one UTF-8 document. Caller supplies a trusted clock and seller binding."""
    try:
        require(type(raw) is bytes and 0 < len(raw) <= MAX_BYTES)
        doc = decode(
            raw.decode("utf-8"), "now at lead early limited label check format body"
        )
        return {"state": decide(doc)}
    except (ValueError, TypeError, RecursionError, OverflowError):
        return {"state": "hold"}


if __name__ == "__main__":
    data = sys.stdin.buffer.read(MAX_BYTES + 1) if len(sys.argv) == 1 else b""
    print(json.dumps(run(data), separators=(",", ":")))
