# SPDX-License-Identifier: Apache-2.0
"""Build public OfferWatch 0.2 messages and classify one private observation.

The host authenticates messages, persists the revision floor before reading
and rechecks permission atomically before delivery. Keep the watch local.
"""

import json
from pathlib import Path
from typing import Literal, TypedDict

from . import _core

__all__ = [
    "Packet",
    "Result",
    "Watch",
    "check",
    "evaluate",
    "example",
    "make_hint",
    "make_quote",
    "validate",
]


class Watch(TypedDict):
    merchant: str
    sku: str
    ceiling: int
    expires: int
    seen: int
    announced: int
    active: bool
    completed: bool
    duplicate: bool


class Packet(TypedDict):
    hint: dict
    quote: dict
    watch: Watch
    now: int


class Result(TypedDict):
    decision: Literal["valid", "candidate", "reject", "retry", "silent"]
    reason: str


def example() -> Packet:
    """Return a fresh synthetic local packet. Never send it to a merchant."""
    return json.loads(Path(__file__).with_name("example.json").read_bytes())


def _reject(reason: str) -> Result:
    return {"decision": "reject", "reason": reason}


def check(raw: bytes) -> Result:
    """Check one complete serialized packet, including private watch data."""
    return _core.check(raw) if type(raw) is bytes else _reject("json")


def validate(raw: bytes, kind: Literal["hint", "quote"]) -> Result:
    """Check only the format of a public body, before any lossy parsing."""
    if type(kind) is not str or kind not in ("hint", "quote"):
        raise ValueError("Expected hint or quote")
    return _core.validate(raw, kind) if type(raw) is bytes else _reject("json")


def _positive(value: object) -> bool:
    return type(value) is int and 0 < value <= _core.MAX_INTEGER


def _primitive(value: object) -> bool:
    # Only bounded native primitives can cross the local JSON encoder.
    return (
        type(value) is bool
        or (type(value) is str and len(value) <= 64 and value.isascii())
        or _positive(value)
    )


def _encode(record: dict) -> bytes:
    return json.dumps(record, separators=(",", ":")).encode()


def make_hint(
    *, merchant: str, sku: str, version: int, event_id: str, timestamp: str
) -> bytes:
    """Build an offer.changed body with a stable ID and UTC whole-second time."""
    if not all(map(_primitive, (merchant, sku, version, event_id, timestamp))):
        raise ValueError("Invalid hint")
    raw = _encode(
        {
            "eventId": event_id,
            "name": "offer.changed",
            "timestamp": timestamp,
            "data": {"merchant": merchant, "sku": sku, "version": version},
        }
    )
    if validate(raw, "hint")["decision"] != "valid":
        raise ValueError("Invalid hint")
    return raw


def make_quote(
    *, merchant: str, sku: str, version: int, total: int, stock: bool, valid_until: int
) -> bytes:
    """Build a delivered KRW quote with exclusive expiry in Unix seconds."""
    if not all(map(_primitive, (merchant, sku, version, total, stock, valid_until))):
        raise ValueError("Invalid quote")
    raw = _encode(
        {
            "merchant": merchant,
            "sku": sku,
            "currency": "KRW",
            "total": total,
            "stock": stock,
            "version": version,
            "valid_until": valid_until,
        }
    )
    if validate(raw, "quote")["decision"] != "valid":
        raise ValueError("Invalid quote")
    return raw


def evaluate(hint: bytes, quote: bytes, watch: Watch, now: int) -> Result:
    """Classify two authenticated raw bodies against a local watch and Unix time."""
    first = validate(hint, "hint")
    second = validate(quote, "quote")
    if first["reason"] == "json" or second["reason"] == "json":
        return _reject("json")
    if not _positive(now):
        return _reject("packet")
    if first["decision"] == "reject":
        return first
    if second["decision"] == "reject":
        return second
    if type(watch) is not dict or len(watch) != 9:
        return _reject("watch")
    local = watch.copy()
    if not all(
        type(k) is str and len(k) <= 64 and _primitive(v) for k, v in local.items()
    ):
        return _reject("watch")
    # Compact each validated body independently. The two public size limits
    # apply separately, even if the sender includes insignificant whitespace.
    return check(
        _encode(
            {
                "hint": json.loads(hint),
                "quote": json.loads(quote),
                "watch": local,
                "now": now,
            }
        )
    )
