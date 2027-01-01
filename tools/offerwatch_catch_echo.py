"""Correlate a fresh public Woo read with its request. Not evidence of database freshness."""

import json
import re
import secrets
import time
from dataclasses import dataclass, field

from tools import offerwatch_catch_fare as fare

w, need = fare.w, fare.need
HEADER = "X-OfferWatch-Check"


def path(approved):
    return fare.path(approved) + "%2Cextensions.offerwatch_echo"


def token(value):
    need(type(value) is str and re.fullmatch(r"[0-9a-f]{32}", value))
    return value


def headers(value):
    return {HEADER: token(value), "Cache-Control": "no-cache, no-store"}


def correlated(approved, raw, value):
    """Whole public scope, including items not currently eligible. Reject partial responses."""
    token(value)
    fare.snapshot(approved, raw)
    rows = json.loads(raw)
    if len(rows) != len(approved):
        return False
    for row in rows:
        extra = row.get("extensions")
        if type(extra) is not dict or extra.get("offerwatch_echo") != {"check": value}:
            return False
    return True


@dataclass(frozen=True)
class Response:
    store: str
    path: str
    status: int
    cache_control: str
    age: str | None
    body: bytes = field(repr=False)


@dataclass(frozen=True)
class Read:
    store: str
    scope: tuple
    requested_ms: int
    observed_ms: int
    attempts: int
    raw: bytes = field(repr=False)

    def review(self, *, store, entries, now_ms, consent, origin_current, kr_single):
        """Host must separately verify current business data, billing context and private guards."""
        need(self.store == store and origin_current is True)
        return fare.review(
            approved=dict(self.scope),
            products=json.loads(self.raw),
            entries=entries,
            requested_ms=self.requested_ms,
            observed_ms=self.observed_ms,
            now_ms=now_ms,
            consent=consent,
            fresh=True,
            kr_single=kr_single,
        )


def acceptable(reply):
    # Exact trial contract. Even Age 0 is not proof of a new origin read.
    if type(reply.cache_control) is not str or reply.age is not None:
        return False
    rules = [k.strip().lower() for k in reply.cache_control.split(",")]
    return sorted(rules) == ["no-store", "private"]


def utc_ms():
    return time.time_ns() // 1_000_000


def read(*, store, approved, fetch, consent, until_ms, recover=None, clock=utc_ms):
    """Trusted transport pins the origin and caps time and bytes. Optional one-shot recovery.
    Return None on uncertainty. No calls, redirects, cookies or retries outside host control.
    """
    try:
        w.sku(store)
        relative = path(approved)
        scope = tuple(sorted(approved.items()))
        first = w.num(clock())
        deadline = min(w.num(until_ms), first + 1001)
        mark = time.monotonic_ns()
        previous = None
        for i, request in enumerate((fetch, recover), 1):
            if request is None or consent() is not True:
                return None
            value = secrets.token_hex(16)
            need(value != previous)
            previous = value
            start = w.num(clock())
            need(
                first <= start < deadline and time.monotonic_ns() - mark < 1_000_000_000
            )
            response = request(relative, headers(value), deadline)
            need(
                type(response) is Response
                and response.store == store
                and response.path == relative
            )
            need(
                type(response.status) is int
                and response.status == 200
                and consent() is True
            )
            paired = correlated(dict(scope), response.body, value)
            end = w.num(clock())
            need(
                start <= end < deadline and time.monotonic_ns() - mark <= 1_000_000_000
            )
            if paired and acceptable(response):
                return Read(store, scope, start, end, i, response.body)
            first = end
    except Exception:  # noqa: BLE001 - do not emit private transport diagnostics
        return None
    return None
