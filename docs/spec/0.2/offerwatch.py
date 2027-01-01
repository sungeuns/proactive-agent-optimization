# SPDX-License-Identifier: Apache-2.0
"""OfferWatch 0.2 · Check one synthetic observation without network or storage.

Run with --example to print a complete packet. Otherwise supply UTF-8 JSON
on stdin. Use --hint or --quote for a single message format check only.
The watch and clock are trusted local inputs in the full packet exercise.
A candidate still needs authentication and a fresh, atomic permission check
before delivery. Never send the local packet to a shop.
"""

import argparse
import json
import re
import sys
from datetime import datetime, timezone

MAX_BYTES = 16_384
MAX_INTEGER = 2**53 - 1
STAMP = re.compile(
    r"([0-9]{4})-([0-9]{2})-([0-9]{2})T([0-9]{2}):([0-9]{2}):([0-9]{2})Z"
)

EXAMPLE = {
    "hint": {
        "eventId": "evt_01",
        "name": "offer.changed",
        "timestamp": "2030-01-01T00:00:00Z",
        "data": {"merchant": "demo", "sku": "Q", "version": 2},
    },
    "quote": {
        "merchant": "demo",
        "sku": "Q",
        "currency": "KRW",
        "total": 700000,
        "stock": True,
        "version": 2,
        "valid_until": 1893458700,
    },
    "watch": {
        "merchant": "demo",
        "sku": "Q",
        "ceiling": 700000,
        "expires": 1893459600,
        "seen": 1,
        "announced": 1,
        "active": True,
        "completed": False,
        "duplicate": False,
    },
    "now": 1893456005,
}


def _integer(text):
    # Reject a minus sign even on zero, before the conversion loses it.
    if text.startswith("-") or len(text) > 16 or int(text) > MAX_INTEGER:
        raise ValueError
    return int(text)


def _invalid_number(text):
    raise ValueError


def _object(pairs):
    # The decoder has already resolved escapes, including those in field names.
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError
    return result


def _check_tree(value, depth=0):
    if isinstance(value, str):
        value.encode("utf-8")  # reject unpaired surrogates from Unicode escapes
    elif isinstance(value, (dict, list)):
        if depth >= 8:
            raise ValueError
        if isinstance(value, dict):
            for key in value:
                key.encode("utf-8")
            value = value.values()
        for item in value:
            _check_tree(item, depth + 1)


def _token(value):
    return (
        isinstance(value, str)
        and value not in (".", "..")
        and re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", value) is not None
    )


def _positive(value):
    return type(value) is int and value > 0


def _fields(obj, names):
    return isinstance(obj, dict) and obj.keys() == names


def _scope(obj):
    return _token(obj["merchant"]) and _token(obj["sku"])


def _event_time(hint):
    if not (
        _fields(hint, {"eventId", "name", "timestamp", "data"})
        and _token(hint["eventId"])
        and hint["name"] == "offer.changed"
        and isinstance(hint["timestamp"], str)
        and _fields(hint["data"], {"merchant", "sku", "version"})
        and _scope(hint["data"])
        and _positive(hint["data"]["version"])
    ):
        return None
    match = STAMP.fullmatch(hint["timestamp"])
    if not match:
        return None
    try:
        date = datetime(*map(int, match.groups()), tzinfo=timezone.utc)
    except ValueError:
        return None
    return int(date.timestamp())


def _quote(q):
    return (
        _fields(
            q,
            {"merchant", "sku", "version", "stock", "total", "currency", "valid_until"},
        )
        and _scope(q)
        and q["currency"] == "KRW"
        and type(q["stock"]) is bool
        and all(_positive(q[k]) for k in ("version", "total", "valid_until"))
    )


def _watch(w):
    counters = ("ceiling", "expires", "seen", "announced")
    flags = ("active", "completed", "duplicate")
    return (
        _fields(w, {"merchant", "sku", *counters, *flags})
        and _scope(w)
        and all(_positive(w[k]) for k in counters)
        and all(type(w[k]) is bool for k in flags)
    )


def _result(decision, reason):
    return {"decision": decision, "reason": reason}


def _read(raw):
    if not isinstance(raw, bytes) or len(raw) > MAX_BYTES:
        raise ValueError
    value = json.loads(
        raw.decode("utf-8"),
        object_pairs_hook=_object,
        parse_int=_integer,
        parse_float=_invalid_number,
        parse_constant=_invalid_number,
    )
    _check_tree(value)
    return value


def validate(raw: bytes, kind: str) -> dict:
    """Check the hint or quote format without verifying origin, scope or freshness."""
    if kind not in ("hint", "quote"):
        raise ValueError("kind must be hint or quote")
    try:
        message = _read(raw)
    except (ValueError, RecursionError):
        return _result("reject", "json")
    valid = _event_time(message) is not None if kind == "hint" else _quote(message)
    return _result("valid" if valid else "reject", kind)


def check(raw: bytes) -> dict:
    """Classify one packet. Return only a decision and its first matching reason."""
    try:
        packet = _read(raw)
    except (ValueError, RecursionError):
        return _result("reject", "json")
    if not _fields(packet, {"hint", "quote", "watch", "now"}) or not _positive(
        packet["now"]
    ):
        return _result("reject", "packet")

    now = packet["now"]
    quote = packet["quote"]
    watch = packet["watch"]
    stamp = _event_time(packet["hint"])
    if stamp is None:
        return _result("reject", "hint")
    if not _quote(quote):
        return _result("reject", "quote")
    if not _watch(watch):
        return _result("reject", "watch")

    data = packet["hint"]["data"]
    if any(data[k] != watch[k] or quote[k] != watch[k] for k in ("merchant", "sku")):
        return _result("reject", "scope")
    if not 0 <= now - stamp < 300:
        return _result("reject", "time")
    if not watch["active"]:
        return _result("silent", "revoked")
    if watch["completed"]:
        return _result("silent", "completed")
    if now >= watch["expires"]:
        return _result("silent", "grant-expired")
    if watch["duplicate"] or data["version"] <= watch["seen"]:
        return _result("silent", "duplicate")
    # A higher authenticated revision can outlive a failed read or a restart.
    if quote["version"] < max(data["version"], watch["announced"]):
        return _result("retry", "behind")
    if now >= quote["valid_until"]:
        return _result("silent", "expired")
    if not quote["stock"]:
        return _result("silent", "sold-out")
    if quote["total"] > watch["ceiling"]:
        return _result("silent", "over-budget")
    return _result("candidate", "eligible")


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--example", action="store_true", help="emit the sample packet")
    for kind in ("hint", "quote"):
        modes.add_argument(
            "--" + kind,
            action="store_const",
            const=kind,
            dest="kind",
            help=f"check one {kind} message for format only",
        )
    args = parser.parse_args()
    if args.example:
        print(json.dumps(EXAMPLE, indent=2))
        return 0
    raw = sys.stdin.buffer.read(MAX_BYTES + 1)
    result = validate(raw, args.kind) if args.kind else check(raw)
    print(json.dumps(result, separators=(",", ":")))
    return int(result["decision"] == "reject")


if __name__ == "__main__":
    sys.exit(main())
